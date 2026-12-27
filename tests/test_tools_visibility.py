"""Tools visibility after the once-only prompt (Dec 27, 2026).

The first-launch tools prompt is marked seen on any answer, so a
player who answered "I have my own copy" or "Not now" and never
found the tools used to get no sign of them on any main screen: the
only routes left were the Convert screen's Set up tools button and
the Tools page under About & Help, which nothing pointed at. The
shell now carries a passive missing-tools banner (the same banner
slot as the error and notice lines) with the same Set up tools
button the Mods and Convert screens use, for exactly as long as the
cached probe says a tool is missing. Qt tests skip cleanly where
PySide6 is absent."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import (QAbstractButton, QApplication,
                                   QLabel)
    HAVE_QT = True
except Exception:
    HAVE_QT = False

BANNER_TITLE = "TOOLS ARE NOT SET UP YET"


def _texts(window):
    # Only the current central widget: render() replaces it, and a
    # replaced generation can still be found on the window until it
    # is collected, which would mix old pages into the text.
    root = window.centralWidget() or window
    return " ".join(w.text() for w in root.findChildren(QLabel))


def _buttons(window, name):
    root = window.centralWidget() or window
    return [b for b in root.findChildren(QAbstractButton)
            if b.accessibleName() == name]


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class ToolsVisibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _window(self):
        from encore_studio import qt_app as qa
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        win = qa.StudioWindow(library_dir=Path(tmp.name))
        self.addCleanup(win.close)
        # Let the startup tool probe settle, so a late result cannot
        # overwrite the snapshot each test installs below.
        deadline = time.time() + 10.0
        while win._tool_thread is not None and time.time() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()
        return qa, win

    @staticmethod
    def _set_tools(win, ffmpeg_ok, vgmstream_ok):
        def status(ok):
            return SimpleNamespace(ok=ok, version="9.9-test",
                                   source="test", path="/test/tool",
                                   detail="")
        win._tool_cache = {"ffmpeg": status(ffmpeg_ok),
                           "vgmstream": status(vgmstream_ok)}
        win.render()

    def test_missing_tools_banner_names_what_is_missing(self):
        qa, win = self._window()
        self._set_tools(win, False, False)
        self.assertEqual(win._tools_missing(), ["ffmpeg", "vgmstream"])
        texts = _texts(win)
        self.assertIn(BANNER_TITLE, texts)
        self.assertIn("FFmpeg and vgmstream-cli not found", texts)
        self.assertIn("Settings > Tools", texts)
        self.assertEqual(len(_buttons(win, "Set up tools")), 1)

    def test_one_missing_tool_is_named_alone(self):
        qa, win = self._window()
        self._set_tools(win, True, False)
        self.assertEqual(win._tools_missing(), ["vgmstream"])
        texts = _texts(win)
        self.assertIn(BANNER_TITLE, texts)
        self.assertIn("vgmstream-cli not found", texts)
        self.assertNotIn("FFmpeg and vgmstream-cli", texts)

    def test_set_up_tools_button_opens_the_tools_page(self):
        qa, win = self._window()
        self._set_tools(win, False, True)
        _buttons(win, "Set up tools")[0].click()
        self.assertEqual(win.page, "about_tools")

    def test_no_banner_when_every_tool_is_found(self):
        qa, win = self._window()
        self._set_tools(win, True, True)
        self.assertEqual(win._tools_missing(), [])
        self.assertNotIn(BANNER_TITLE, _texts(win))
        self.assertEqual(_buttons(win, "Set up tools"), [])

    def test_no_banner_while_the_probe_is_still_running(self):
        qa, win = self._window()
        win._tool_cache = None
        win.render()
        self.assertEqual(win._tools_missing(), [])
        self.assertNotIn(BANNER_TITLE, _texts(win))

    def test_no_banner_on_the_tools_page_itself(self):
        qa, win = self._window()
        self._set_tools(win, False, False)
        win.go("about_tools")
        self.assertNotIn(BANNER_TITLE, _texts(win))
        # The page itself still carries the per-tool state.
        self.assertIn("FFMPEG NOT FOUND", _texts(win))


if __name__ == "__main__":
    unittest.main()
