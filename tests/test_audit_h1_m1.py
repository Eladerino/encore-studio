"""Regression tests for the row 501 audit fixes (Dec 21, 2026).

H1: the recovery assessment used to run inside _tabs() on the GUI
thread on every render, and any exception set the attention flag to
False, so a card Studio could not read hid the Backups badge at the
moment it mattered most. The assessment now runs off the GUI thread,
once per layout, cached, invalidated after each write; an unchecked
or uncheckable layout fails closed.

M1: the app had no version. __version__ in encore_studio/__init__.py
is the one source; release.yml and build-windows.ps1 refuse a build
version that differs from it, and the app reports it in About and to
Qt (setApplicationVersion).

L1: a failure in the first-run tools prompt was swallowed silently;
it now leaves one line in Studio's log.

The Qt tests skip cleanly where PySide6 is absent and run where the
app runs (and in CI, which installs PySide6).
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import encore_studio
from encore_studio import __version__

try:
    from PySide6.QtWidgets import QApplication, QLabel
    HAVE_QT = True
except Exception:
    HAVE_QT = False


class VersionTests(unittest.TestCase):
    def test_version_is_a_real_release_shape(self):
        self.assertIsNotNone(
            re.fullmatch(r"\d+\.\d+\.\d+", __version__),
            f"__version__ is not X.Y.Z: {__version__!r}")
        self.assertNotEqual(__version__, "0.0.0")

    def test_release_workflow_refuses_a_mismatched_version(self):
        text = (ROOT / ".github" / "workflows" / "release.yml").read_text(
            encoding="utf-8")
        self.assertIn("does not match __version__", text)
        self.assertIn("src/encore_studio/__init__.py", text)

    def test_build_script_refuses_a_mismatched_version(self):
        text = (ROOT / "packaging" / "build-windows.ps1").read_text(
            encoding="utf-8")
        self.assertIn("version mismatch", text)
        self.assertIn("__version__", text)

    def test_app_reports_the_version(self):
        text = (ROOT / "src" / "encore_studio" / "qt_app.py").read_text(
            encoding="utf-8")
        self.assertNotIn("no version claimed", text)
        self.assertIn("setApplicationVersion(__version__)", text)
        self.assertIn("Encore Studio {__version__}", text)


def _wait_for(test, predicate, what, timeout=10.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while not predicate() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    test.assertTrue(predicate(), f"timed out waiting for {what}")


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class RecoveryCacheTests(unittest.TestCase):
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

    def test_unchecked_fails_closed_then_caches_per_layout(self):
        from encore_studio import qt_app as qa
        calls = []

        def fake_assess(layout):
            calls.append(layout)
            return [{"id": "tx-stopped"}]

        with mock.patch.object(qa, "assess_recovery",
                               side_effect=fake_assess):
            win = self._window_with_card(qa)
            # The construction render already found no cache: the
            # badge fails closed while the check is still running.
            self.assertTrue(win._needs_attention)
            _wait_for(self, lambda: win._recovery_cache is not None,
                      "the recovery check to settle")
            known, items = win._recovery_state()
            self.assertTrue(known)
            self.assertEqual([i["id"] for i in items], ["tx-stopped"])
            self.assertTrue(win._needs_attention)
            # Renders read the cache; they never assess again.
            for _ in range(3):
                win._tabs()
            self.assertEqual(len(calls), 1)

    def test_failed_check_fails_closed_and_is_not_retried_per_render(self):
        from encore_studio import qt_app as qa
        calls = []

        def broken_assess(layout):
            calls.append(layout)
            raise RuntimeError("card unreadable")

        with mock.patch.object(qa, "assess_recovery",
                               side_effect=broken_assess):
            win = self._window_with_card(qa)
            _wait_for(self, lambda: win._recovery_cache is not None,
                      "the failed check to settle")
            self.assertEqual(win._recovery_state(), (False, None))
            win._tabs()
            self.assertTrue(win._needs_attention)
            for _ in range(3):
                win._tabs()
            self.assertEqual(len(calls), 1)

    def test_clean_check_clears_the_badge(self):
        from encore_studio import qt_app as qa
        with mock.patch.object(qa, "assess_recovery", return_value=[]):
            win = self._window_with_card(qa)
            _wait_for(self, lambda: win._recovery_cache is not None,
                      "the clean check to settle")
            self.assertEqual(win._recovery_state(), (True, []))
            win._tabs()
            self.assertFalse(win._needs_attention)

    def test_a_finished_write_invalidates_the_cache(self):
        from encore_studio import qt_app as qa
        win = self._window_with_card(qa)
        _wait_for(self, lambda: win._recovery_thread is None,
                  "the construction check to finish")
        win._recovery_cache = (win.layout, True, [{"id": "old"}])
        win._start_work("Test write", lambda _emit: "ok",
                        lambda _result: None, "card",
                        ["Test", "Working", "Done"])
        _wait_for(self, lambda: not win.busy, "the worker to finish")
        self.assertIsNone(win._recovery_cache)

    def test_about_help_text_shows_version_and_could_not_check(self):
        from encore_studio import qt_app as qa

        def broken_assess(layout):
            raise RuntimeError("card unreadable")

        with mock.patch.object(qa, "assess_recovery",
                               side_effect=broken_assess):
            win = self._window_with_card(qa)
            _wait_for(self, lambda: win._recovery_cache is not None,
                      "the failed check to settle")
            parts = win._about()
            widgets = []
            for part in parts:
                if isinstance(part, (list, tuple)):
                    widgets += [w for w in part if w is not None]
                elif part is not None:
                    widgets.append(part)
            texts = []
            for widget in widgets:
                texts += [label.text()
                          for label in widget.findChildren(QLabel)]
            joined = "\n".join(texts)
            self.assertIn(f"Encore Studio {__version__}", joined)
            self.assertNotIn("no version claimed", joined)
            self.assertIn("could not check this card's change records",
                          joined)


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class LogLineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_log_line_lands_in_the_settings_folder(self):
        from encore_studio import qt_app as qa
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.dict(os.environ,
                             {"ENCORE_STUDIO_SETTINGS_DIR": tmp.name}):
            qa._log_line("tools setup prompt did not run: test")
            log = Path(tmp.name) / "studio.log"
            self.assertTrue(log.is_file())
            self.assertIn("tools setup prompt did not run: test",
                          log.read_text(encoding="utf-8"))

    def test_tools_prompt_failure_is_logged_not_swallowed(self):
        from encore_studio import qt_app as qa
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        win = qa.StudioWindow(library_dir=Path(tmp.name))
        self.addCleanup(win.close)
        lines = []
        with mock.patch.object(qa.studio_settings, "setup_prompt_seen",
                               side_effect=RuntimeError("settings gone")), \
                mock.patch.object(qa, "_log_line", lines.append):
            win.maybe_prompt_tools()
        self.assertEqual(len(lines), 1)
        self.assertIn("tools setup prompt did not run", lines[0])
        self.assertIn("settings gone", lines[0])


if __name__ == "__main__":
    unittest.main()
