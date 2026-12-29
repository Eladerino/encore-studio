"""Button behaviour tests (Brandon's ask, Dec 28, 2026).

Studio's painted controls painted exactly two states for years
(selected / not, enabled / not): no hover, no pressed, and the two
non-button clickables (list rows, graffiti previews) fired on the
mouse press itself, so a press could never be taken back. The
title-bar buttons were the one exception that already showed hover
and pressed. These tests pin the standard shape everywhere:

- hover and pressed are tracked states on the shared bases, and a
  disabled control never reports them;
- a row or preview arms on press and fires on release-inside only;
  a release outside cancels (it fires on press alone on the old
  code, so the press-only assertions fail there);
- Space on a row arms on press and fires on release, like a native
  button; Enter still fires at once;
- the boards' one sanctioned motion, the indeterminate busy bar,
  stays indeterminate (range 0..0) and the determinate progress bar
  keeps its callback range.

State paints themselves (which colour lands where) are desktop
judgement and are not asserted pixel by pixel here, beyond one
disabled-tab fill that used to be indistinguishable from enabled.

Needs PySide6, so it skips cleanly where Qt is absent and runs
where the app runs (and in CI, which installs PySide6).
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QColor, QEnterEvent, QKeyEvent, QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget
    HAVE_QT = True
except Exception:
    HAVE_QT = False


def _enter(widget):
    widget.enterEvent(QEnterEvent(QPointF(5, 5), QPointF(5, 5),
                                  QPointF(5, 5)))


def _leave(widget):
    widget.leaveEvent(QEvent(QEvent.Type.Leave))


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class HoverStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_button_hover_tracks_enter_and_leave(self):
        from encore_studio import qt_app as qa
        btn = qa.Btn("Do it", on_click=lambda: None)
        self.assertFalse(btn.show_hover())
        _enter(btn)
        self.assertTrue(btn.show_hover())
        _leave(btn)
        self.assertFalse(btn.show_hover())

    def test_disabled_button_reports_no_hover_or_pressed(self):
        from encore_studio import qt_app as qa
        btn = qa.Btn("Do it", on_click=lambda: None)
        btn.setEnabled(False)
        _enter(btn)
        self.assertFalse(btn.show_hover())
        self.assertFalse(btn.show_pressed())

    def test_chip_hover_only_when_clickable(self):
        from encore_studio import qt_app as qa
        live = qa.SkewChip("Shelf", on_click=lambda: None)
        _enter(live)
        self.assertTrue(live.show_hover())
        label = qa.SkewChip("Help", on=True)  # a marker, not a control
        _enter(label)
        self.assertFalse(label.show_hover())

    def test_row_hover_only_when_clickable(self):
        from encore_studio import qt_app as qa
        row = qa.Row(on_click=lambda: None)
        _enter(row)
        self.assertTrue(row.show_hover())
        plain = qa.Row()
        _enter(plain)
        self.assertFalse(plain.show_hover())


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class PressReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _host(self, widget):
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.addWidget(widget)
        host.show()
        self.app.processEvents()
        self.addCleanup(host.close)
        return host

    def test_button_pressed_state_while_held(self):
        from encore_studio import qt_app as qa
        seen = []
        btn = qa.Btn("Do it", on_click=lambda: seen.append(1))
        self._host(btn)
        QTest.mousePress(btn, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertTrue(btn.isDown())
        self.assertTrue(btn.show_pressed())
        self.assertEqual(seen, [])  # a button fires on release
        QTest.mouseRelease(btn, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertEqual(seen, [1])
        self.assertFalse(btn.show_pressed())

    def test_row_fires_on_release_not_press(self):
        from encore_studio import qt_app as qa
        seen = []
        row = qa.Row(on_click=lambda: seen.append(1))
        row.setFixedSize(300, 54)
        self._host(row)
        QTest.mousePress(row, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertTrue(row._armed)
        self.assertEqual(seen, [])  # the old code fired here
        QTest.mouseRelease(row, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertEqual(seen, [1])
        self.assertFalse(row._armed)

    def test_row_release_outside_cancels(self):
        from encore_studio import qt_app as qa
        seen = []
        row = qa.Row(on_click=lambda: seen.append(1))
        row.setFixedSize(300, 54)
        self._host(row)
        QTest.mousePress(row, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        QTest.mouseRelease(row, Qt.MouseButton.LeftButton,
                           pos=QPoint(-8, -8))
        self.app.processEvents()
        self.assertEqual(seen, [])
        self.assertFalse(row._armed)

    def test_row_drag_off_while_held_repaints(self):
        from encore_studio import qt_app as qa

        class CountingRow(qa.Row):
            paints = 0

            def paintEvent(self, e):
                self.paints += 1
                super().paintEvent(e)

        seen = []
        row = CountingRow(on_click=lambda: seen.append(1))
        row.setFixedSize(300, 54)
        self._host(row)
        QTest.mousePress(row, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertTrue(row._armed)
        before = row.paints
        # Drag off the row with the button still held. show_pressed()
        # reads the live pointer position, so the move has to repaint
        # or the pressed look sticks until something else paints
        # (Claude's row 1879 finding: 0 repaints on drag-out before
        # the _Focusable.mouseMoveEvent fix).
        move = QMouseEvent(QEvent.Type.MouseMove, QPointF(-20, -20),
                           QPointF(-20, -20), Qt.MouseButton.NoButton,
                           Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(row, move)
        self.app.processEvents()
        self.assertGreater(row.paints, before)
        QTest.mouseRelease(row, Qt.MouseButton.LeftButton,
                           pos=QPoint(-20, -20))
        self.app.processEvents()
        self.assertEqual(seen, [])  # the drag-out still cancels
        self.assertFalse(row._armed)

    def test_row_right_press_never_fires(self):
        from encore_studio import qt_app as qa
        seen = []
        row = qa.Row(on_click=lambda: seen.append(1))
        row.setFixedSize(300, 54)
        self._host(row)
        QTest.mouseClick(row, Qt.MouseButton.RightButton)
        self.app.processEvents()
        self.assertEqual(seen, [])

    def test_preview_fires_on_release_not_press(self):
        from encore_studio import qt_app as qa
        seen = []
        prev = qa._Preview(None, "Dark")
        prev.clicked = lambda: seen.append(1)
        prev.setFixedSize(120, 90)
        self._host(prev)
        QTest.mousePress(prev, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertEqual(seen, [])  # the old code fired on any press
        QTest.mouseRelease(prev, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertEqual(seen, [1])

    def test_row_full_click_still_fires_once(self):
        from encore_studio import qt_app as qa
        seen = []
        row = qa.Row(on_click=lambda: seen.append(1))
        row.setFixedSize(300, 54)
        self._host(row)
        QTest.mouseClick(row, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertEqual(seen, [1])


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class KeyboardShapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _focused_row(self):
        from encore_studio import qt_app as qa
        seen = []
        row = qa.Row(on_click=lambda: seen.append(1))
        row.setFixedSize(300, 54)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.addWidget(row)
        host.show()
        self.app.processEvents()
        self.addCleanup(host.close)
        row.setFocus()
        self.app.processEvents()
        return row, seen

    def test_row_space_arms_on_press_fires_on_release(self):
        row, seen = self._focused_row()
        press = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space,
                          Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(row, press)
        self.app.processEvents()
        self.assertEqual(seen, [])  # the old code fired on the press
        release = QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_Space,
                            Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(row, release)
        self.app.processEvents()
        self.assertEqual(seen, [1])

    def test_row_space_click_still_fires_once(self):
        row, seen = self._focused_row()
        QTest.keyClick(row, Qt.Key.Key_Space)
        self.app.processEvents()
        self.assertEqual(seen, [1])

    def test_row_enter_fires_at_once(self):
        row, seen = self._focused_row()
        QTest.keyClick(row, Qt.Key.Key_Return)
        self.app.processEvents()
        self.assertEqual(seen, [1])


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class DisabledPaintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _pixel(self, widget, x, y):
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.addWidget(widget)
        host.show()
        self.app.processEvents()
        self.addCleanup(host.close)
        return widget.grab().toImage().pixelColor(x, y)

    def test_disabled_tab_fill_differs_from_enabled(self):
        from encore_studio import qt_app as qa
        on = qa.TabBtn("Tracks", on_click=lambda: None)
        on.setFixedSize(160, 43)
        off = qa.TabBtn("Tracks", on_click=lambda: None)
        off.setFixedSize(160, 43)
        off.setEnabled(False)
        # (148, 6) is inside the skewed fill, clear of the label text.
        self.assertEqual(self._pixel(on, 148, 6), QColor("#09090c"))
        self.assertEqual(self._pixel(off, 148, 6), QColor("#0a0a0e"))

    def test_disabled_controls_paint_without_error(self):
        from encore_studio import qt_app as qa
        for w in (qa.Btn("Do it", on_click=lambda: None),
                  qa.Btn("Go", "primary", on_click=lambda: None),
                  qa.Toggle(True, on_click=lambda: None),
                  qa.RadioCard(False, on_click=lambda: None),
                  qa.SkewChip("Shelf", on_click=lambda: None),
                  qa.TabBtn("Mods", on_click=lambda: None)):
            w.setFixedSize(170, 48)  # Toggle/chip keep their own heights
            w.setEnabled(False)
            img = self._grab(w)
            self.assertFalse(img.isNull())

    def _grab(self, widget):
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.addWidget(widget)
        host.show()
        self.app.processEvents()
        self.addCleanup(host.close)
        return widget.grab().toImage()


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class SanctionedMotionTests(unittest.TestCase):
    """The boards' one motion rule: no animation except the progress
    bar. Pin the exception's shape so it cannot quietly grow a fake
    percentage or a time estimate."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_busy_bar_is_indeterminate(self):
        from encore_studio import qt_app as qa
        bar = qa.busy_bar()
        self.assertEqual((bar.minimum(), bar.maximum()), (0, 0))

    def test_progress_bar_is_callback_ranged(self):
        from encore_studio import qt_app as qa
        bar = qa.progress_bar("Working")
        self.assertEqual((bar.minimum(), bar.maximum()), (0, 1000))


if __name__ == "__main__":
    unittest.main()
