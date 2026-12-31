import json
import tempfile
import unittest
from pathlib import Path

from helpers import has_ffmpeg, make_card, png_bytes, tone_adx_bytes, tree_snapshot
from encore_studio import (
    DriftRefusal, Refusal, apply_plan, detect_layout,
    find_unclosed_journals, inspect_png, list_tracks, plan_disable_tracks,
    plan_enable_tracks, plan_graffiti_import, plan_install_tracks,
    plan_adopt_unmanaged, plan_remove_library_tracks, startup_status,
    undo_last,
)
from encore_studio.transactions import Operation, Plan, _seal_plan


@unittest.skipUnless(has_ffmpeg(), "ffmpeg needed for synthetic ADX")
class TransactionTests(unittest.TestCase):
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

    def protected(self):
        return {k: v for k, v in tree_snapshot(self.encore).items()
                if k.startswith("save") or k == "options.txt"}

    def test_dry_run_writes_nothing_and_lists_exact_files(self):
        one = self.incoming("One.adx", self.a)
        before = tree_snapshot(self.root)
        plan = plan_install_tracks(self.layout, [one])
        self.assertTrue(plan.ok, plan.summary(self.layout))
        self.assertEqual(tree_snapshot(self.root), before)
        self.assertEqual(len(plan.exact_files(self.layout)), 2)  # master plus card copy
        self.assertIn("PC library tracks/One.adx", plan.exact_files(self.layout)[0])
        self.assertIn("SD card", plan.exact_files(self.layout)[1])
        self.assertFalse(self.library.exists())
        self.assertIn("does not write your saves", plan.summary(self.layout))
        self.assertIn("not a full restore point", plan.summary(self.layout))
        self.assertIn("Undo can refuse", plan.summary(self.layout))
        self.assertGreaterEqual(plan.byte_cost, len(self.a))

    def test_apply_backup_journal_undo_byte_identity(self):
        (self.encore / "custom_tracks" / "Song.adx").write_bytes(self.a)
        (self.encore / "custom_tracks" / "Hand placed.adx").write_bytes(self.c)
        protected = self.protected()
        new = self.incoming("song.ADX", self.b)
        extra = self.incoming("Extra.adx", self.c)
        plan = plan_install_tracks(self.layout, [new, extra], on_conflict="replace")
        self.assertTrue(plan.ok, plan.summary(self.layout))
        self.assertEqual(plan.backup_bytes, len(self.a))
        result = apply_plan(self.layout, plan)
        # Case-folded replacement hit the existing file, no second copy.
        names = sorted(p.name for p in (self.encore / "custom_tracks").iterdir())
        self.assertEqual(names, ["Extra.adx", "Hand placed.adx", "Song.adx"])
        self.assertEqual((self.encore / "custom_tracks" / "Song.adx").read_bytes(), self.b)
        backups = list((self.layout.library_dir / "backups" / result.id).iterdir())
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), self.a)
        records = [json.loads(x) for x in result.journal.read_text().splitlines()]
        self.assertEqual(records[0]["event"], "begin")
        self.assertEqual(records[-1]["event"], "closed")
        self.assertEqual(self.protected(), protected)

        undo_last(self.layout)
        self.assertEqual((self.encore / "custom_tracks" / "Song.adx").read_bytes(), self.a)
        self.assertFalse((self.encore / "custom_tracks" / "Extra.adx").exists())
        self.assertEqual((self.encore / "custom_tracks" / "Hand placed.adx").read_bytes(), self.c)
        self.assertEqual(self.protected(), protected)

    def test_conflict_cap_name_and_bad_adx_refusals(self):
        (self.encore / "custom_tracks" / "Song.adx").write_bytes(self.a)
        plan = plan_install_tracks(self.layout, [self.incoming("SONG.adx", self.b)])
        self.assertFalse(plan.ok)
        self.assertIn("already there", plan.conflicts[0])
        dup = plan_install_tracks(self.layout, [self.incoming("X.adx", self.a),
                                                self.incoming("x.ADX", self.b)])
        self.assertTrue(dup.conflicts)
        long = plan_install_tracks(self.layout, [self.incoming("a" * 92 + ".adx", self.a)])
        self.assertIn("95 bytes", long.refusals[0])
        bad = plan_install_tracks(self.layout, [self.incoming("fake.adx", b"ID3" + bytes(500))])
        self.assertIn("not an ADX", bad.refusals[0])
        for i in range(63):
            (self.encore / "custom_tracks" / f"f{i:02d}.adx").write_bytes(self.a)
        over = plan_install_tracks(self.layout, [self.incoming("One more.adx", self.b)])
        self.assertFalse(over.ok)
        self.assertIn("at most 64", " ".join(over.refusals))
        self.assertIn("before", " ".join(over.refusals))

    def test_free_space_refusal_before_first_write(self):
        one = self.incoming("One.adx", self.a)
        before = tree_snapshot(self.root)
        plan = plan_install_tracks(self.layout, [one], card_free_bytes=100)
        self.assertFalse(plan.ok)
        self.assertIn("not enough free space", " ".join(plan.refusals))
        with self.assertRaises(Refusal):
            apply_plan(self.layout, plan)
        self.assertEqual(tree_snapshot(self.root), before)
        self.assertFalse(self.layout.library_dir.exists())

    def test_unclosed_journal_detected_and_blocks_changes(self):
        apply_plan(self.layout, plan_install_tracks(
            self.layout, [self.incoming("One.adx", self.a)]))
        journal = next((self.layout.library_dir / "journal").glob("*.jsonl"))
        lines = journal.read_text().splitlines()
        journal.write_text("\n".join(lines[:-1]) + "\n")  # pulled card shape
        self.assertTrue(startup_status(self.layout)["needs_attention"])
        self.assertEqual(len(find_unclosed_journals(self.layout)), 1)
        with self.assertRaises(Refusal) as cm:
            apply_plan(self.layout, plan_install_tracks(
                self.layout, [self.incoming("Two.adx", self.b)]))
        self.assertEqual(cm.exception.code, "unclosed_journal")

    def test_drift_refusal_on_undo_and_on_apply(self):
        one = self.incoming("One.adx", self.a)
        plan = plan_install_tracks(self.layout, [one])
        one.write_bytes(self.b)  # source changed since preview
        with self.assertRaises(DriftRefusal):
            apply_plan(self.layout, plan)
        one.write_bytes(self.a)
        apply_plan(self.layout, plan_install_tracks(self.layout, [one]))
        target = self.encore / "custom_tracks" / "One.adx"
        target.write_bytes(self.b)  # hand edited after the change
        with self.assertRaises(DriftRefusal) as cm:
            undo_last(self.layout)
        self.assertIn("no longer match", str(cm.exception))
        self.assertEqual(target.read_bytes(), self.b)  # not overwritten

    def test_enable_keeps_master_disable_removes_only_card_copy(self):
        apply_plan(self.layout, plan_install_tracks(
            self.layout, [self.incoming("One.adx", self.a)], destination="library"))
        self.assertFalse((self.encore / "custom_tracks" / "One.adx").exists())
        apply_plan(self.layout, plan_enable_tracks(self.layout, ["one.adx"]))
        self.assertEqual((self.encore / "custom_tracks" / "One.adx").read_bytes(), self.a)
        # The master stays on the PC. Enable is a copy, never a move.
        self.assertEqual((self.library / "tracks" / "One.adx").read_bytes(), self.a)
        self.assertEqual({e.name: e.state for e in list_tracks(self.layout)},
                         {"One.adx": "active"})
        apply_plan(self.layout, plan_disable_tracks(self.layout, ["One.adx"]))
        self.assertEqual((self.library / "tracks" / "One.adx").read_bytes(), self.a)
        self.assertEqual(list((self.encore / "custom_tracks").iterdir()), [])
        self.assertEqual({e.name: e.state for e in list_tracks(self.layout)},
                         {"One.adx": "disabled"})
        undo_last(self.layout)  # undo the disable, from the PC backup
        self.assertEqual((self.encore / "custom_tracks" / "One.adx").read_bytes(), self.a)
        self.assertEqual((self.library / "tracks" / "One.adx").read_bytes(), self.a)

    def test_unmanaged_listed_adopted_without_moving_and_untouched_by_undo(self):
        hand = self.encore / "custom_tracks" / "Hand placed.adx"
        hand.write_bytes(self.c)
        entries = {e.name: e for e in list_tracks(self.layout)}
        self.assertFalse(entries["Hand placed.adx"].managed)
        self.assertEqual(entries["Hand placed.adx"].state, "unmanaged")
        plan = plan_adopt_unmanaged(self.layout)
        self.assertTrue(plan.ok, plan.summary(self.layout))
        self.assertFalse(self.library.exists())  # dry run
        apply_plan(self.layout, plan)
        self.assertEqual(hand.read_bytes(), self.c)  # card copy untouched
        self.assertEqual((self.library / "tracks" / "Hand placed.adx").read_bytes(), self.c)
        self.assertTrue({e.name: e for e in list_tracks(self.layout)}
                        ["Hand placed.adx"].managed)
        apply_plan(self.layout, plan_install_tracks(
            self.layout, [self.incoming("One.adx", self.a)]))
        undo_last(self.layout)
        self.assertEqual(hand.read_bytes(), self.c)

    def test_remove_library_track_backed_up_and_undoable(self):
        apply_plan(self.layout, plan_install_tracks(
            self.layout, [self.incoming("One.adx", self.a)], destination="library"))
        plan = plan_remove_library_tracks(self.layout, ["One.adx"])
        self.assertEqual(plan.backup_bytes, len(self.a))
        apply_plan(self.layout, plan)
        self.assertFalse((self.layout.library_dir / "tracks" / "One.adx").exists())
        undo_last(self.layout)
        self.assertEqual((self.layout.library_dir / "tracks" / "One.adx").read_bytes(), self.a)

    def test_save_and_options_targets_are_forbidden(self):
        for target in (self.encore / "save" / "save.bin", self.encore / "options.txt",
                       self.encore / "jsrf-encore.nro"):
            plan = Plan("hostile", operations=[Operation(
                "remove", target, None, None, 0, "0" * 64, 1)])
            plan.card_free_bytes = plan.library_free_bytes = 10**9
            with self.assertRaises(Refusal) as cm:
                apply_plan(self.layout, plan)
            self.assertEqual(cm.exception.code, "plan_edited")
            # Sealed as if a planner had made it, it still cannot
            # reach a forbidden target.
            _seal_plan(plan)
            with self.assertRaises(Refusal) as cm:
                apply_plan(self.layout, plan)
            self.assertEqual(cm.exception.code, "forbidden_target")

    def test_old_folder_refuses_staging_plan(self):
        (self.root / "switch" / "jsrf-unleashed").mkdir()
        layout = detect_layout(self.root, library_base=self.library)
        plan = plan_install_tracks(layout, [self.incoming("One.adx", self.a)])
        self.assertFalse(plan.ok)
        self.assertIn("start JSRF Encore once", plan.refusals[0])

    def test_nothing_to_undo(self):
        with self.assertRaises(Refusal):
            undo_last(self.layout)


class GraffitiTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        base = Path(self.td.name)
        self.root = base / "card"
        self.encore = make_card(self.root)
        self.library = base / "Documents" / "Encore Studio"
        self.layout = detect_layout(self.root, library_base=self.library)
        self.src = base / "art"
        self.src.mkdir()

    def tearDown(self):
        self.td.cleanup()

    def test_png_checks_and_byte_identical_original_in_library_only(self):
        art = self.src / "piece.png"
        art.write_bytes(png_bytes(37, 21))
        result = inspect_png(art)
        self.assertTrue(result.ok, result.reason)
        self.assertEqual((result.info.width, result.info.height), (37, 21))
        self.assertTrue(result.info.has_alpha_channel)
        self.assertIn("has not been checked on a Switch yet",
                      " ".join(result.info.warnings))
        plan = plan_graffiti_import(self.layout, [art], "xl")
        self.assertTrue(plan.ok, plan.summary(self.layout))
        self.assertIn("Nothing on a shelf shows up in game", " ".join(plan.warnings))
        apply_plan(self.layout, plan)
        kept = self.layout.library_dir / "graffiti" / "xl" / "piece.png"
        self.assertEqual(kept.read_bytes(), art.read_bytes())
        self.assertFalse((self.encore / "graffiti").exists())
        again = plan_graffiti_import(self.layout, [art], "xl")
        self.assertTrue(again.conflicts)  # originals never overwritten
        undo_last(self.layout)
        self.assertFalse(kept.exists())

    def test_corrupt_and_non_png_refused_opaque_warned(self):
        bad = self.src / "bad.png"
        data = bytearray(png_bytes())
        data[-6] ^= 0xFF
        bad.write_bytes(bytes(data))
        self.assertFalse(inspect_png(bad).ok)
        fake = self.src / "fake.png"
        fake.write_bytes(b"not a png at all")
        self.assertIn("not a PNG", inspect_png(fake).reason)
        opaque = self.src / "opaque.png"
        opaque.write_bytes(png_bytes(color_type=2))
        result = inspect_png(opaque)
        self.assertTrue(result.ok)
        self.assertIn("pasted rectangle", " ".join(result.info.warnings))


if __name__ == "__main__":
    unittest.main()
