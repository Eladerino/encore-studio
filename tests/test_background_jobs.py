"""Background work stays off Qt's thread machinery (Dec 21, 2026).

The suite crashed on all three systems (exit 139 on macOS and Linux,
a crash or a 30-minute hang on Windows) inside the Phase 1 snapshot
tests. The cause was the QThread + moveToThread pattern: callbacks
that ran in the worker thread, worker QObjects freed from the wrong
thread, and a close that did not wait for every running thread.
Studio now runs background calls in plain Python threads and delivers
every callback on the GUI thread through one dispatcher. These tests
pin that contract.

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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QThread
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except Exception:
    HAVE_QT = False


def _wait_for(test, predicate, what, timeout=15.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while not predicate() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    test.assertTrue(predicate(), f"timed out waiting for {what}")


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class BackgroundJobTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _window(self):
        from encore_studio import qt_app as qa
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        win = qa.StudioWindow(library_dir=Path(tmp.name))
        self.addCleanup(win.close)
        _wait_for(self, lambda: not qa._jobs_of(win),
                  "the window's own start-up checks")
        return win

    def test_work_runs_off_and_callbacks_run_on_the_gui_thread(self):
        win = self._window()
        main = threading.get_ident()
        seen = {}

        def work(emit):
            seen["work"] = threading.get_ident()
            emit("half")
            return "result"

        def on_progress(payload):
            seen.setdefault("order", []).append(("progress", payload))
            seen["progress"] = threading.get_ident()

        def on_ok(result):
            seen.setdefault("order", []).append(("ok", result))
            seen["ok"] = threading.get_ident()

        job = win._run_job(work, on_ok, lambda _m: None,
                           on_progress=on_progress)
        _wait_for(self, lambda: "ok" in seen, "the job result")
        self.assertNotEqual(seen["work"], main)
        self.assertEqual(seen["progress"], main)
        self.assertEqual(seen["ok"], main)
        self.assertEqual(seen["order"], [("progress", "half"),
                                         ("ok", "result")])
        self.assertFalse(job.isRunning())

    def test_failure_reaches_the_gui_thread_in_words(self):
        win = self._window()
        main = threading.get_ident()
        seen = {}

        def work(_emit):
            raise ValueError("boom")

        def on_fail(message):
            seen["fail"] = (message, threading.get_ident())

        win._run_job(work, lambda _r: None, on_fail)
        _wait_for(self, lambda: "fail" in seen, "the job failure")
        self.assertEqual(seen["fail"], ("boom", main))

    def test_finished_job_lets_go_of_its_callbacks(self):
        from encore_studio import qt_app as qa
        win = self._window()
        job = win._run_job(lambda _e: 1, lambda _r: None, lambda _m: None)
        _wait_for(self, lambda: job not in qa._LIVE_JOBS, "the job")
        self.assertIsNone(job.fn)
        self.assertIsNone(job.on_ok)
        self.assertIsNone(job.on_fail)
        self.assertIsNone(job.on_progress)

    def test_close_waits_for_a_job_whose_attribute_was_cleared(self):
        from encore_studio import qt_app as qa
        win = self._window()
        release = threading.Event()
        delivered = []

        def work(_emit):
            release.wait(5)
            return "late"

        job = win._run_job(work, delivered.append, delivered.append)
        # A settle clears its attribute before the thread has fully
        # gone; the close must still find and wait for the thread.
        threading.Timer(0.2, release.set).start()
        win.close()
        self.assertFalse(job.isRunning())
        self.assertTrue(win._closing)
        # The result still arrives, on the GUI thread, after the close;
        # callers drop it on _closing.
        _wait_for(self, lambda: job not in qa._LIVE_JOBS, "the late result")
        self.assertEqual(delivered, ["late"])

    def test_the_window_starts_no_qthreads(self):
        from encore_studio import qt_app as qa
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        from helpers import make_card
        card = Path(tmp.name) / "card"
        make_card(card)
        win = qa.StudioWindow(card_path=card,
                              library_dir=Path(tmp.name) / "library")
        self.addCleanup(win.close)
        _wait_for(self, lambda: win._scan_cache is not None
                  and win._tool_cache is not None
                  and win._recovery_cache is not None,
                  "the start-up snapshots")
        self.assertEqual(win.findChildren(QThread), [])
        win._start_work("Test write", lambda _emit: "ok",
                        lambda _result: None, "card",
                        ["Test", "Working", "Done"])
        _wait_for(self, lambda: not win.busy, "the write")
        self.assertEqual(win.findChildren(QThread), [])

    def test_many_windows_open_and_close_while_work_runs(self):
        # The crash class showed as a segfault a few windows into a run.
        # Open and close windows with their start-up work still in
        # flight, repeatedly, and keep the event loop turning.
        from encore_studio import qt_app as qa
        from helpers import make_card
        for i in range(12):
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            card = Path(tmp.name) / "card"
            make_card(card)
            win = qa.StudioWindow(card_path=card,
                                  library_dir=Path(tmp.name) / "library")
            if i % 2:
                self.app.processEvents()
            win.close()
            self.assertEqual(qa._jobs_of(win) and
                             [j for j in qa._jobs_of(win) if j.isRunning()],
                             [])
            del win
        _wait_for(self, lambda: not qa._LIVE_JOBS, "every late result")

    def test_garbage_is_collected_on_the_gui_thread_only(self):
        # Python's automatic collector would run in whichever thread
        # trips its threshold, mid-render or in a worker; freeing Qt
        # objects there crashed the suite. The window turns it off and
        # collects from a GUI-thread timer instead.
        import gc
        from encore_studio import qt_app as qa
        self._window()
        self.assertFalse(gc.isenabled())
        self.assertTrue(qa._GC_TIMER.isActive())
        main = threading.get_ident()
        freed = []

        class Node:
            def __del__(self):
                freed.append(threading.get_ident())

        a, b = Node(), Node()
        a.other, b.other = b, a
        del a, b
        # Push the youngest generation over its threshold from a worker
        # thread, the way the snapshot workers do. With automatic
        # collection on, the collection could run right there.
        keep = []

        def churn():
            keep.extend([i] for i in range(gc.get_threshold()[0] * 3))

        worker = threading.Thread(target=churn)
        worker.start(); worker.join()
        self.assertEqual(freed, [])
        _wait_for(self, lambda: len(freed) == 2, "the timer's collection")
        self.assertEqual(freed, [main, main])


if __name__ == "__main__":
    unittest.main()
