"""High contrast token mapping, Dec 17, 2026 (board F3).

Needs PySide6, so it skips cleanly where Qt is absent (the VM) and
runs where the app runs (the PC). The property under test is the one
the F3 fallback lives or dies on: text tokens sit on their paired
background tokens, inside the palette role pairs the system contrasts
against each other (Highlight/HighlightedText, Button/ButtonText,
Base/Text, Window/WindowText)."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except Exception:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class HighContrastTokenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _palette(self):
        # A palette whose roles are all distinct, with the classic
        # trap built in: Button inverted against Window.
        p = QPalette()
        R = QPalette.ColorRole
        vals = {
            R.Window: "#101010", R.WindowText: "#f0f0f0",
            R.Base: "#181818", R.Text: "#e8e8e8",
            R.Button: "#f0f0f0", R.ButtonText: "#101010",
            R.Highlight: "#ffff00", R.HighlightedText: "#000000",
            R.Mid: "#777777",
        }
        for role_, hex_ in vals.items():
            p.setColor(role_, QColor(hex_))
        p.setColor(QPalette.ColorGroup.Disabled, R.WindowText,
                   QColor("#555555"))
        p.setColor(QPalette.ColorGroup.Disabled, R.Button,
                   QColor("#222222"))
        p.setColor(QPalette.ColorGroup.Disabled, R.ButtonText,
                   QColor("#666666"))
        return p

    def test_tokens_follow_the_paired_roles(self):
        from encore_studio import qt_app as qa
        verdict = qa.apply_high_contrast(self._palette(), "System Font")
        self.assertIn("on;", verdict)
        self.assertEqual(qa.Y1.name(), "#ffff00")       # Highlight fill
        self.assertEqual(qa.INK.name(), "#000000")      # on Highlight
        self.assertEqual(qa.SEL_SUB.name(), "#000000")  # selected subtext
        self.assertEqual(qa.W.name(), "#f0f0f0")         # WindowText
        self.assertEqual(qa.PANEL.name(), "#101010")    # Window
        self.assertEqual(qa.WELL.name(), "#181818")     # Base
        self.assertEqual(qa.TX.name(), "#e8e8e8")       # Text, on Base
        self.assertEqual(qa.KBD.name(), "#f0f0f0")      # Button fill
        self.assertEqual(qa.BTNTX.name(), "#101010")    # ButtonText on it
        self.assertEqual(qa.DISBG.name(), "#222222")    # Disabled Button
        self.assertEqual(qa.DISTX.name(), "#666666")    # Disabled BtnText
        self.assertTrue(qa.HC)
        self.assertEqual(qa.F(12, 700).family(), "System Font")

    def test_apply_after_a_visible_window_refused(self):
        from encore_studio import qt_app as qa
        from PySide6.QtWidgets import QWidget
        w = QWidget(); w.show()
        try:
            with self.assertRaises(RuntimeError):
                qa.apply_high_contrast(self._palette(), "System Font")
        finally:
            w.close()


if __name__ == "__main__":
    unittest.main()
