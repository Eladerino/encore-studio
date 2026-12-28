"""Click-value regression tests (Brandon hands-on bug, Dec 21, 2026).

QAbstractButton.clicked carries a bool. PySide6 hands that bool to any
connected callable that declares a parameter, so every Studio button
whose on_click was written ``lambda k=key: ...`` received False
instead of its bound value: the tabs called ``go(False)`` and died on
``'bool' object has no attribute 'startswith'``, the track toggle
toggled False, the tool buttons acted on False, and so on. No test had
ever emitted a real click on a real button, so the suite stayed green
while the tabs never responded in any Qt build.

The button classes now swallow the bool at the connection point and
invoke on_click with no arguments, so bound defaults arrive intact.
These tests QTest-click real buttons (offscreen is enough for signal
semantics) and assert the bound value arrives. Every value test fails
on the unfixed tree and passes with the fix. Needs PySide6, so it
skips cleanly where Qt is absent and runs where the app runs (and in
CI, which installs PySide6).
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
    HAVE_QT = True
except Exception:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class ClickValueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _click(self, widget):
        """Show the widget in a host window and QTest-click its centre."""
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.addWidget(widget)
        host.show()
        self.app.processEvents()
        self.addCleanup(host.close)
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        return widget

    def test_btn_delivers_bound_value(self):
        from encore_studio import qt_app as qa
        seen = []
        self._click(qa.Btn("Do it", on_click=lambda n="ffmpeg": seen.append(n)))
        self.assertEqual(seen, ["ffmpeg"])

    def test_tabbtn_delivers_bound_value(self):
        from encore_studio import qt_app as qa
        seen = []
        self._click(qa.TabBtn("Tracks",
                              on_click=lambda k="tracks": seen.append(k)))
        self.assertEqual(seen, ["tracks"])

    def test_skewchip_delivers_bound_value(self):
        from encore_studio import qt_app as qa
        seen = []
        self._click(qa.SkewChip("Shelf",
                                on_click=lambda x="shelf-a": seen.append(x)))
        self.assertEqual(seen, ["shelf-a"])

    def test_toggle_delivers_bound_value(self):
        from encore_studio import qt_app as qa
        seen = []
        self._click(qa.Toggle(True,
                              on_click=lambda e="entry-1": seen.append(e)))
        self.assertEqual(seen, ["entry-1"])

    def test_radiocard_delivers_bound_value(self):
        from encore_studio import qt_app as qa
        seen = []
        card = qa.RadioCard(False,
                            on_click=lambda v="loop": seen.append(v))
        card.setFixedSize(140, 48)  # no layout standalone: give it an area
        self._click(card)
        self.assertEqual(seen, ["loop"])

    def test_zero_arg_on_click_still_works(self):
        from encore_studio import qt_app as qa
        seen = []
        self._click(qa.Btn("Plain", on_click=lambda: seen.append("hit")))
        self.assertEqual(seen, ["hit"])


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class TabNavigationClickTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_tab_clicks_navigate(self):
        from encore_studio import qt_app as qa
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        win = qa.StudioWindow(library_dir=Path(tmp.name))
        self.addCleanup(win.close)
        win.show()
        self.app.processEvents()
        self.assertEqual(win.page, "card")
        tabs = {b.property("focus_id"): b for b in win.findChildren(qa.TabBtn)}
        self.assertIn("tab:Tracks", tabs)
        self.assertIn("tab:Mods", tabs)
        self.assertIn("tab:Graffiti", tabs)
        QTest.mouseClick(tabs["tab:Tracks"], Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertEqual(win.page, "tracks")
        tabs = {b.property("focus_id"): b for b in win.findChildren(qa.TabBtn)}
        QTest.mouseClick(tabs["tab:Mods"], Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertEqual(win.page, "mods")
        tabs = {b.property("focus_id"): b for b in win.findChildren(qa.TabBtn)}
        QTest.mouseClick(tabs["tab:Graffiti"], Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertEqual(win.page, "graffiti")


if __name__ == "__main__":
    unittest.main()
