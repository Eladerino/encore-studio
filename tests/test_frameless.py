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


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class CornerNotchTests(unittest.TestCase):
    """The board's frame cuts (kit.py .frame clip-path): the
    top-right corner is cut, a 22px leg, and the ground shows through
    the triangle. The frameless title strip is 34px tall, taller than
    the cut, and its first version filled its whole rect in the
    frame's own colour, painting the cut back in so the corner read
    square (shipped in 0.1.2; Brandon spotted the loss Dec 28, 2026).
    The bottom-left corner gained the matching cut the same day
    (Brandon's ask), which put the footer strip in the title strip's
    old position: it spans the frame's full width at the bottom, and
    its stylesheet fill would have painted the new cut back in.
    These tests pin the geometry and both strips' paint so neither
    notch can silently fill in again."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_cut_polygon_geometry(self):
        from encore_studio import qt_app as qa
        from PySide6.QtCore import QPointF
        self.assertEqual(qa.FRAME_CUT, 22)
        pts = list(qa.frame_cut_polygon(400, 300))
        self.assertEqual(pts, [QPointF(0, 0), QPointF(378, 0),
                               QPointF(400, 22), QPointF(400, 300),
                               QPointF(22, 300), QPointF(0, 278)])
        # The title strip's variant keeps the pre-cut outline exactly:
        # no bottom-left cut in its own rect.
        pts = list(qa.frame_cut_polygon(400, 300, bottom_left=False))
        self.assertEqual(pts, [QPointF(0, 0), QPointF(378, 0),
                               QPointF(400, 22), QPointF(400, 300),
                               QPointF(0, 300)])

    def test_title_bar_paint_stays_inside_the_cut(self):
        from encore_studio import qt_app as qa
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QColor, QImage, QPainter, QRegion
        from PySide6.QtWidgets import QWidget
        if qa.HC:
            self.skipTest("high contrast is on in this process")
        win = qa.StudioWindow()
        try:
            win.resize(1440, 900); win.show()
            self.app.processEvents()
            bar = win.findChildren(qa.TitleBar)[0]
            # Paint the strip alone onto a transparent image: where
            # the strip does not paint, the image stays transparent.
            # (A QImage, not a QPixmap: a pixmap has no alpha channel
            # to check. And no DrawWindowBackground flag: that paints
            # the palette background over the whole rect no matter
            # what the widget's own paint does, hiding the very
            # transparency this test is checking.)
            img = QImage(bar.size(), QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            painter = QPainter(img)
            bar.render(painter, QPoint(0, 0), QRegion(),
                       QWidget.RenderFlag.DrawChildren)
            painter.end()
            w = bar.width()
            # Deep in the cut triangle the strip paints nothing:
            # render() leaves the target's untouched black there,
            # never the strip's fill. (Alpha itself does not survive
            # render(), so the check is on the colour.)
            self.assertNotEqual(QColor(img.pixel(w - 3, 3)),
                                QColor("#141419"))
            # Left of the diagonal it paints its normal fill.
            self.assertEqual(QColor(img.pixel(w - 30, 3)),
                             QColor("#141419"))
        finally:
            win.close()

    def test_window_shows_ground_through_the_cut(self):
        from encore_studio import qt_app as qa
        from PySide6.QtGui import QColor
        if qa.HC:
            self.skipTest("high contrast is on in this process")
        win = qa.StudioWindow()
        try:
            win.resize(1440, 900); win.show()
            self.app.processEvents()
            img = win.grab().toImage()
            # Frame sits at (16, 14) inside the ground; the triangle
            # point is ground, the point left of the cut is frame.
            self.assertNotEqual(QColor(img.pixel(1421, 17)),
                                QColor("#141419"))
            self.assertEqual(QColor(img.pixel(1394, 17)),
                             QColor("#141419"))
        finally:
            win.close()

    def test_footer_paint_stays_inside_the_bottom_left_cut(self):
        from encore_studio import qt_app as qa
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QColor, QImage, QPainter, QRegion
        from PySide6.QtWidgets import QWidget
        if qa.HC:
            self.skipTest("high contrast is on in this process")
        bar = qa.FooterBar()
        try:
            bar.resize(400, 44)
            img = QImage(bar.size(), QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            painter = QPainter(img)
            bar.render(painter, QPoint(0, 0), QRegion(),
                       QWidget.RenderFlag.DrawChildren)
            painter.end()
            # Deep in the cut triangle the strip paints nothing
            # (render() leaves the target's untouched black there),
            # never its panel fill.
            self.assertNotEqual(QColor(img.pixel(3, 41)),
                                QColor("#0f0f14"))
            # Right of the diagonal, and above the triangle, it
            # paints its normal panel fill.
            self.assertEqual(QColor(img.pixel(30, 41)),
                             QColor("#0f0f14"))
            self.assertEqual(QColor(img.pixel(3, 10)),
                             QColor("#0f0f14"))
        finally:
            bar.close()

    def test_window_shows_ground_through_the_bottom_left_cut(self):
        from encore_studio import qt_app as qa
        from PySide6.QtGui import QColor
        if qa.HC:
            self.skipTest("high contrast is on in this process")
        win = qa.StudioWindow()
        try:
            win.resize(1440, 900); win.show()
            self.app.processEvents()
            img = win.grab().toImage()
            # Frame sits at (16, 14) inside the ground and is 872
            # tall here; the triangle point is ground, not the frame
            # fill and not the footer's panel colour, and the point
            # right of the diagonal is the footer's panel.
            self.assertNotEqual(QColor(img.pixel(19, 883)),
                                QColor("#141419"))
            self.assertNotEqual(QColor(img.pixel(19, 883)),
                                QColor("#0f0f14"))
            self.assertEqual(QColor(img.pixel(46, 883)),
                             QColor("#0f0f14"))
        finally:
            win.close()

    def test_ground_paints_no_halftone_dots(self):
        from encore_studio import qt_app as qa
        from PySide6.QtGui import QColor
        if qa.HC:
            self.skipTest("high contrast is on in this process")
        ground = qa.Ground()
        try:
            ground.resize(260, 260); ground.show()
            self.app.processEvents()
            img = ground.grab().toImage()
            # The old halftone loop drew a #25262f ellipse centred on
            # (6 + 13k, 6 + 13m), radius 1.5: at a centre the pixel
            # read the halftone colour exactly. Brandon asked for the
            # dots gone (Dec 28, 2026), like the dotted focus rect:
            # a former centre now reads the plain gradient, the same
            # as the ground a few pixels away from any centre.
            for x, y in ((6, 6), (19, 19), (32, 6), (6, 32)):
                self.assertNotEqual(QColor(img.pixel(x, y)),
                                    QColor("#25262f"))
            centre = QColor(img.pixel(6, 6))
            beside = QColor(img.pixel(12, 12))
            for got, near in ((centre.red(), beside.red()),
                              (centre.green(), beside.green()),
                              (centre.blue(), beside.blue())):
                self.assertLessEqual(abs(got - near), 3)
        finally:
            ground.close()

    def test_high_contrast_footer_paints_its_full_rect(self):
        from encore_studio import qt_app as qa
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QColor, QImage, QPainter, QRegion
        from PySide6.QtWidgets import QWidget
        was = qa.HC
        qa.HC = True
        try:
            bar = qa.FooterBar()
            try:
                bar.resize(400, 44)
                img = QImage(bar.size(), QImage.Format.Format_ARGB32)
                img.fill(Qt.GlobalColor.transparent)
                painter = QPainter(img)
                bar.render(painter, QPoint(0, 0), QRegion(),
                           QWidget.RenderFlag.DrawChildren)
                painter.end()
                # No cuts in high contrast: the corner is panel too.
                self.assertEqual(QColor(img.pixel(3, 41)),
                                 QColor("#0f0f14"))
            finally:
                bar.close()
        finally:
            qa.HC = was


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class NoFocusRectStyleTests(unittest.TestCase):
    """The platform style's dotted focus rectangle (PE_FrameFocusRect)
    must never reach Studio's own painted controls: they carry a
    focus_id and paint their own solid keyboard focus ring. Stock Qt
    widgets keep the native rectangle, and keyboard navigation itself
    (Tab movement, Enter activation) is untouched."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _proxy_on_recording_base(self):
        from encore_studio import qt_app as qa
        from PySide6.QtWidgets import QProxyStyle, QStyleFactory

        class Recording(QProxyStyle):
            def __init__(self):
                super().__init__(QStyleFactory.create("fusion"))
                self.seen = []

            def drawPrimitive(self, element, option, painter,
                              widget=None):
                self.seen.append(element)

        base = Recording()
        return qa.NoFocusRectStyle(base), base

    def test_focus_rect_swallowed_for_studio_controls_only(self):
        from encore_studio import qt_app as qa
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtWidgets import QPushButton, QStyle, QStyleOption
        proxy, base = self._proxy_on_recording_base()
        img = QImage(40, 40, QImage.Format.Format_ARGB32)
        painter = QPainter(img)
        opt = QStyleOption(); opt.rect = img.rect()
        tab = qa.TabBtn("Card", True)
        plain = QPushButton("stock")
        try:
            focus = QStyle.PrimitiveElement.PE_FrameFocusRect
            proxy.drawPrimitive(focus, opt, painter, tab)
            self.assertEqual(base.seen, [])
            proxy.drawPrimitive(focus, opt, painter, plain)
            self.assertEqual(base.seen, [focus])
            # Any other primitive still delegates, even for a tab.
            other = QStyle.PrimitiveElement.PE_Widget
            proxy.drawPrimitive(other, opt, painter, tab)
            self.assertEqual(base.seen, [focus, other])
        finally:
            painter.end(); tab.close(); plain.close()

    def test_install_app_style_wraps_the_current_style(self):
        from encore_studio import qt_app as qa
        qa.install_app_style(self.app)
        self.assertIsInstance(self.app.style(), qa.NoFocusRectStyle)

    def test_tab_still_reaches_a_tab_and_enter_still_selects_it(self):
        from encore_studio import qt_app as qa
        from PySide6.QtTest import QTest
        if qa.HC:
            self.skipTest("high contrast is on in this process")
        win = qa.StudioWindow()
        try:
            win.resize(1440, 900); win.show()
            self.app.processEvents()
            target = None
            for _ in range(40):
                QTest.keyClick(win, Qt.Key.Key_Tab)
                self.app.processEvents()
                fw = self.app.focusWidget()
                if isinstance(fw, qa.TabBtn) and fw.text() == "TRACKS":
                    target = fw; break
            self.assertIsNotNone(target,
                                 "Tab never reached the Tracks tab")
            self.assertNotEqual(target.focusPolicy(),
                                Qt.FocusPolicy.NoFocus)
            QTest.keyClick(target, Qt.Key.Key_Return)
            self.app.processEvents()
            self.assertEqual(win.page, "tracks")
        finally:
            win.close()


if __name__ == "__main__":
    unittest.main()
