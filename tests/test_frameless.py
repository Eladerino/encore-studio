"""Frameless window tests (Brandon's call, Dec 21, 2026).

The main window is frameless outside high contrast: the app's own
painted frame is the window border, with a hand-built title bar.
What can be proven headless is the frame logic (mode choice, resize
edge geometry, Qt edge mapping), the window's construction (flag set
or not, title bar present or not, button names), and the maximise
toggle's routing. What cannot: a real drag, Windows snap, hover
paint, and the look of the thing. Those need a real desktop and are
stated as owed in the checkpoint, not claimed here.

Needs PySide6, so it skips cleanly where Qt is absent and runs where
the app runs (and in CI, which installs PySide6).
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except Exception:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class FrameLogicTests(unittest.TestCase):
    def test_frame_mode_follows_high_contrast(self):
        from encore_studio import qt_app as qa
        self.assertEqual(qa.frame_mode(True), "native")
        self.assertEqual(qa.frame_mode(False), "frameless")
        self.assertEqual(qa.frame_mode(), "frameless")

    def test_resize_edges_interior_is_empty(self):
        from encore_studio import qt_app as qa
        self.assertEqual(qa.resize_edges(400, 300, 800, 600), ())
        self.assertEqual(qa.resize_edges(8, 8, 800, 600), ())  # at margin

    def test_resize_edges_each_side(self):
        from encore_studio import qt_app as qa
        self.assertEqual(qa.resize_edges(400, 0, 800, 600), ("top",))
        self.assertEqual(qa.resize_edges(400, 599, 800, 600), ("bottom",))
        self.assertEqual(qa.resize_edges(0, 300, 800, 600), ("left",))
        self.assertEqual(qa.resize_edges(799, 300, 800, 600), ("right",))

    def test_resize_edges_corners_combine(self):
        from encore_studio import qt_app as qa
        self.assertEqual(qa.resize_edges(0, 0, 800, 600), ("top", "left"))
        self.assertEqual(qa.resize_edges(799, 0, 800, 600), ("top", "right"))
        self.assertEqual(qa.resize_edges(0, 599, 800, 600),
                         ("bottom", "left"))
        self.assertEqual(qa.resize_edges(799, 599, 800, 600),
                         ("bottom", "right"))

    def test_resize_edges_band_is_narrower_than_shell_margins(self):
        from encore_studio import qt_app as qa
        # The shell keeps every control at least 14 px from the window
        # edge; the resize band must stay inside that, or an edge press
        # could land on a working control.
        self.assertLess(qa.RESIZE_MARGIN, 14)

    def test_qt_edges_mapping(self):
        from encore_studio import qt_app as qa
        self.assertEqual(qa._qt_edges(()), Qt.Edge(0))
        self.assertEqual(qa._qt_edges(("top", "left")),
                         Qt.Edge.TopEdge | Qt.Edge.LeftEdge)
        self.assertEqual(qa._qt_edges(("bottom", "right")),
                         Qt.Edge.BottomEdge | Qt.Edge.RightEdge)


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class FramelessWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _window(self):
        from encore_studio import qt_app as qa
        return qa.StudioWindow()

    def test_window_is_frameless_outside_high_contrast(self):
        from encore_studio import qt_app as qa
        if qa.HC:
            self.skipTest("high contrast is on in this process")
        win = self._window()
        try:
            self.assertTrue(win._frameless)
            self.assertTrue(win.windowFlags()
                            & Qt.WindowType.FramelessWindowHint)
        finally:
            win.close()

    def test_title_bar_and_buttons_present_with_names(self):
        from encore_studio import qt_app as qa
        if qa.HC:
            self.skipTest("high contrast is on in this process")
        win = self._window()
        try:
            bars = win.findChildren(qa.TitleBar)
            self.assertEqual(len(bars), 1)
            buttons = {b.kind: b for b in bars[0].findChildren(qa.TitleButton)}
            self.assertEqual(set(buttons), {"min", "max", "close"})
            self.assertEqual(buttons["min"].accessibleName(),
                             "Minimise window")
            self.assertEqual(buttons["max"].accessibleName(),
                             "Maximise window")
            self.assertEqual(buttons["close"].accessibleName(),
                             "Close window")
            # Keyboard reachability: real buttons in the tab order.
            for b in buttons.values():
                self.assertNotEqual(b.focusPolicy(),
                                    Qt.FocusPolicy.NoFocus)
        finally:
            win.close()

    def test_toggle_maximized_routes_by_state(self):
        from encore_studio import qt_app as qa
        if qa.HC:
            self.skipTest("high contrast is on in this process")
        win = self._window()
        try:
            with mock.patch.object(win, "isMaximized", return_value=False), \
                    mock.patch.object(win, "showMaximized") as show_max, \
                    mock.patch.object(win, "showNormal") as show_norm:
                win._toggle_maximized()
                show_max.assert_called_once_with()
                show_norm.assert_not_called()
            with mock.patch.object(win, "isMaximized", return_value=True), \
                    mock.patch.object(win, "showMaximized") as show_max, \
                    mock.patch.object(win, "showNormal") as show_norm:
                win._toggle_maximized()
                show_norm.assert_called_once_with()
                show_max.assert_not_called()
        finally:
            win.close()

    def test_high_contrast_keeps_the_native_frame(self):
        from encore_studio import qt_app as qa
        was = qa.HC
        qa.HC = True
        try:
            win = self._window()
            try:
                self.assertFalse(win._frameless)
                self.assertFalse(win.windowFlags()
                                 & Qt.WindowType.FramelessWindowHint)
                self.assertEqual(win.findChildren(qa.TitleBar), [])
            finally:
                win.close()
        finally:
            qa.HC = was


if __name__ == "__main__":
    unittest.main()
