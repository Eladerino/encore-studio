"""Phase 2 (audit Mediums M3, M4, M5, M6, M9, M10) regression tests.

Qt tests skip cleanly where PySide6 is absent.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from encore_studio import settings as studio_settings
from encore_studio import startup_report, tools

try:
    from PySide6.QtWidgets import QApplication, QLabel
    HAVE_QT = True
except Exception:
    HAVE_QT = False


def _wait_done(test, window, timeout=10.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while window.busy and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    test.assertFalse(window.busy, "worker never finished")


class StartupReporterTests(unittest.TestCase):
    def test_failure_writes_a_log_line_and_never_raises(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = Path(tmp.name) / "studio.log"
        with mock.patch.object(startup_report, "_show_message",
                               lambda text: None):
            written = startup_report.report_startup_failure(
                RuntimeError("pre-Qt boom"), log)
        self.assertEqual(written, log)
        text = log.read_text(encoding="utf-8")
        self.assertIn("startup failed", text)
        self.assertIn("pre-Qt boom", text)

    def test_run_guarded_reports_and_returns_one(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = Path(tmp.name) / "studio.log"

        def boom():
            raise ValueError("no window today")

        with mock.patch.object(startup_report, "_show_message",
                               lambda text: None):
            code = startup_report.run_guarded(boom, log)
        self.assertEqual(code, 1)
        self.assertIn("no window today",
                      log.read_text(encoding="utf-8"))


class DamagedSettingsTests(unittest.TestCase):
    def test_damaged_file_is_preserved_and_flagged(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = Path(tmp.name) / "settings.json"
        target.write_text("{not json", encoding="utf-8")
        self.assertTrue(studio_settings.settings_file_damaged(target))
        aside = studio_settings.preserve_damaged_settings(target)
        self.assertIsNotNone(aside)
        self.assertEqual(aside.read_text(encoding="utf-8"), "{not json")
        # The original is untouched by the preserve step.
        self.assertEqual(target.read_text(encoding="utf-8"), "{not json")

    def test_healthy_and_missing_files_are_not_damaged(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = Path(tmp.name) / "settings.json"
        self.assertFalse(studio_settings.settings_file_damaged(target))
        target.write_text('{"tools": {}}', encoding="utf-8")
        self.assertFalse(studio_settings.settings_file_damaged(target))
        self.assertIsNone(
            studio_settings.preserve_damaged_settings(target))


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class MediumQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _window(self):
        from encore_studio import qt_app as qa
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        win = qa.StudioWindow(library_dir=Path(tmp.name))
        self.addCleanup(win.close)
        return qa, win

    # M3 ------------------------------------------------------------
    def test_partial_install_is_reported_plainly(self):
        qa, win = self._window()
        missing = SimpleNamespace(ok=False)

        def fake_install(name, cancel=None):
            if name == "vgmstream":
                raise RuntimeError("download broke")
            return SimpleNamespace(name=name, version="1.0")

        with mock.patch.object(qa.studio_tools, "find_tool",
                               return_value=missing), \
                mock.patch.object(qa.studio_tools, "install",
                                  side_effect=fake_install):
            win._install_tools(["ffmpeg", "vgmstream"])
            _wait_done(self, win)
        self.assertEqual(win.page, "done")
        self.assertIn("ffmpeg 1.0 is installed", win.done_text)
        self.assertIn("vgmstream-cli was not installed", win.done_text)
        self.assertIn("download broke", win.done_text)

    def test_all_failed_install_is_an_error_not_a_done_page(self):
        qa, win = self._window()
        missing = SimpleNamespace(ok=False)
        with mock.patch.object(qa.studio_tools, "find_tool",
                               return_value=missing), \
                mock.patch.object(qa.studio_tools, "install",
                                  side_effect=RuntimeError("offline")):
            win._install_tools(["ffmpeg"])
            _wait_done(self, win)
        self.assertNotEqual(win.page, "done")
        self.assertIn("FFmpeg was not installed", win.error)
        self.assertIn("offline", win.error)

    def test_install_cancel_copy_names_what_stays_installed(self):
        qa, win = self._window()
        self.assertNotIn("nothing is kept", qa.StudioWindow._install_tools
                         .__doc__ or "")
        # The cancel text handed to the work item is inspected through
        # a captured _start_work call.
        captured = {}
        real_start = win._start_work

        def capture(*args, **kwargs):
            captured.update(kwargs)
            return real_start(*args, **kwargs)

        missing = SimpleNamespace(ok=False)
        with mock.patch.object(qa.studio_tools, "find_tool",
                               return_value=missing), \
                mock.patch.object(qa.studio_tools, "install",
                                  return_value=SimpleNamespace(
                                      name="ffmpeg", version="1.0")), \
                mock.patch.object(win, "_start_work", side_effect=capture):
            win._install_tools(["ffmpeg"])
            _wait_done(self, win)
        self.assertIn("stays installed", captured["cancel_text"])
        self.assertNotIn("nothing is kept", captured["cancel_text"])
        self.assertEqual(captured["cancel_label"], "Cancel download")

    # M4 ------------------------------------------------------------
    def test_working_page_cancel_copy_comes_from_the_work_item(self):
        qa, win = self._window()
        win._start_work(
            "Downloading the tools", lambda _emit: "ok",
            lambda _result: None, "card", ["Tools", "Working", "Done"],
            cancel_event=__import__("threading").Event(),
            cancel_label="Cancel download",
            cancel_desc="Stop the download. A finished tool stays.")
        self.assertTrue(win.busy)
        self.assertIsNotNone(win._p_cancel)
        self.assertEqual(win._p_cancel.text(), "CANCEL DOWNLOAD")
        _wait_done(self, win)

    # M5 ------------------------------------------------------------
    def test_replace_dialog_holds_fields_and_restores_choices(self):
        qa, win = self._window()
        dialog = qa._ReplaceSongDialog(
            win, ["Song A", "Song B"],
            {"stem": "Song B", "picked": "/music/mine.mp3",
             "play_once": False, "title": "Mine", "artist": "Me"})
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.song.currentText(), "Song B")
        self.assertTrue(dialog.mode_loop.isChecked())
        self.assertEqual(dialog.title.text(), "Mine")
        self.assertEqual(dialog.artist.text(), "Me")
        got = dialog.choices()
        self.assertEqual(got["picked"], "/music/mine.mp3")
        self.assertFalse(got["play_once"])
        # A second dialog built from those choices (the reopen after
        # a cancel) comes back with the same fields.
        again = qa._ReplaceSongDialog(win, ["Song A", "Song B"], got)
        self.addCleanup(again.close)
        self.assertEqual(again.choices(), got)

    def test_replace_song_cancel_keeps_choices_for_reopen(self):
        qa, win = self._window()
        win.layout = SimpleNamespace(
            switch_dir=Path(tempfile.gettempdir()),
            sd_root=Path(tempfile.gettempdir()))
        win._tool_cache = {
            "ffmpeg": tools.ToolStatus("ffmpeg", True, "/x", "PATH",
                                       "1", "ok"),
            "vgmstream": tools.ToolStatus("vgmstream", True, "/x",
                                          "PATH", "1", "ok")}
        with mock.patch.object(qa, "stock_songs",
                               return_value=["Song A"]), \
                mock.patch.object(qa._ReplaceSongDialog, "exec",
                                  return_value=0):
            win._replace_song()
        self.assertIsNotNone(win._replace_choices)
        self.assertIn("cancelled", win.mods_note)

    def test_ask_replace_distinguishes_another_from_cancel(self):
        qa, win = self._window()
        target = Path(tempfile.gettempdir()) / "exists.prs"
        target.write_bytes(b"x")
        self.addCleanup(lambda: target.unlink(missing_ok=True))

        class FakeBox:
            chosen = None
            ButtonRole = SimpleNamespace(AcceptRole=0, ActionRole=1,
                                         RejectRole=2)

            def __init__(self, *a, **k):
                self._buttons = []

            def setWindowTitle(self, t):
                pass

            def setText(self, t):
                pass

            def addButton(self, label, role):
                button = SimpleNamespace(label=label)
                self._buttons.append(button)
                return button

            def exec(self):
                FakeBox.clicked = self._buttons[FakeBox.index]

            def clickedButton(self):
                return FakeBox.clicked

        with mock.patch.object(qa, "QMessageBox", FakeBox):
            FakeBox.index = 1  # Choose another
            self.assertEqual(win._ask_replace(target, "thing"), "another")
            FakeBox.index = 0  # Replace it
            self.assertEqual(win._ask_replace(target, "thing"), True)
            FakeBox.index = 2  # Cancel
            self.assertIsNone(win._ask_replace(target, "thing"))

    def test_make_graffiti_cancel_says_so(self):
        qa, win = self._window()
        win.layout = SimpleNamespace(
            switch_dir=Path(tempfile.gettempdir()),
            sd_root=Path(tempfile.gettempdir()))
        win.sel_png = "/x/design.png"
        slot = SimpleNamespace(label="slot1", size_matches=True,
                               stem="slot1")
        with mock.patch.object(qa, "stock_graffiti", return_value=[slot]), \
                mock.patch.object(qa.QInputDialog, "getItem",
                                  return_value=("", False)):
            win._make_graffiti()
        self.assertIn("cancelled", win.graffiti_note)
        self.assertIn("nothing was made", win.graffiti_note.lower())
        self.assertEqual(win.mods_note, "")

    # M6 ------------------------------------------------------------
    def test_troubleshooting_claims_are_corrected(self):
        qa, win = self._window()
        parts = win._about_troubleshooting()
        texts = []
        for part in parts:
            widgets = part if isinstance(part, (list, tuple)) else [part]
            for widget in widgets:
                if widget is not None:
                    texts += [label.text()
                              for label in widget.findChildren(QLabel)]
        joined = "\n".join(texts)
        self.assertNotIn("which is the default. Tracks shows", joined)
        self.assertIn("Play once, which is the default", joined)
        self.assertIn("Tracks shows Loops or Plays once", joined)

    def test_healthy_track_row_shows_loop_state(self):
        qa, win = self._window()
        entry = SimpleNamespace(
            name="song.adx", reason="", active_path=Path("/x"),
            state="active", path=Path("/x/song.adx"), size=10)
        win.sel_track = None
        info = SimpleNamespace(duration_seconds=60.0, loop=None)
        checked = SimpleNamespace(ok=True, info=info, reason="")
        with mock.patch.object(qa, "verify_adx", return_value=checked):
            row = win._track_row(entry)
        texts = [chip.text for chip in row.findChildren(qa.Chip)]
        self.assertIn("PLAYS ONCE", texts)

    # M10 -----------------------------------------------------------
    def test_free_of_unknown_is_not_zero(self):
        from encore_studio import qt_app as qa
        with mock.patch.object(qa.shutil, "disk_usage",
                               side_effect=OSError("gone")):
            self.assertEqual(qa.free_of(Path("/nope")), (None, None))

    def test_import_png_reports_the_ignored_count(self):
        qa, win = self._window()
        result = SimpleNamespace(reason="fine")
        with mock.patch.object(
                qa.QFileDialog, "getOpenFileNames",
                return_value=(["/a/one.png", "/a/two.png",
                               "/a/three.png"], "")), \
                mock.patch.object(qa, "inspect_png", return_value=result):
            win._import_png()
        self.assertIn("other 2 PNG", win.png_note)
        self.assertIn("not inspected", win.png_note)

    def test_forget_and_remove_tool_fail_into_fail(self):
        qa, win = self._window()
        with mock.patch.object(qa.studio_tools, "forget_user_tool",
                               side_effect=RuntimeError("nope")):
            win._forget_tool("ffmpeg")
        self.assertEqual(win.error, "nope")
        win._tools_remove_armed = "ffmpeg"
        with mock.patch.object(qa.studio_tools, "remove_installed",
                               side_effect=RuntimeError("locked")):
            win._remove_tool_copy("ffmpeg")
        self.assertEqual(win.error, "locked")

    def test_choose_folder_unexpected_error_becomes_a_banner(self):
        qa, win = self._window()
        with mock.patch.object(
                qa.QFileDialog, "getExistingDirectory",
                return_value="/some/folder"), \
                mock.patch.object(qa, "detect_layout",
                                  side_effect=OSError("read failed")):
            win._choose_folder()
        self.assertIsNone(win.layout)
        self.assertIn("could not read that folder", win.refusal)

    def test_recovery_options_failure_is_a_page_not_an_escape(self):
        qa, win = self._window()
        win.layout = SimpleNamespace(
            switch_dir=Path(tempfile.gettempdir()),
            sd_root=Path(tempfile.gettempdir()))
        win.recovery_id = "tx1"; win.recovery_action = "finish"
        item = {"id": "tx1", "state": "part_done", "detail": "d",
                "operations": []}
        with mock.patch.object(qa, "assess_recovery", return_value=[item]), \
                mock.patch.object(qa, "recovery_options",
                                  side_effect=RuntimeError("options gone")):
            parts = win._recovery()  # must not raise
        self.assertIsNotNone(parts)

    def test_damaged_settings_notice_on_window_start(self):
        from encore_studio import qt_app as qa
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = Path(tmp.name) / "settings.json"
        target.write_text("{broken", encoding="utf-8")
        real_preserve = studio_settings.preserve_damaged_settings
        with mock.patch.object(
                qa.studio_settings, "preserve_damaged_settings",
                wraps=lambda: real_preserve(target)):
            win = qa.StudioWindow(library_dir=Path(tmp.name))
            self.addCleanup(win.close)
        self.assertIn("settings file was damaged", win.error)
        self.assertTrue(
            (Path(tmp.name) / "settings.json.damaged").is_file())


if __name__ == "__main__":
    unittest.main()
