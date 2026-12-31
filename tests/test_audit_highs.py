"""Phase 1 (audit Highs) regression tests, Dec 21, 2026.

H1: tool probing is one bounded snapshot, computed in a worker and
cached; ffmpeg_status probes the registry once, or not at all when
handed a snapshot. H2: the per-layout scans (checklist, manifest,
tracks, packs) are one snapshot keyed on the layout and its card
fingerprint, computed once, invalidated by Studio's own writes; an
unchecked or failed scan reads as checking / could-not-check, never
as empty data. H3: zip preparation goes through the worker. H4:
converter probes and runs are bounded, cancel is polled and honoured
for a silent FFmpeg, and a no-progress watchdog reports a stall
without killing anything. H5: a pins failure explains itself in the
tools dialog and on the Tools page.

Qt tests skip cleanly where PySide6 is absent.
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from encore_studio import converter, tools

try:
    from PySide6.QtWidgets import QApplication, QLabel
    HAVE_QT = True
except Exception:
    HAVE_QT = False


class ToolDeadlineTests(unittest.TestCase):
    def test_find_tool_total_deadline_bounds_all_candidates(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        candidates = []
        for i in range(20):
            f = base / f"ffmpeg-{i}"
            f.write_bytes(b"x")
            candidates.append((f, "PATH"))
        calls = []

        def slow_probe(name, path, timeout=10.0, deadline=None):
            calls.append(path)
            time.sleep(0.2)
            return None

        with mock.patch.object(tools, "_candidates",
                               return_value=iter(candidates)), \
                mock.patch.object(tools, "_probe", side_effect=slow_probe):
            started = time.monotonic()
            status = tools.find_tool("ffmpeg", deadline_seconds=0.35)
            elapsed = time.monotonic() - started
        self.assertFalse(status.ok)
        self.assertLess(elapsed, 2.0)
        self.assertLessEqual(len(calls), 3)

    def test_per_candidate_timeout_is_ten_seconds(self):
        self.assertEqual(tools.PROBE_PER_CANDIDATE_SECONDS, 10.0)
        self.assertEqual(tools.PROBE_TOTAL_SECONDS, 30.0)


class FfmpegStatusSingleProbeTests(unittest.TestCase):
    def test_status_probes_the_registry_once(self):
        status = tools.ToolStatus("ffmpeg", True, "/x/ffmpeg", "PATH",
                                  "6.0", "ok")
        with mock.patch.object(tools, "find_tool",
                               return_value=status) as find, \
                mock.patch.object(converter, "ffmpeg_override",
                                  return_value=None):
            out = converter.ffmpeg_status()
        self.assertTrue(out.available)
        self.assertEqual(find.call_count, 1)

    def test_status_with_snapshot_probes_not_at_all(self):
        status = tools.ToolStatus("ffmpeg", False, None, None, None,
                                  "not found")
        with mock.patch.object(tools, "find_tool") as find:
            out = converter.ffmpeg_status(tool_status=status)
        self.assertFalse(out.available)
        self.assertEqual(find.call_count, 0)


class ConverterTimeoutCancelTests(unittest.TestCase):
    def test_probe_duration_is_bounded(self):
        import subprocess as sp
        with mock.patch.object(converter, "_ffmpeg", return_value="ffmpeg"), \
                mock.patch.object(converter.subprocess, "run",
                                  side_effect=sp.TimeoutExpired("x", 30)):
            with self.assertRaises(Exception) as ctx:
                converter.probe_duration(Path("song.wav"))
        self.assertIn("took too long", str(ctx.exception))

    def test_run_is_bounded(self):
        import subprocess as sp
        with mock.patch.object(converter.subprocess, "run",
                               side_effect=sp.TimeoutExpired("x", 300)):
            with self.assertRaises(Exception) as ctx:
                converter._run(["ffmpeg", "-version"])
        self.assertIn("took too long", str(ctx.exception))

    def _sleep_args(self):
        return [sys.executable, "-c", "import time; time.sleep(30)"]

    def test_cancel_stops_a_silent_ffmpeg(self):
        cancel = threading.Event()
        threading.Timer(0.5, cancel.set).start()
        started = time.monotonic()
        with self.assertRaises(Exception) as ctx:
            converter._run_with_progress(
                self._sleep_args(), 10.0, None, cancel)
        self.assertLess(time.monotonic() - started, 8.0)
        self.assertIn("cancelled", str(ctx.exception).lower())

    def test_stall_watchdog_reports_without_killing(self):
        cancel = threading.Event()
        stalled = []
        def on_stalled():
            stalled.append(True)
            cancel.set()
        with self.assertRaises(Exception):
            converter._run_with_progress(
                self._sleep_args(), 10.0, None, cancel,
                stall_seconds=0.5, on_stalled=on_stalled)
        self.assertEqual(stalled, [True])


def _wait_for(test, predicate, what, timeout=15.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while not predicate() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    test.assertTrue(predicate(), f"timed out waiting for {what}")


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class SnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _window_with_card(self, qa):
        from helpers import make_card
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        card = base / "card"
        make_card(card)
        library = base / "Documents" / "Encore Studio"
        win = qa.StudioWindow(card_path=card, library_dir=library)
        self.addCleanup(win.close)
        return win

    def test_scan_snapshot_computed_once_and_invalidated_by_a_write(self):
        from encore_studio import qt_app as qa
        calls = []
        def fake_tracks(layout):
            calls.append(layout)
            return []
        with mock.patch.object(qa, "list_tracks", side_effect=fake_tracks):
            win = self._window_with_card(qa)
            _wait_for(self, lambda: win._scan_cache is not None,
                      "the scan snapshot to settle")
            for _ in range(3):
                self.assertEqual(win._entries(), [])
            self.assertEqual(len(calls), 1)
            win._start_work("Test write", lambda _emit: "ok",
                            lambda _result: None, "card",
                            ["Test", "Working", "Done"])
            _wait_for(self, lambda: not win.busy, "the worker to finish")
            self.assertIsNone(win._scan_cache)
            self.assertIsNone(win._tool_cache)

    def test_failed_scan_surfaces_as_could_not_check(self):
        from encore_studio import qt_app as qa
        def broken(layout):
            raise RuntimeError("card unreadable")
        with mock.patch.object(qa, "list_tracks", side_effect=broken):
            win = self._window_with_card(qa)
            _wait_for(self, lambda: win._scan_cache is not None,
                      "the failed scan to settle")
            state, value = win._scan_get("tracks")
            self.assertEqual(state, "error")
            self.assertIn("card unreadable", value)

    def test_tool_snapshot_computed_once_across_renders(self):
        from encore_studio import qt_app as qa
        calls = []
        real = tools.ToolStatus("ffmpeg", False, None, None, None, "no")
        def fake_find(name, *a, **k):
            calls.append(name)
            return real
        with mock.patch.object(qa.studio_tools, "find_tool",
                               side_effect=fake_find):
            win = self._window_with_card(qa)
            _wait_for(self, lambda: win._tool_cache is not None,
                      "the tool snapshot to settle")
            self.assertEqual(len(calls), 2)
            for _ in range(3):
                win._ffmpeg_status()
            self.assertEqual(len(calls), 2)
            win._invalidate_tools()
            win._ffmpeg_status()
            _wait_for(self, lambda: win._tool_cache is not None,
                      "the tool snapshot to recompute")
            self.assertEqual(len(calls), 4)

    def test_song_check_runs_off_the_window_thread(self):
        # Row 1879 f: choosing a song ran FFmpeg on the window's own
        # thread, so a slow FFmpeg froze the window for up to 30 s.
        from encore_studio import qt_app as qa
        from encore_studio.converter import AudioProbe, FfmpegStatus
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        first = Path(tmp.name) / "First Song.wav"
        second = Path(tmp.name) / "Second Song.wav"
        for song in (first, second):
            song.write_bytes(b"RIFF" + bytes(40))
        release = threading.Event()
        self.addCleanup(release.set)
        on_gui_thread = []

        def slow_probe(path):
            on_gui_thread.append(
                threading.current_thread() is threading.main_thread())
            release.wait(5)
            return AudioProbe(Path(path), Path(path).name, 44, 12.5)

        picks = iter([(str(first), ""), (str(second), "")])
        with mock.patch.object(qa, "probe_audio", slow_probe), \
                mock.patch.object(qa.QFileDialog, "getOpenFileName",
                                  side_effect=lambda *a, **k: next(picks)):
            win = self._window_with_card(qa)
            win._ffmpeg_status = lambda: FfmpegStatus(True, "ffmpeg", "ok")
            started = time.monotonic()
            win._pick_song()
            win._pick_song()  # a second song before the first check ends
            self.assertLess(time.monotonic() - started, 2.0)
            self.assertIsNone(win.convert_probe)
            self.assertTrue(win._audio_probe_pending)
            release.set()
            _wait_for(self, lambda: not win._audio_probe_pending,
                      "the song check")
            self.assertEqual(on_gui_thread, [False, False])
            self.assertEqual(win.convert_probe.name, second.name)

    def test_zip_preparation_goes_through_the_worker(self):
        from encore_studio import qt_app as qa
        from encore_studio.transactions import Plan
        prepared = mock.Mock()
        prepared.plan = Plan("Import tracks from tracks.zip")
        with mock.patch.object(qa, "prepare_zip_track_import",
                               return_value=prepared) as prep:
            win = self._window_with_card(qa)
            win._prepare_zip(str(Path("tracks.zip")))
            self.assertTrue(win.busy)
            _wait_for(self, lambda: not win.busy, "zip preparation")
            self.assertIs(win.zip_import, prepared)
            self.assertEqual(win.page, "review")
            self.assertEqual(prep.call_count, 1)


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class PinsFailureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _statuses(self):
        return {name: tools.ToolStatus(name, False, None, None, None,
                                       "not found")
                for name in ("ffmpeg", "vgmstream")}

    def test_dialog_shows_the_pins_error(self):
        from encore_studio import qt_app as qa
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        win = qa.StudioWindow(library_dir=Path(tmp.name))
        self.addCleanup(win.close)
        with mock.patch.object(qa.studio_tools, "load_pins",
                               side_effect=RuntimeError("pins gone")):
            dialog = qa._ToolsDialog(win, self._statuses())
        self.addCleanup(dialog.close)
        texts = [label.text() for label in dialog.findChildren(QLabel)]
        joined = "\n".join(texts)
        self.assertIn("download list could not be loaded", joined)
        self.assertIn("pins gone", joined)
        self.assertIn("own copy", joined)

    def test_tools_page_shows_the_pins_error(self):
        from encore_studio import qt_app as qa
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        win = qa.StudioWindow(library_dir=Path(tmp.name))
        self.addCleanup(win.close)
        win._tool_cache = self._statuses()
        with mock.patch.object(qa.studio_tools, "load_pins",
                               side_effect=RuntimeError("pins gone")):
            parts = win._about_tools()
        widgets = []
        for part in parts:
            if isinstance(part, (list, tuple)):
                widgets += [w for w in part if w is not None]
            elif part is not None:
                widgets.append(part)
        texts = []
        for widget in widgets:
            texts += [label.text() for label in widget.findChildren(QLabel)]
        joined = "\n".join(texts)
        self.assertIn("could not be loaded", joined.lower())
        self.assertIn("pins gone", joined)


if __name__ == "__main__":
    unittest.main()
