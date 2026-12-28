"""Staging targets: the PC-install referencing pass (Dec 28, 2026).

Brandon's live run proved a PC install folder stages end to end, but
with one chosen the UI still called it a Switch SD card everywhere:
the checklist's first row, the help column, the Tracks/Mods/Backups
pages and the Review. These tests pin the fix: every target-dependent
string is built from detection.target_words, card wording stays
byte-identical to what the app has always said, install wording names
the install folder, and a full stage + undo round trip on a dummy PC
install (in the real C:\\Games\\JSRF Encore shape) behaves exactly
like the card round trip.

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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from helpers import has_ffmpeg, make_card, make_install, tone_adx_bytes

from encore_studio import (Refusal, apply_plan, checklist, detect_layout,
                           plan_install_tracks, target_words, undo_last)

try:
    from PySide6.QtWidgets import QApplication, QLabel
    from encore_studio.qt_app import Strip
    HAVE_QT = True
except Exception:
    HAVE_QT = False


def make_real_install(root: Path) -> Path:
    """Brandon's PC install shape, from the Dec 26-27 records:
    C:\\Games\\JSRF Encore holds game/, save/, options.txt, a settings
    file, portable.txt, VERSION, the launcher exe and engine/. Dummy
    contents only."""
    install = make_install(root)
    (install / "portable.txt").write_text("portable\n", encoding="utf-8")
    (install / "VERSION").write_text("synthetic\n", encoding="utf-8")
    (install / "JSRF Encore.exe").write_bytes(b"synthetic launcher" * 10)
    return install


class TargetWordsTests(unittest.TestCase):
    def test_card_words_are_the_historic_strings(self):
        w = target_words("card")
        self.assertEqual(w.noun, "SD card")
        self.assertEqual(w.the, "the card")
        self.assertEqual(w.on_cap, "On the card")
        self.assertEqual(w.on_low, "on the card")
        self.assertEqual(w.to, "to the card")
        self.assertEqual(w.from_, "from the card")
        self.assertEqual(w.off, "off the card")
        self.assertEqual(w.changed_cap, "Changed on card")
        self.assertEqual(w.copy_noun, "card copy")
        self.assertEqual(w.only_adj, "card-only")
        self.assertEqual(w.space_name, "Card")
        self.assertEqual(w.short, "Card")
        self.assertEqual(w.leave_title, "Leave the card in")
        self.assertEqual(w.not_touched_title,
                         "The card is not being touched")
        self.assertEqual(w.checking, "Studio is checking this card")
        self.assertEqual(w.records, "this card's change records")
        # Unknown kinds read as card, the only kind older builds made.
        self.assertEqual(target_words(None), w)

    def test_install_words_name_the_install_folder(self):
        w = target_words("install")
        self.assertEqual(w.the, "the install folder")
        self.assertEqual(w.on_low, "in the install folder")
        self.assertEqual(w.to, "into the install folder")
        self.assertEqual(w.changed_cap, "Changed in install")
        self.assertEqual(w.copy_noun, "install copy")
        self.assertEqual(w.only_adj, "install-only")
        self.assertEqual(w.short, "Install")
        for text in (w.noun, w.the, w.on_cap, w.to, w.from_, w.off,
                     w.leave_title, w.not_touched_title, w.checking,
                     w.records):
            self.assertNotIn("card", text)


class InstallDetectionTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.base = Path(self.td.name)
        self.library = self.base / "Documents" / "Encore Studio"

    def tearDown(self):
        self.td.cleanup()

    def detect(self, path):
        return detect_layout(path, library_base=self.library)

    def test_real_pc_install_shape_detected_direct_and_by_parent(self):
        install = make_real_install(self.base / "Games")
        layout = self.detect(install)
        self.assertEqual(layout.kind, "install")
        self.assertEqual(layout.game_dir, install)
        by_parent = self.detect(self.base / "Games")
        self.assertEqual(by_parent.kind, "install")
        self.assertEqual(by_parent.game_dir, install)

    def test_install_checklist_names_install_things(self):
        install = make_real_install(self.base / "Games")
        layout = self.detect(install)
        lines = {line.id: line for line in checklist(layout)}
        self.assertEqual(lines["folder"].detail,
                         "This is a JSRF Encore install folder (game, "
                         "saves and settings in one folder).")
        self.assertEqual(lines["program"].status, "pass")
        self.assertIn("jsrf_recomp.exe", lines["program"].detail)
        self.assertIn("free on this drive", lines["free_space"].detail)

    def test_card_checklist_wording_unchanged(self):
        encore = make_card(self.base / "card")
        layout = self.detect(self.base / "card")
        self.assertEqual(layout.kind, "card")
        lines = {line.id: line for line in checklist(layout)}
        self.assertIn("free on this card", lines["free_space"].detail)
        self.assertEqual(lines["folder"].detail,
                         "This looks like the root of your SD card.")

    def test_unrelated_folder_refusal_names_both_target_kinds(self):
        other = self.base / "random"
        (other / "stuff").mkdir(parents=True)
        with self.assertRaises(Refusal) as cm:
            self.detect(other)
        self.assertEqual(cm.exception.code, "misclick")
        self.assertIn("Encore install folder", str(cm.exception))
        self.assertIn("SD card", str(cm.exception))

    def test_library_overlap_refusal_names_the_install(self):
        install = make_real_install(self.base / "Games")
        with self.assertRaises(Refusal) as cm:
            detect_layout(install, library_base=install / "Encore Studio")
        self.assertEqual(cm.exception.code, "library_on_card")
        self.assertIn("overlaps the install folder", str(cm.exception))


class InstallRoundTripTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.base = Path(self.td.name)
        self.library = self.base / "Documents" / "Encore Studio"
        self.install = make_real_install(self.base / "Games")
        self.layout = detect_layout(self.install,
                                    library_base=self.library)

    def tearDown(self):
        self.td.cleanup()

    @unittest.skipUnless(has_ffmpeg(), "needs ffmpeg for a tone ADX")
    def test_stage_and_undo_on_a_pc_install(self):
        src_dir = self.base / "incoming"
        src_dir.mkdir()
        src = src_dir / "Round trip.adx"
        src.write_bytes(tone_adx_bytes(2.0))
        plan = plan_install_tracks(self.layout, [src])
        self.assertTrue(plan.ok, plan.summary(self.layout))
        # The plan and its summary name the install, never a card.
        self.assertIn("into the install folder", plan.description)
        summary = plan.summary(self.layout)
        self.assertIn("in the install folder", summary)
        self.assertNotIn("on the card", summary)
        apply_plan(self.layout, plan)
        staged = self.install / "custom_tracks" / "Round trip.adx"
        self.assertEqual(staged.read_bytes(), src.read_bytes())
        undo_last(self.layout)
        self.assertFalse(staged.exists())

    @unittest.skipUnless(has_ffmpeg(), "needs ffmpeg for a tone ADX")
    def test_card_plan_wording_unchanged(self):
        encore = make_card(self.base / "card")
        layout = detect_layout(self.base / "card",
                               library_base=self.library)
        src_dir = self.base / "incoming2"
        src_dir.mkdir()
        src = src_dir / "Card song.adx"
        src.write_bytes(tone_adx_bytes(2.0))
        plan = plan_install_tracks(layout, [src])
        self.assertIn("onto the card", plan.description)
        self.assertIn("on the card", plan.summary(layout))


def _wait_for(test, predicate, what, timeout=15.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while not predicate() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    test.assertTrue(predicate(), f"timed out waiting for {what}")


def _texts(widget):
    """All the text a page shows: QLabel texts plus the section
    headings. Headings are painted Strip widgets, not QLabels, so
    their text lives in the accessible name and a QLabel-only sweep
    can never see it. That blind spot is what timed the install
    tracks test out on CI: the test is ffmpeg-gated, so it was
    silently skipped in Env A and on the VM (the two places it was
    reported as passing) and only ever ran where ffmpeg exists,
    where the wait condition could never become true no matter how
    long it pumped events. The app renders the heading correctly;
    the test was looking in the wrong channel."""
    parts = [w.text() for w in widget.findChildren(QLabel)]
    parts += [w.accessibleName() for w in widget.findChildren(Strip)]
    return " ".join(parts)


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class TargetWordingUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _window(self, target: Path):
        from encore_studio import qt_app as qa
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        library = Path(td.name) / "Documents"
        win = qa.StudioWindow(card_path=str(target),
                              library_dir=library)
        self.addCleanup(win.close)
        _wait_for(self, lambda: not win.busy, "the first checks")
        return win

    def test_install_checklist_page_names_the_install(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: None)
        install = make_real_install(base / "Games")
        win = self._window(install)
        win.go("card")
        _wait_for(self, lambda: "Encore install folder" in _texts(win),
                  "the install checklist")
        text = _texts(win)
        self.assertIn("Encore install folder", text)
        self.assertNotIn("Switch SD card", text)
        self.assertIn("Only running Encore can show that", text)
        self.assertNotIn("Only your Switch can show that", text)

    def test_card_checklist_page_wording_unchanged(self):
        base = Path(tempfile.mkdtemp())
        encore = make_card(base / "card")
        win = self._window(base / "card")
        win.go("card")
        _wait_for(self, lambda: "Switch SD card" in _texts(win),
                  "the card checklist")
        text = _texts(win)
        self.assertIn("Switch SD card", text)
        self.assertIn("Only your Switch can show that", text)

    @unittest.skipUnless(has_ffmpeg(), "needs ffmpeg for a tone ADX")
    def test_install_tracks_page_names_the_install(self):
        from encore_studio import (apply_plan, detect_layout,
                                   plan_install_tracks)
        base = Path(tempfile.mkdtemp())
        install = make_real_install(base / "Games")
        layout = detect_layout(install, library_base=base / "Documents")
        src = base / "One.adx"
        src.write_bytes(tone_adx_bytes(1))
        apply_plan(layout, plan_install_tracks(layout, [src]))
        win = self._window(install)
        win.go("tracks")
        _wait_for(self, lambda: "In the install folder" in _texts(win),
                  "the install tracks page")
        text = _texts(win)
        self.assertIn("In the install folder", text)
        self.assertNotIn("On the card", text)


if __name__ == "__main__":
    unittest.main()
