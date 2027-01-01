"""Character stats: reading, editing and packing, and the page.

The character files here are made by the test: a MULT holding a NORM
holding a block of made-up numbers, with filler round it. No game data.
"""
from __future__ import annotations

import os
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from encore_studio import detect_layout, gamefiles, stats  # noqa: E402
from encore_studio.common import Refusal  # noqa: E402
from encore_studio.mods import (library_mods, list_packs,  # noqa: E402
                                plan_pack_on_card)
from encore_studio.transactions import apply_plan  # noqa: E402
from helpers import make_card, tree_snapshot  # noqa: E402

try:
    from PySide6.QtWidgets import (QAbstractButton, QApplication, QLabel,
                                   QLineEdit)
    HAVE_QT = True
except Exception:
    HAVE_QT = False

BY_NAME = {(s.name, s.group): s for s in stats.STATS}
STAMINA = BY_NAME["Stamina", stats.HEALTH]
CANS = BY_NAME["Most cans", stats.HEALTH]
TOP_SPEED = BY_NAME["Top speed", stats.SPEED]
JUMP_TIME = BY_NAME["Jump time", stats.JUMP]
SKID = BY_NAME["Skid from", stats.MOVE]


def made_block(stamina=80, cans=30) -> bytes:
    block = bytearray(b"\xA5" * 0x240)   # past what Studio names, too
    for s in stats.STATS:
        middle = (s.low + s.high) / 2 / s.scale
        struct.pack_into("<i" if s.is_int else "<f", block, s.at,
                         round(middle) if s.is_int else middle)
    struct.pack_into("<i", block, STAMINA.at, stamina)
    struct.pack_into("<i", block, CANS.at, cans)
    struct.pack_into("<f", block, TOP_SPEED.at, 1.62)
    return bytes(block)


def character_bytes(block: bytes, gap=64, tail=b"animation" * 50) -> bytes:
    """MULT(NORM(block, more), more), as the game's files nest."""
    norm = struct.pack("<4sI8x", b"NORM", 2)
    norm += struct.pack("<IIII", gap, gap + len(block), len(block), 0)
    norm = norm.ljust(gap, b"\0") + block + b"second"
    mult = struct.pack("<4sI8x", b"MULT", 1)
    mult += struct.pack("<IIII", 32, 32 + len(norm), len(norm), 0)
    return mult.ljust(32, b"\0") + norm + tail


class Case(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        base = Path(td.name)
        self.encore = make_card(base / "card")
        (self.encore / "mods").mkdir()
        self.player = self.encore / "game" / "Media" / "Player"
        self.player.mkdir(parents=True)
        self.beat = character_bytes(made_block())
        self.gum = character_bytes(made_block(70), gap=5000)
        (self.player / "Beat.bin").write_bytes(self.beat)
        (self.player / "Gum.bin").write_bytes(self.gum)
        (self.player / "SSizeCom.bin").write_bytes(b"\0" * 900)
        (self.player / "Beat.dat").write_bytes(b"model")
        self.library = base / "Documents" / "Encore Studio"
        self.layout = detect_layout(base / "card", self.library)
        self.card = base / "card"

    def people(self):
        return {c.name: c for c in stats.list_characters(self.layout).characters}

    def in_library(self, file="Beat.bin", pack="My characters") -> Path:
        return library_mods(self.layout) / pack / "Media" / "Player" / file


class CoreTests(Case):
    def test_the_table_is_sound(self):
        places = [s.at for s in stats.STATS]
        self.assertEqual(len(places), len(set(places)))
        self.assertEqual(len(places), 93)
        for s in stats.STATS:
            self.assertLessEqual(s.at + 4, stats.BLOCK_BYTES)
            self.assertLess(s.low, s.high)
        # Every number of moving is there again for the invincible item.
        moving = [s for s in stats.STATS if s.group == stats.POWER]
        for s in moving:
            twin = next(t for t in stats.STATS if t.at == s.at - 0x98)
            self.assertEqual((twin.name, twin.scale), (s.name, s.scale))

    def test_characters_are_found_and_named(self):
        people = self.people()
        self.assertEqual(sorted(people), ["Beat", "Gum"])  # no stats, no entry
        self.assertEqual(stats.get_stat(people["Gum"].stock, STAMINA), 70)
        self.assertEqual(stats.show(stats.get_stat(people["Beat"].stock, TOP_SPEED)),
                         "34.99")
        self.assertEqual(stats.character_name("TypeA.bin"), "Roboy")
        self.assertEqual(stats.character_name("Extra.bin"), "Extra")

    def test_hostile_files_have_no_stats(self):
        good = self.beat
        for bad in (b"", b"MULT", good[:40], good[:200], b"NORM" + good[4:],
                    good[:4] + b"\0" * 4 + good[8:],
                    good[:16] + b"\xff" * 4 + good[20:],
                    good[:24] + b"\xff" * 4 + good[28:],
                    good[:24] + b"\0" * 4 + good[28:]):
            self.assertIsNone(stats.find_block(bad))
            (self.player / "Bad.bin").write_bytes(bad)
            self.assertNotIn("Bad", self.people())

    def test_a_number_goes_in_and_comes_back(self):
        block = bytearray(made_block()); stock = bytes(block)
        for stat, value in ((STAMINA, 250), (TOP_SPEED, 60.5),
                            (JUMP_TIME, 1.5), (SKID, 120)):
            self.assertTrue(stats.set_stat(block, stock, stat, value))
            self.assertEqual(stats.show(stats.get_stat(block, stat)),
                             stats.show(value))
            self.assertTrue(stats.set_stat(block, stock, stat,
                                           stats.get_stat(stock, stat)))
        self.assertEqual(bytes(block), stock)

    def test_limits(self):
        block = bytearray(made_block()); stock = bytes(block)
        for value in (0, 1000, float("nan"), float("inf")):
            with self.assertRaises(Refusal):
                stats.set_stat(block, stock, STAMINA, value)
        for text in ("", "fast", "nan", "1e999"):
            with self.assertRaises(Refusal):
                stats.parse_value(text, STAMINA)
        self.assertEqual(stats.parse_value(" 1,5 ", JUMP_TIME), 1.5)
        # A file's own number beyond the limits is left as it is.
        struct.pack_into("<i", block, STAMINA.at, 5000)
        self.assertFalse(stats.set_stat(block, bytes(block), STAMINA, 5000))

    def test_save_changes_only_that_number_and_never_the_game(self):
        before = tree_snapshot(self.card)
        result = stats.save_characters(
            self.layout, {"Beat.bin": {TOP_SPEED.at: 60.0}})
        self.assertEqual(result.saved, ("Beat",))
        self.assertEqual(tree_snapshot(self.card), before)
        new = self.in_library().read_bytes()
        at = stats.find_block(self.beat) + TOP_SPEED.at
        self.assertEqual(new[:at] + self.beat[at:at + 4] + new[at + 4:], self.beat)
        self.assertEqual(self.people()["Beat"].changed, (TOP_SPEED,))
        self.assertEqual(self.people()["Gum"].changed, ())

    def test_a_second_save_keeps_the_first_and_what_else_the_pack_changed(self):
        stats.save_characters(self.layout, {"Beat.bin": {TOP_SPEED.at: 60.0}})
        path = self.in_library()
        path.write_bytes(path.read_bytes().replace(b"animation", b"ANIMATION"))
        stats.save_characters(self.layout, {"Beat.bin": {CANS.at: 99}})
        self.assertIn(b"ANIMATION", path.read_bytes())
        self.assertEqual(set(self.people()["Beat"].changed), {TOP_SPEED, CANS})

    def test_back_to_the_game_leaves_the_pack(self):
        stock = stats.get_stat(made_block(), TOP_SPEED)
        stats.save_characters(self.layout, {"Beat.bin": {TOP_SPEED.at: 60.0},
                                            "Gum.bin": {CANS.at: 5}})
        result = stats.save_characters(
            self.layout, {"Beat.bin": {TOP_SPEED.at: stock}})
        self.assertEqual(result.restored, ("Beat",))
        self.assertFalse(self.in_library().exists())
        self.assertTrue(self.in_library("Gum.bin").exists())
        stats.save_characters(self.layout, {"Gum.bin": {CANS.at: 30}})
        self.assertEqual(list_packs(self.layout), ())
        self.assertTrue(library_mods(self.layout).is_dir())

    def test_back_to_the_game_reaches_a_card_that_has_the_pack(self):
        stats.save_characters(self.layout, {"Beat.bin": {TOP_SPEED.at: 60.0}})
        apply_plan(self.layout, plan_pack_on_card(self.layout, "My characters"))
        on_card = self.encore / "mods" / "My characters" / "Media" / "Player" / "Beat.bin"
        self.assertNotEqual(on_card.read_bytes(), self.beat)
        stats.save_characters(self.layout, {"Beat.bin": {
            TOP_SPEED.at: stats.get_stat(made_block(), TOP_SPEED)}})
        apply_plan(self.layout, plan_pack_on_card(self.layout, "My characters"))
        self.assertEqual(on_card.read_bytes(), self.beat)

    def test_one_bad_number_saves_nobody(self):
        with self.assertRaises(Refusal):
            stats.save_characters(self.layout, {"Beat.bin": {CANS.at: 9},
                                                "Gum.bin": {CANS.at: 1000}})
        self.assertFalse(library_mods(self.layout).exists())

    def test_a_broken_pack_copy_is_named_and_replaced(self):
        self.in_library().parent.mkdir(parents=True)
        self.in_library().write_bytes(b"broken")
        listed = stats.list_characters(self.layout)
        self.assertTrue(any("Beat.bin" in p for p in listed.problems))
        stats.save_characters(self.layout, {"Beat.bin": {CANS.at: 9}})
        self.assertEqual(self.people()["Beat"].changed, (CANS,))

    def test_names_that_climb_out_are_refused(self):
        for leaf in ("../default.xbe", "..", "", "a/b.bin", ".Beat.bin", "No.bin"):
            with self.assertRaises(Refusal):
                gamefiles.read_game_file(self.layout, stats.PLAYER_DIR, leaf)

    @unittest.skipIf(sys.platform == "win32", "needs symlinks")
    def test_links_are_not_followed(self):
        outside = self.card.parent / "outside.bin"
        outside.write_bytes(self.beat)
        (self.player / "Link.bin").symlink_to(outside)
        self.assertNotIn("Link", self.people())
        with self.assertRaises(Refusal):
            gamefiles.read_game_file(self.layout, stats.PLAYER_DIR, "Link.bin")


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class PageTests(Case):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        from encore_studio import qt_app, settings
        patch = mock.patch.object(settings, "settings_dir",
                                  lambda: self.card.parent / "settings")
        patch.start(); self.addCleanup(patch.stop)
        self.win = qt_app.StudioWindow(self.card, self.library)
        self.addCleanup(self.win.deleteLater)
        self.addCleanup(self.win.close)
        self.win.go("stats")
        self.wait(lambda: self.win._stats_list is not None)

    def wait(self, predicate, timeout=15.0):
        deadline = time.time() + timeout
        while not predicate() and time.time() < deadline:
            self.app.processEvents(); time.sleep(0.01)
        self.app.processEvents()
        self.assertTrue(predicate())

    def box(self, stat):
        name = f"{stat.name}, {stats.GROUPS[stat.group]}"
        return next(e for e in self.win.centralWidget().findChildren(QLineEdit)
                    if e.accessibleName().startswith(name))

    def button(self, text):
        return next(b for b in self.win.centralWidget().findChildren(QAbstractButton)
                    if b.text().casefold() == text.casefold())

    def type(self, stat, text):
        edit = self.box(stat); edit.setText(text); edit.textEdited.emit(text)

    def said(self):
        return " ".join(w.text() for w in
                        self.win.centralWidget().findChildren(QLabel))

    def test_type_save_and_put_back(self):
        self.assertEqual(self.win.stats_pick, "Beat.bin")
        save = self.button("Save to my pack")
        self.assertFalse(save.isEnabled())
        self.type(CANS, "99")
        self.assertTrue(save.isEnabled())
        self.assertIn("game has 30", self.said())
        self.win.render()                       # a redraw keeps the typing
        self.assertEqual(self.box(CANS).text(), "99")
        self.win._stats_save()
        self.wait(lambda: self.win.page == "done")
        self.assertEqual(self.win.done_title, "STATS SAVED")
        self.assertIn("Beat saved", self.win.done_text)
        self.win.go("stats")
        self.wait(lambda: self.win._stats_list is not None)
        self.assertEqual(self.box(CANS).text(), "99")
        self.win._stats_reset(self.win._stats_list.characters[0])
        self.assertEqual(self.box(CANS).text(), "")
        self.win._stats_save()
        self.wait(lambda: self.win.page == "done")
        self.assertIn("back to the game's own", self.win.done_text)
        self.assertFalse(self.in_library().exists())

    def test_a_bad_number_holds_the_save(self):
        self.type(CANS, "1000")
        self.assertFalse(self.button("Save to my pack").isEnabled())
        self.assertIn("Beat: Most cans can be 1 to 99", self.said())
        self.type(CANS, "30")                   # as it was: no edit left
        self.assertEqual(self.win.stats_edits, {})

    def test_edits_outlive_the_page_but_not_the_folder(self):
        self.type(CANS, "99")
        self.win.go("mods"); self.win.go("stats")
        self.assertEqual(self.box(CANS).text(), "99")
        self.win._check_again(); self.win.go("stats")
        self.wait(lambda: self.win._stats_list is not None)
        self.assertEqual(self.box(CANS).text(), "99")
        other = make_card(self.card.parent / "other")
        self.win.layout = detect_layout(other, self.library)
        self.win.render()
        self.assertEqual(self.win.stats_edits, {})
        self.wait(lambda: self.win._stats_list is not None)
        self.assertIn("No characters found", self.said())


if __name__ == "__main__":
    unittest.main()
