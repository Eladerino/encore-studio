"""The flow Done step must actually leave the flow (Dec 28, 2026).

Brandon's hands-on run of the consolidated build, on his PC install:
he imported 29 tracks into the PC library, landed on the flow's Done
step (WRITTEN), and the yellow DONE button did nothing; afterwards
the Tracks tab would not open either, in the same session or after a
relaunch. The button was wired fine. What was dead was the page it
leads to: _track_row, in its width >= 1050 branch, looked the
target's display word up in a dict keyed by layout kind,

    _wn = {"card": "Card", "install": "Install"}[self._tw.short]

and _tw.short IS the display word ("Card" / "Install"), so the
Tracks render raised KeyError for both kinds on every row (the dict
of chips is built eagerly). go() flips self.page before render()
runs, and render() dies before setCentralWidget, so the Done page
stayed on screen; the packaged app's excepthook caught the raise,
set an error it could never paint (the banner is built after the
page), and re-rendered into the same raise. Every exit from that
Done step targets Tracks (the DONE button, the stepbar back link,
Esc, Ctrl+2), so one raise trapped the whole flow, and a relaunch
died on the Tracks tab the same way. Below the 1050 breakpoint the
branch is skipped, which is why the page worked with an empty
library (no rows are built) and in narrow windows.

These tests pin: the Tracks page renders at full width with real
rows for both target kinds (including a drift row, whose chip text
is what _wn feeds); the Done step's button leaves by mouse and by
keyboard after a real import; a relaunch opens Tracks; and every
page a Done step can exit to renders at full width for both kinds.

Qt tests skip cleanly where PySide6 is absent. The ADX files are
hand-built headers the strict verifier accepts, so nothing here
needs FFmpeg.
"""
from __future__ import annotations

import os
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from helpers import make_card, make_install

from encore_studio import plan_install_tracks

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QAbstractButton, QApplication
    HAVE_QT = True
except Exception:
    HAVE_QT = False


def adx_bytes(samples: int = 320, fill: int = 0) -> bytes:
    """A minimal ADX the strict profile accepts: v3 header, 44.1 kHz
    stereo, no loop points, zeroed (or filled) audio blocks."""
    head = bytearray(36)
    head[0:2] = b"\x80\x00"
    struct.pack_into(">H", head, 2, 32)       # header size 36
    head[4] = 3                               # standard encoding
    head[5] = 18                              # block size
    head[6] = 4                               # bits per sample
    head[7] = 2                               # channels
    struct.pack_into(">I", head, 8, 44100)
    struct.pack_into(">I", head, 12, samples)
    head[18] = 3                              # version
    blocks = (samples // 32) * 18 * 2
    return bytes(head) + bytes([fill]) * blocks


def _wait_for(test, predicate, what, timeout=20.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while not predicate() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    test.assertTrue(predicate(), f"timed out waiting for {what}")


def _live_button(win, name):
    """A button in the LIVE page tree (the central widget's), not one
    of the stale generations a rebuild leaves behind."""
    central = win.centralWidget()
    if central is None:
        return None
    for b in central.findChildren(QAbstractButton):
        if b.accessibleName() == name:
            return b
    return None


class _Excepthook:
    """PySide6 routes slot exceptions to sys.excepthook; the packaged
    app installs one that swallows them into a log line, which is
    what made this defect invisible on Brandon's desktop. Record
    them instead, so a raise inside a click fails the test."""

    def __enter__(self):
        self.seen = []
        self._old = sys.excepthook
        sys.excepthook = lambda et, v, tb: self.seen.append(
            (et.__name__, str(v)))
        return self

    def __exit__(self, *exc):
        sys.excepthook = self._old
        return False


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class DoneButtonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _window(self, target: Path, library: Path):
        from encore_studio import qt_app as qa
        qa.install_app_style(self.app)
        win = qa.StudioWindow(card_path=str(target), library_dir=library)
        self.addCleanup(win.close)
        win.resize(1440, 900)  # Brandon's size: past the 1050 breakpoint
        win.show()
        _wait_for(self, lambda: not win.busy, "the first checks")
        self.app.processEvents()
        self.assertEqual(win.width(), 1440)
        return win

    def _import(self, win, names):
        src = Path(tempfile.mkdtemp())
        picked = []
        for name in names:
            p = src / name
            p.write_bytes(adx_bytes())
            picked.append(str(p))
        win._plan(lambda: plan_install_tracks(
            win.layout, picked, destination="library",
            titles={Path(p).name: (Path(p).stem, "") for p in picked}),
            "tracks")
        self.app.processEvents()
        primary = None
        for b in win.findChildren(QAbstractButton):
            if b.accessibleName().startswith(("Make these", "Make this")):
                primary = b
        self.assertIsNotNone(primary)
        QTest.mouseClick(primary, Qt.MouseButton.LeftButton)
        _wait_for(self, lambda: win.page == "done", "the done page")
        self.assertEqual(win.done_title, "WRITTEN")

    def test_done_button_leaves_by_mouse(self):
        base = Path(tempfile.mkdtemp())
        install = make_install(base / "Games")
        win = self._window(install, base / "Documents")
        with _Excepthook() as hook:
            self._import(win, ["AGUA - Bx'treme.adx",
                               "Operator - GRRL.adx"])
            done = _live_button(win, "Done")
            self.assertIsNotNone(done)
            self.assertTrue(done.isEnabled())
            QTest.mouseClick(done, Qt.MouseButton.LeftButton)
            self.app.processEvents()
        self.assertEqual(hook.seen, [])
        self.assertEqual(win.page, "tracks")
        # The Tracks page really rendered, not just the state flipped:
        # its Import files button is in the live tree now.
        self.assertIsNotNone(_live_button(win, "Import files…"))

    def test_done_button_leaves_by_keyboard(self):
        base = Path(tempfile.mkdtemp())
        install = make_install(base / "Games")
        win = self._window(install, base / "Documents")
        with _Excepthook() as hook:
            self._import(win, ["AGUA - Bx'treme.adx"])
            done = _live_button(win, "Done")
            self.assertIsNotNone(done)
            done.setFocus(Qt.FocusReason.OtherFocusReason)
            self.app.processEvents()
            QTest.keyClick(done, Qt.Key.Key_Return)
            self.app.processEvents()
            self.assertEqual(win.page, "tracks")
            # Back into a fresh Done state, out again by Space.
            win.done_text = "Again."; win.done_title = "WRITTEN"
            win.done_undo = False; win.plan_back = "tracks"
            win.go("done")
            self.app.processEvents()
            done = _live_button(win, "Done")
            done.setFocus(Qt.FocusReason.OtherFocusReason)
            self.app.processEvents()
            QTest.keyClick(done, Qt.Key.Key_Space)
            self.app.processEvents()
        self.assertEqual(hook.seen, [])
        self.assertEqual(win.page, "tracks")

    def test_tracks_tab_opens_after_relaunch(self):
        base = Path(tempfile.mkdtemp())
        install = make_install(base / "Games")
        library = base / "Documents"
        win = self._window(install, library)
        with _Excepthook() as hook:
            self._import(win, ["AGUA - Bx'treme.adx"])
            win.close()
            self.app.processEvents()
            win2 = self._window(install, library)
            tab = _live_button(win2, "Tracks")
            self.assertIsNotNone(tab)
            QTest.mouseClick(tab, Qt.MouseButton.LeftButton)
            self.app.processEvents()
        self.assertEqual(hook.seen, [])
        self.assertEqual(win2.page, "tracks")
        self.assertIsNotNone(_live_button(win2, "Import files…"))

    def test_tracks_page_renders_rows_and_drift_chip_both_kinds(self):
        from encore_studio import qt_app as qa
        for make, target, word in (
                (make_install, "Games", "Install"),
                (make_card, "card", "Card")):
            with self.subTest(kind=word):
                base = Path(tempfile.mkdtemp())
                made = make(base / target)
                # The window opens on the install dir itself, or on
                # the card root above the encore folder make_card made.
                root = made if word == "Install" else base / target
                library = base / "Documents"
                win = self._window(root, library)
                with _Excepthook() as hook:
                    self._import(win, ["Drift Song - A.adx",
                                       "Library Only - B.adx"])
                    # A second, different copy of one track on the
                    # target makes it a drift entry.
                    drift = win.layout.custom_tracks / "Drift Song - A.adx"
                    drift.write_bytes(adx_bytes(fill=7))
                    win._scan_cache = None  # the write above is outside
                    win.go("tracks")        # Studio; drop the snapshot
                    self.app.processEvents()
                self.assertEqual(hook.seen, [])
                self.assertEqual(win.page, "tracks")
                chips = [w.accessibleName()
                         for w in win.centralWidget().findChildren(qa.Chip)]
                self.assertIn(f"{word} + PC differ", chips)

    def test_every_done_exit_renders_at_full_width(self):
        """The audit: every page a Done step can exit to (Folder,
        Tracks, Graffiti, Mods, Backups) renders at full width for
        both target kinds, so no other flow's Done button is trapped
        the same way."""
        for make, target in ((make_install, "Games"), (make_card, "card")):
            base = Path(tempfile.mkdtemp())
            made = make(base / target)
            root = made if target == "Games" else base / target
            win = self._window(root, base / "Documents")
            self._import(win, ["AGUA - Bx'treme.adx"])
            for back in ("card", "tracks", "graffiti", "mods", "backups"):
                with self.subTest(target=target, back=back):
                    with _Excepthook() as hook:
                        win.done_text = "Done."
                        win.done_title = "WRITTEN"
                        win.done_undo = False
                        win.plan_back = back
                        win.go("done")
                        self.app.processEvents()
                        done = _live_button(win, "Done")
                        self.assertIsNotNone(done)
                        QTest.mouseClick(done, Qt.MouseButton.LeftButton)
                        self.app.processEvents()
                    self.assertEqual(hook.seen, [])
                    self.assertEqual(win.page, back)


if __name__ == "__main__":
    unittest.main()
