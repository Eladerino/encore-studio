"""Mods/Graffiti split (Dec 28, 2026): graffiti has its own tab again.

Until this pass the page keyed "graffiti" was shown under a Mods tab
and carried both halves: mod pack staging on top, graffiti shelves
below. The Dec 17 boards always gave Graffiti its own tab; Mods was
folded onto it when mod support landed. These tests pin the split:

- the tab bar shows Graffiti and Mods as separate tabs, in the board
  order (Folder, Tracks, Graffiti, Mods, Backups), with the UNTESTED
  chip on Mods only;
- each page holds only its own controls: no staging buttons on
  Graffiti, no shelves or Make graffiti on Mods;
- the flows report back to their own page: pack staging plans return
  to Mods, graffiti outcomes land in graffiti_note (never mods_note),
  and the Graffiti page lists the packs it made, read-only.

Synthetic folders and generated art only; no game data. Needs
PySide6, so it skips cleanly where Qt is absent.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from helpers import make_card, png_bytes  # noqa: E402

try:
    from PySide6.QtWidgets import (QAbstractButton, QApplication, QLabel)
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


def _texts(win):
    from encore_studio import qt_app as qa
    parts = [w.text() for w in win.findChildren(QLabel)]
    parts += [w.text for w in win.findChildren(qa.Strip)]
    return " ".join(parts)


def _buttons(win):
    # Btn paints its label upper-case; compare case-folded so the
    # assertions name the button, not its paint.
    return [b.text().casefold() for b in win.findChildren(QAbstractButton)]


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class SplitWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _fixture(self):
        """A synthetic card with stock graffiti names, one design on
        the M shelf, and one graffiti pack already made from it."""
        from encore_studio import detect_layout
        from encore_studio import mods
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        base = Path(td.name)
        root = base / "card"
        library = base / "Documents" / "Encore Studio"
        encore = make_card(root)
        (encore / "mods").mkdir()
        tex = encore / "game" / "Media" / "Mark" / "TEX"
        tex.mkdir(parents=True)
        for name, size in (("grf_0_1.prs", 128 * 128), ("grf_0_1.grf", 0),
                           ("grf_2_3.prs", 384 * 256)):
            (tex / name).write_bytes(bytes(size))
        bgm = encore / "game" / "Media" / "Z_ADX" / "BGM"
        bgm.mkdir(parents=True)
        (bgm / "concept.adx").write_bytes(b"")
        layout = detect_layout(root, library_base=library)
        art = base / "tag.png"
        art.write_bytes(png_bytes(128, 128))
        shelf = layout.library_dir / "graffiti" / "m"
        shelf.mkdir(parents=True)
        (shelf / "tag.png").write_bytes(png_bytes(128, 128))
        result = mods.make_graffiti(layout, art,
                                    mods.stock_graffiti(layout)[0])
        return root, library, layout, result.pack

    def _window(self, root, library):
        from encore_studio import qt_app as qa
        win = qa.StudioWindow(card_path=str(root), library_dir=library)
        self.addCleanup(win.close)
        win.show()
        _wait_for(self, lambda: not win.busy, "the first checks")
        return win

    def test_page_names(self):
        from encore_studio import qt_app as qa
        self.assertEqual(qa._page_name("graffiti"), "Graffiti")
        self.assertEqual(qa._page_name("mods"), "Mods")
        self.assertEqual(qa._page_name("card"), "Folder")

    def test_tabs_are_separate_and_mods_keeps_the_chip(self):
        root, library, _layout, _pack = self._fixture()
        win = self._window(root, library)
        from encore_studio import qt_app as qa
        tabs = {b.property("focus_id"): b
                for b in win.findChildren(qa.TabBtn)}
        self.assertEqual(
            [tabs[k].text() for k in ("tab:Folder", "tab:Tracks",
                                      "tab:Graffiti", "tab:Mods",
                                      "tab:Backups")],
            ["FOLDER", "TRACKS", "GRAFFITI", "MODS", "BACKUPS"])
        self.assertEqual(tabs["tab:Mods"].mini, "UNTESTED")
        self.assertIsNone(tabs["tab:Graffiti"].mini)
        win.go("mods")
        self.app.processEvents()
        self.assertEqual(win.page, "mods")
        win.go("graffiti")
        self.app.processEvents()
        self.assertEqual(win.page, "graffiti")

    def test_graffiti_page_has_no_staging_controls(self):
        root, library, _layout, pack = self._fixture()
        win = self._window(root, library)
        win.go("graffiti")
        _wait_for(self, lambda: "MADE ON THIS PC" in _texts(win),
                  "the made packs list")
        text = _texts(win)
        self.assertIn("CHOOSE A DESIGN", text)
        self.assertIn("MAKE IT INTO GRAFFITI", text)
        self.assertIn(pack, text)
        buttons = _buttons(win)
        self.assertIn("make graffiti…", buttons)
        self.assertIn("import png…", buttons)
        self.assertNotIn("replace a song…", buttons)
        self.assertFalse(any(b.startswith(("put ", "take "))
                             for b in buttons),
                         f"staging buttons leaked onto Graffiti: {buttons}")

    def test_mods_page_has_no_graffiti_controls(self):
        root, library, _layout, pack = self._fixture()
        win = self._window(root, library)
        win.go("mods")
        _wait_for(self, lambda: pack in _texts(win),
                  "the mod packs list")
        text = _texts(win)
        self.assertIn("MOD PACKS", text)
        self.assertNotIn("CHOOSE A DESIGN", text)
        self.assertNotIn("MADE ON THIS PC", text)
        buttons = _buttons(win)
        self.assertNotIn("make graffiti…", buttons)
        self.assertNotIn("import png…", buttons)

    def test_flows_report_to_their_own_page(self):
        root, library, layout, _pack = self._fixture()
        win = self._window(root, library)
        win.layout = layout
        backs = []
        win._plan = lambda make, back, kind="": backs.append(back)
        win._pack_on("Some pack")
        win._pack_off("Some pack")
        self.assertEqual(backs, ["mods", "mods"])
        backs.clear()
        with mock.patch.object(win, "_plan",
                               lambda make, back, kind="":
                               backs.append(back)), \
                mock.patch("encore_studio.qt_app.QFileDialog"
                           ".getOpenFileNames",
                           return_value=([str(root / "x.png")], "")):
            win._import_png()
        self.assertEqual(backs, ["graffiti"])


if __name__ == "__main__":
    unittest.main()
