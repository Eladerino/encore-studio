"""Synthetic PC library tests. Temporary folders stand in for the card
and for Documents; no real home folder, registry or card is touched.
Both temporary folders share one real filesystem, so per-volume
arithmetic is tested with injected free space and volume identity, not
by pretending a temporary folder is an SD card.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import has_ffmpeg, make_card, png_bytes, tone_adx_bytes, tree_snapshot
from encore_studio import (
    Refusal, apply_plan, default_library_dir, detect_layout, documents_dir,
    list_tracks, plan_adopt_unmanaged, plan_disable_tracks,
    plan_enable_tracks, plan_graffiti_import, plan_install_tracks,
    plan_remove_library_tracks, undo_last,
)
from encore_studio.transactions import JOURNAL_ALLOWANCE, _finish_plan, _space_refusals


class DocumentsTests(unittest.TestCase):
    def test_default_is_documents_encore_studio_no_drive_assumed(self):
        home = Path("/somewhere/a user")
        self.assertEqual(default_library_dir(home=home, system="linux"),
                         home / "Documents" / "Encore Studio")
        self.assertEqual(default_library_dir(home=home, system="win32",
                                             registry_value=None),
                         home / "Documents" / "Encore Studio")

    def test_redirected_windows_documents_and_bad_values(self):
        # Path belongs to the host running the test, so the injected
        # registry value has to be absolute there: a real Windows
        # value carries a drive letter (or is a UNC share), and a
        # drive-less "/redirected/Documents" is not absolute on
        # Windows at all. That drive-less shape is a bad value below,
        # not the redirected case.
        on_windows = sys.platform.startswith("win")
        if on_windows:
            home = Path(r"C:\Users\a user")
            stored = r"D:\redirected\Documents"
        else:
            home = Path("/users/a user")
            stored = "/redirected/Documents"
        redirected = documents_dir(home=home, system="win32",
                                   registry_value=stored)
        self.assertEqual(redirected, Path(stored))
        if on_windows:
            share = r"\\server\share\Documents"
            self.assertEqual(
                documents_dir(home=home, system="win32", registry_value=share),
                Path(share))
        expanded = documents_dir(home=home, system="win32",
                                 registry_value="%USERPROFILE%/Documents")
        self.assertEqual(expanded, home / "Documents")
        bad_values = ["", "relative/Documents",
                      "%NO_SUCH_VAR_XYZ%/Documents", 7]
        if on_windows:
            bad_values.append("/redirected/Documents")  # no drive letter
        for bad in bad_values:
            self.assertEqual(
                documents_dir(home=home, system="win32", registry_value=bad),
                home / "Documents", bad)

    def test_override_is_the_exact_root(self):
        self.assertEqual(default_library_dir("/tmp/chosen library"),
                         Path("/tmp/chosen library"))


@unittest.skipUnless(has_ffmpeg(), "ffmpeg needed for synthetic ADX")
class PcLibraryTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        base = Path(self.td.name)
        self.root = base / "card"
        self.encore = make_card(self.root)
        self.library = base / "Documents" / "Encore Studio"
        self.layout = detect_layout(self.root, library_base=self.library)
        self.src = base / "incoming"
        self.src.mkdir()
        self.a = tone_adx_bytes(440, 1.0)
        self.b = tone_adx_bytes(660, 1.0)
        self.c = tone_adx_bytes(880, 0.5)

    def tearDown(self):
        self.td.cleanup()

    def incoming(self, name, data):
        p = self.src / name
        p.write_bytes(data)
        return p

    def install(self, name="One.adx", data=None, destination="active"):
        return apply_plan(self.layout, plan_install_tracks(
            self.layout, [self.incoming(name, self.a if data is None else data)],
            destination=destination))

    def test_journal_and_backups_on_pc_root_tagged_no_card_studio_folder(self):
        result = self.install()
        self.assertTrue(str(result.journal).startswith(str(self.library)))
        text = result.journal.read_text()
        self.assertNotIn(self.td.name, text)  # no personal absolute path
        ops = json.loads(text.splitlines()[0])["operations"]
        self.assertEqual([o["target"]["root"] for o in ops], ["library", "card"])
        self.assertEqual(ops[1]["target"]["path"],
                         "jsrf-encore/custom_tracks/One.adx")
        self.assertFalse((self.root / "switch" / "jsrf-encore-studio").exists())
        leftovers = [p.name for p in self.root.rglob("*") if ".tmp" in p.name]
        self.assertEqual(leftovers, [])

    def test_drift_refuses_both_directions_and_changes_neither(self):
        self.install()
        (self.encore / "custom_tracks" / "One.adx").write_bytes(self.b)
        entry = list_tracks(self.layout)[0]
        self.assertEqual(entry.state, "drift")
        self.assertFalse(entry.managed)
        for plan in (plan_disable_tracks(self.layout, ["One.adx"]),
                     plan_enable_tracks(self.layout, ["One.adx"]),
                     plan_adopt_unmanaged(self.layout, ["One.adx"]),
                     plan_remove_library_tracks(self.layout, ["One.adx"])):
            self.assertFalse(plan.ok, plan.summary(self.layout))
        self.assertEqual((self.encore / "custom_tracks" / "One.adx").read_bytes(), self.b)
        self.assertEqual((self.library / "tracks" / "One.adx").read_bytes(), self.a)

    def test_unmanaged_disable_copies_master_first_and_undo_restores_shape(self):
        (self.encore / "custom_tracks" / "Hand.adx").write_bytes(self.c)
        plan = plan_disable_tracks(self.layout, ["Hand.adx"])
        self.assertTrue(plan.ok, plan.summary(self.layout))
        self.assertEqual([(o.kind, o.volume) for o in plan.operations],
                         [("add", "library"), ("remove", "card")])
        self.assertIn("copied into this PC library", " ".join(plan.warnings))
        apply_plan(self.layout, plan)
        self.assertEqual((self.library / "tracks" / "Hand.adx").read_bytes(), self.c)
        self.assertFalse((self.encore / "custom_tracks" / "Hand.adx").exists())
        undo_last(self.layout)
        self.assertEqual((self.encore / "custom_tracks" / "Hand.adx").read_bytes(), self.c)
        self.assertFalse((self.library / "tracks" / "Hand.adx").exists())
        self.assertEqual(list_tracks(self.layout)[0].state, "unmanaged")

    def test_second_computer_sees_unmanaged_and_leaves_them_alone(self):
        self.install()
        other_library = Path(self.td.name) / "other pc" / "Documents" / "Encore Studio"
        other = detect_layout(self.root, library_base=other_library)
        self.assertEqual([(e.name, e.state) for e in list_tracks(other)],
                         [("One.adx", "unmanaged")])
        apply_plan(other, plan_install_tracks(
            other, [self.incoming("Two.adx", self.b)]))
        undo_last(other)
        self.assertEqual((self.encore / "custom_tracks" / "One.adx").read_bytes(), self.a)
        self.assertFalse((self.encore / "custom_tracks" / "Two.adx").exists())

    def test_space_arithmetic_per_volume_and_same_volume_total(self):
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx", self.a)])
        self.assertEqual(plan.card_byte_cost, len(self.a))
        self.assertEqual(plan.library_byte_cost, len(self.a) + JOURNAL_ALLOWANCE)
        self.assertEqual(_space_refusals(10, 10, 10, 10, same_volume=False), [])
        self.assertIn("same volume",
                      _space_refusals(10, 10, 15, 15, same_volume=True)[0])
        self.assertIn("on the card", _space_refusals(11, 0, 10, 99, False)[0])
        self.assertIn("on this PC", _space_refusals(0, 11, 99, 10, False)[0])

        fresh = plan_install_tracks(self.layout, [self.incoming("Two.adx", self.b)])
        fresh.refusals.clear()
        _finish_plan(self.layout, fresh,
                     card_free_bytes=fresh.card_byte_cost,
                     library_free_bytes=fresh.library_byte_cost,
                     same_volume=True)
        self.assertFalse(fresh.ok)  # one volume cannot spend its free space twice

        self.install()
        disable = plan_disable_tracks(self.layout, ["One.adx"])
        self.assertEqual(disable.card_byte_cost, 0)
        self.assertEqual(disable.library_byte_cost, len(self.a) + JOURNAL_ALLOWANCE)

    def test_pc_space_refusal_before_first_write(self):
        before = tree_snapshot(self.root)
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx", self.a)],
                                   card_free_bytes=10**9, library_free_bytes=100)
        self.assertFalse(plan.ok)
        self.assertIn("on this PC", " ".join(plan.refusals))
        with self.assertRaises(Refusal):
            apply_plan(self.layout, plan)
        self.assertEqual(tree_snapshot(self.root), before)
        self.assertFalse(self.library.exists())

    def test_library_only_and_graffiti_write_nothing_to_card(self):
        before = tree_snapshot(self.root)
        self.install(destination="library")
        art = self.incoming("piece.png", png_bytes(37, 21))
        plan = plan_graffiti_import(self.layout, [art], "xl")
        self.assertEqual(plan.card_byte_cost, 0)
        self.assertIn("writes nothing to the card", plan.summary(self.layout))
        apply_plan(self.layout, plan)
        self.assertEqual(tree_snapshot(self.root), before)
        self.assertEqual((self.library / "graffiti" / "xl" / "piece.png").read_bytes(),
                         art.read_bytes())

    def test_graffiti_prep_is_pc_only_even_beside_an_old_folder(self):
        (self.root / "switch" / "jsrf-unleashed").mkdir()
        layout = detect_layout(self.root, library_base=self.library)
        art = self.incoming("piece.png", png_bytes())
        self.assertTrue(plan_graffiti_import(layout, [art], "s").ok)
        self.assertFalse(plan_install_tracks(
            layout, [self.incoming("One.adx", self.a)]).ok)  # card staging blocked

    def test_replace_backs_up_both_volumes_and_undo_restores_both(self):
        self.install()
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx", self.b)],
                                   on_conflict="replace")
        self.assertEqual(plan.backup_bytes, 2 * len(self.a))
        result = apply_plan(self.layout, plan)
        backups = sorted((self.library / "backups" / result.id).iterdir())
        self.assertEqual([p.read_bytes() for p in backups], [self.a, self.a])
        undo_last(self.layout)
        self.assertEqual((self.library / "tracks" / "One.adx").read_bytes(), self.a)
        self.assertEqual((self.encore / "custom_tracks" / "One.adx").read_bytes(), self.a)

    def test_undo_after_card_moves_and_undo_space_refusal(self):
        self.install()
        moved = Path(self.td.name) / "another drive letter"
        self.root.rename(moved)
        layout = detect_layout(moved, library_base=self.library)
        with self.assertRaises(Refusal) as cm:
            undo_last(layout, card_free_bytes=10**9, library_free_bytes=10)
        self.assertEqual(cm.exception.code, "no_space")
        undo_last(layout)
        self.assertFalse((moved / "switch" / "jsrf-encore" / "custom_tracks"
                          / "One.adx").exists())
        self.assertFalse((self.library / "tracks" / "One.adx").exists())
        save = moved / "switch" / "jsrf-encore" / "save" / "save.bin"
        self.assertEqual(save.read_bytes(), b"synthetic save bytes" * 10)

    def test_game_and_save_sources_refused_and_active_master_not_removed(self):
        for folder in ("game", "save"):
            p = self.encore / folder / "evil.adx"
            p.write_bytes(self.a)
            plan = plan_install_tracks(self.layout, [p])
            self.assertFalse(plan.ok)
            self.assertEqual(plan.operations, [])
        self.install()
        plan = plan_remove_library_tracks(self.layout, ["One.adx"])
        self.assertFalse(plan.ok)
        self.assertIn("Disable it first", " ".join(plan.conflicts))

    def test_library_install_under_differing_card_copy_refused(self):
        (self.encore / "custom_tracks" / "One.adx").write_bytes(self.b)
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx", self.a)],
                                   destination="library", on_conflict="replace")
        self.assertFalse(plan.ok)
        self.assertIn("out of step", " ".join(plan.conflicts))


if __name__ == "__main__":
    unittest.main()
