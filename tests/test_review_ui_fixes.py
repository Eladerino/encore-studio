"""Window fixes from the Dec 21 source sweep (Sheet row 566), outside
the job machinery. Qt tests skip cleanly where PySide6 is absent."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from helpers import png_bytes

try:
    from PySide6.QtWidgets import (QApplication, QLabel, QLineEdit,
                                   QScrollArea)
    HAVE_QT = True
except Exception:
    HAVE_QT = False


def _wait_done(test, window, timeout=10.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while window.busy and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    test.assertFalse(window.busy, "worker never finished")


def _texts(window):
    return " ".join(w.text() for w in window.findChildren(QLabel))


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class ReviewUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _window(self):
        from encore_studio import qt_app as qa
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        win = qa.StudioWindow(library_dir=Path(tmp.name))
        self.addCleanup(win.close)
        self.tmp = Path(tmp.name)
        return qa, win

    def test_install_of_found_tools_goes_back_with_a_note(self):
        qa, win = self._window()
        found = SimpleNamespace(ok=True)
        with mock.patch.object(qa.studio_tools, "find_tool",
                               return_value=found), \
                mock.patch.object(qa.studio_tools, "install") as inst:
            win._install_tools(["ffmpeg"])
            _wait_done(self, win)
        inst.assert_not_called()
        self.assertNotEqual(win.page, "working")
        self.assertIn("Nothing was downloaded", win.notice)
        win.go("tracks")
        self.assertEqual(win.notice, "")

    def test_leaving_a_zip_review_drops_its_plan(self):
        qa, win = self._window()
        closed = []
        win.zip_import = SimpleNamespace(close=lambda: closed.append(1))
        win.plan = object(); win.review_kind = "zip"
        win.go("about")
        self.assertEqual(closed, [1])
        self.assertIsNone(win.plan)
        self.assertEqual(win.review_kind, "")

    def test_typed_values_survive_a_redraw(self):
        qa, win = self._window()
        box = QLineEdit("old")
        win._bind_field(box, "convert_start")
        box.textEdited.emit("12.5")
        self.assertEqual(win.convert_start, "12.5")
        box.setText("programmatic")  # not the player's edit
        self.assertEqual(win.convert_start, "12.5")

    def test_pc_only_results_get_no_card_caveats(self):
        qa, win = self._window()
        for title in ("GRAFFITI MADE", "SONG READY", "SAVES COPIED",
                      "JOINED", "CONVERTED"):
            win.done_title = title; win.done_text = "Made it."
            win.done_undo = False; win.plan_back = "tracks"
            win.go("done")
            text = _texts(win)
            self.assertNotIn("Safely Remove Hardware before", text, title)
            self.assertNotIn("not proof of what is on the flash", text,
                             title)

    def test_picking_ffmpeg_drops_the_tool_snapshot(self):
        qa, win = self._window()
        with mock.patch.object(qa.QFileDialog, "getOpenFileName",
                               return_value=("/x/ffmpeg", "")), \
                mock.patch.object(qa, "set_ffmpeg_path"), \
                mock.patch.object(win, "_invalidate_tools") as inv:
            win._pick_ffmpeg()
        inv.assert_called()

    def test_excepthook_shows_and_logs_the_error(self):
        qa, win = self._window()
        saved = sys.excepthook
        self.addCleanup(setattr, sys, "excepthook", saved)
        lines = []
        with mock.patch.object(qa, "_log_line", side_effect=lines.append):
            qa._install_excepthook(win)
            with mock.patch.object(sys, "stderr", None):
                sys.excepthook(OSError, OSError("card gone"), None)
        self.assertIn("card gone", win.error)
        self.assertTrue(any("card gone" in ln for ln in lines))

    def test_import_titles_dialog_scrolls_with_buttons_outside(self):
        qa, win = self._window()
        names = [f"track{i:02d}.adx" for i in range(12)]
        dlg = qa._ImportTitlesDialog(win, names)
        self.addCleanup(dlg.deleteLater)
        scrolls = dlg.findChildren(QScrollArea)
        self.assertEqual(len(scrolls), 1)
        inner = scrolls[0].widget()
        for btn in dlg.findChildren(qa.Btn):
            self.assertFalse(inner.isAncestorOf(btn))
        self.assertEqual(len(dlg.titles()), 12)

    def test_preview_decodes_once_per_file_version(self):
        qa, win = self._window()
        png = self.tmp / "d.png"
        png.write_bytes(png_bytes(8, 8))
        tile = qa._Preview(png, "Checker")
        tile.resize(80, 80)
        first = tile._scaled_pixmap()
        self.assertIsNotNone(first)
        with mock.patch.object(qa, "QPixmap") as qp:
            again = tile._scaled_pixmap()
        qp.assert_not_called()
        self.assertIs(first, again)

    def test_choosing_a_folder_clears_the_selected_design(self):
        qa, win = self._window()
        win.sel_png = str(self.tmp / "gone.png")
        with mock.patch.object(qa.QFileDialog, "getExistingDirectory",
                               return_value=str(self.tmp)):
            win._choose_folder()
        self.assertIsNone(win.sel_png)


if __name__ == "__main__":
    unittest.main()
