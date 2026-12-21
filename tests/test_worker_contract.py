"""Worker contract regression tests (audit C1, Dec 21, 2026).

_Worker.run() used to call the work function with no argument unless
the caller had passed a progress_kind, so _install_tools ("Download
and install") and _make_graffiti ("Make graffiti"), whose callables
take an emit argument, raised TypeError before any work started in
the shipped 0.1.0. The contract is now uniform: every work function
receives the emit callable.

These tests drive the real button-path methods on a real
StudioWindow with the core functions stubbed, plus the bare _Worker
contract. Needs PySide6, so it skips cleanly where Qt is absent and
runs where the app runs (and in CI, which installs PySide6).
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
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


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class WorkerContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _run_worker(self, fn):
        from encore_studio import qt_app as qa
        worker = qa._Worker(fn)
        finished, failed = [], []
        worker.finished.connect(finished.append)
        worker.failed.connect(failed.append)
        worker.run()
        return finished, failed

    def test_worker_always_passes_an_emit_callable(self):
        seen = []

        def work(emit):
            seen.append(emit)
            return "done"

        finished, failed = self._run_worker(work)
        self.assertEqual(failed, [])
        self.assertEqual(finished, ["done"])
        self.assertEqual(len(seen), 1)
        self.assertTrue(callable(seen[0]))

    def test_worker_progress_payloads_pass_through(self):
        def work(emit):
            emit(("phase", 1, 2))
            return 42

        finished, failed = self._run_worker(work)
        self.assertEqual(failed, [])
        self.assertEqual(finished, [42])

    def test_worker_failure_reports_instead_of_raising(self):
        def work(_emit):
            raise ValueError("boom")

        finished, failed = self._run_worker(work)
        self.assertEqual(finished, [])
        self.assertEqual(failed, ["boom"])


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class ButtonPathTests(unittest.TestCase):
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

    def test_install_tools_button_path_reaches_done(self):
        qa, win = self._window()
        installed = []

        def fake_install(name, cancel=None):
            installed.append(name)
            return SimpleNamespace(name=name, version="test-1")

        missing = SimpleNamespace(ok=False)
        with mock.patch.object(qa.studio_tools, "find_tool",
                               return_value=missing), \
                mock.patch.object(qa.studio_tools, "install",
                                  side_effect=fake_install):
            win._install_tools(["ffmpeg"])
            _wait_done(self, win)
        self.assertEqual(installed, ["ffmpeg"])
        self.assertEqual(win.error, "")
        self.assertEqual(win.page, "done")
        self.assertEqual(win.done_title, "TOOLS READY")

    def test_make_graffiti_button_path_reaches_done(self):
        qa, win = self._window()
        win.layout = SimpleNamespace(
            switch_dir=Path(tempfile.gettempdir()),
            sd_root=Path(tempfile.gettempdir()))
        png = Path(tempfile.gettempdir()) / "design.png"
        win.sel_png = str(png)
        slot = SimpleNamespace(label="slot1", size_matches=True,
                               stem="slot1")
        made = []

        def fake_make(layout, path, picked_slot, overwrite=False):
            made.append((path, picked_slot, overwrite))
            return SimpleNamespace(pack="My graffiti", notes=[])

        with mock.patch.object(qa, "stock_graffiti",
                               return_value=[slot]), \
                mock.patch.object(qa, "graffiti_target",
                                  return_value=Path("target.prs")), \
                mock.patch.object(qa, "make_graffiti",
                                  side_effect=fake_make), \
                mock.patch.object(qa.QInputDialog, "getItem",
                                  return_value=(slot.label, True)), \
                mock.patch.object(qa.StudioWindow, "_ask_replace",
                                  return_value=False):
            win._make_graffiti()
            _wait_done(self, win)
        self.assertEqual(len(made), 1)
        self.assertEqual(win.error, "")
        self.assertEqual(win.page, "done")
        self.assertEqual(win.done_title, "GRAFFITI MADE")


if __name__ == "__main__":
    unittest.main()
