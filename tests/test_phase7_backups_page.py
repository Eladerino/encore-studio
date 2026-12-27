"""Phase 7 part C (sheet row 578): the Backups page reads the
per-layout snapshot, never the hashing scans themselves.

transaction_history (which hashes every PC backup and builds the
undo preview), assess_recovery and recovery_options used to run
again on the GUI thread on every redraw of the Backups page. They
now run once in the scan snapshot's dispatcher job under the
'history' key, with the recovery options riding along per stopped
item; renders read the snapshot, show the still-checking placeholder
while it is pending, and surface the snapshot's error instead of
empty lists when it fails (row 501).

Qt tests skip cleanly where PySide6 is absent.
"""
from __future__ import annotations

import os
import struct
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

from helpers import make_card

try:
    from PySide6.QtWidgets import QApplication, QLabel
    HAVE_QT = True
except Exception:
    HAVE_QT = False


def adx(fill=1):
    head = bytearray(36)
    head[:2] = b"\x80\x00"
    struct.pack_into(">H", head, 2, 32)
    head[4], head[5], head[6], head[7] = 3, 18, 4, 2
    struct.pack_into(">II", head, 8, 44100, 3200)
    head[18] = 3
    return bytes(head) + bytes([fill]) * (100 * 18 * 2)


def _wait_for(test, predicate, what, timeout=15.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while not predicate() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    test.assertTrue(predicate(), f"timed out waiting for {what}")


def _texts(widget):
    return " ".join(w.text() for w in widget.findChildren(QLabel))


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class BackupsSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _window(self, with_change=True):
        from encore_studio import qt_app as qa
        from encore_studio import (apply_plan, detect_layout,
                                   plan_install_tracks)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        root = base / "card"
        make_card(root)
        library = base / "library"
        if with_change:
            layout = detect_layout(root, library_base=library)
            src = base / "One.adx"
            src.write_bytes(adx(1))
            apply_plan(layout, plan_install_tracks(layout, [src]))
        win = qa.StudioWindow(card_path=root, library_dir=library)
        self.addCleanup(win.close)
        return qa, win

    def _settled(self, win):
        _wait_for(self, lambda: win._scan_cache is not None
                  and win._scan_cache["data"].get("history", (None,))[0]
                  == "ready",
                  "the history snapshot")

    def test_history_lands_in_the_scan_snapshot(self):
        qa, win = self._window()
        self._settled(win)
        data = win._scan_cache["data"]["history"][1]
        self.assertEqual(len(data["history"].entries), 1)
        self.assertEqual(data["stopped"], [])
        self.assertEqual(data["options"], {})

    def test_backups_render_never_calls_the_scans(self):
        qa, win = self._window()
        self._settled(win)
        _wait_for(self, lambda: win._recovery_cache is not None,
                  "the recovery badge cache")
        boom = AssertionError("a scan ran on the GUI thread")
        with mock.patch.object(qa, "transaction_history",
                               side_effect=boom), \
                mock.patch.object(qa, "assess_recovery",
                                  side_effect=boom), \
                mock.patch.object(qa, "recovery_options",
                                  side_effect=boom):
            win.go("backups")
            text = _texts(win)
        self.assertIn("Install 1 track", text)
        # The Stopped changes section, by its snapshot-fed rows.
        self.assertIn("nothing automatic", text)
        self.assertIn("None found", text)

    def test_backups_pending_shows_still_checking(self):
        qa, win = self._window()
        self._settled(win)
        win._scan_cache = None
        win._scan_thread = object()  # a check is notionally in flight
        try:
            _sub, main, _rail = win._backups()
            text = _texts(main)
        finally:
            win._scan_thread = None
        self.assertIn("Studio is checking this card", text)
        self.assertNotIn("No changes yet", text)

    def test_backups_error_surfaces_the_snapshot_error(self):
        qa, win = self._window()
        self._settled(win)
        win._scan_cache = {"key": (win.layout, None),
                           "data": {"history": ("error",
                                                "synthetic history failure")}}
        win.go("backups")
        text = _texts(win)
        self.assertIn("COULD NOT CHECK THIS CARD'S CHANGE RECORDS",
                      text.upper())
        self.assertIn("synthetic history failure", text)
        self.assertEqual(win.error, "synthetic history failure")
        self.assertNotIn("No changes yet", text)


if __name__ == "__main__":
    unittest.main()
