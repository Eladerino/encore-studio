"""V1 cuts accepted Dec 17, 2026, synthetic Linux folders only.

Manual update is About text only; save restore, presets, loudness
control, graffiti pack import and the holding folder are cut; the
labelled unpack warning stays; an existing Encore folder only, with
missing-folder repair and no fresh install; joined tracks gated until
hardware proves a real length bound, with no invented number.
"""
import dataclasses
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from helpers import make_card, png_bytes, tree_snapshot
import encore_studio
from encore_studio import (
    JOINED_TRACKS_GATED, MANUAL_UPDATE_ABOUT_TEXT, PREP_LABEL,
    ConvertOptions, GatedRefusal, Refusal, apply_missing_folder_repair,
    apply_plan, classify_own_game, detect_layout, inspect_zip,
    plan_enable_tracks, plan_install_tracks, plan_missing_folder_repair,
    render_mix_no_loop,
)
from encore_studio.transactions import Operation, Plan


def adx_bytes(fill=1):
    head = bytearray(36)
    head[:2] = b"\x80\x00"
    struct.pack_into(">H", head, 2, 32)
    head[4], head[5], head[6], head[7] = 3, 18, 4, 2
    struct.pack_into(">II", head, 8, 44100, 3200)
    head[18] = 3
    return bytes(head) + bytes([fill]) * (100 * 18 * 2)


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.base = Path(self.td.name)
        self.root = self.base / "card"
        self.library = self.base / "Documents" / "Encore Studio"

    def tearDown(self):
        self.td.cleanup()

    def card(self, **kw):
        self.encore = make_card(self.root, **kw)
        return detect_layout(self.root, library_base=self.library)


class CutSurfaceTests(Base):
    def test_cut_features_have_no_public_api(self):
        names = [n.lower() for n in dir(encore_studio)
                 if not n.startswith("_")]
        for needle in ("preset", "save_restore", "restore_save",
                       "holding", "pack_import", "import_pack",
                       "loudness", "loudnorm", "mixmanifest",
                       "parse_mix", "validate_mix", "write_mix",
                       "update_encore", "install_update", "download"):
            self.assertFalse([n for n in names if needle in n], needle)

    def test_manual_update_is_about_text_only(self):
        self.assertIn("Studio does not update JSRF Encore",
                      MANUAL_UPDATE_ABOUT_TEXT)
        self.assertIn("instructions that come with the Encore release",
                      MANUAL_UPDATE_ABOUT_TEXT)
        self.assertIn("Keep your game, saves and options",
                      MANUAL_UPDATE_ABOUT_TEXT)

    def test_no_loudness_control_in_options(self):
        fields = {f.name for f in dataclasses.fields(ConvertOptions)}
        self.assertFalse([f for f in fields if "loud" in f or "lufs" in f])
        with self.assertRaises(TypeError):
            ConvertOptions(loudness_lufs=-14.0)

    def test_cut_targets_forbidden_even_hand_made(self):
        layout = self.card(game="one_image")
        before = tree_snapshot(self.root)
        for target in (self.encore / "save" / "save.bin",
                       self.encore / "options.txt",
                       self.encore / "jsrf-encore.nro",
                       self.encore / "game" / "my copy.iso",
                       self.encore / "holding" / "my copy.iso"):
            plan = Plan("hostile", operations=[Operation(
                "remove", target, None, None, 0, "0" * 64, 1)])
            plan.card_free_bytes = plan.library_free_bytes = 10**9
            with self.assertRaises(Refusal) as cm:
                apply_plan(layout, plan)
            self.assertEqual(cm.exception.code, "forbidden_target", target)
        self.assertEqual(tree_snapshot(self.root), before)

    def test_unpack_warning_kept_and_labelled(self):
        d = self.base / "game"
        d.mkdir()
        (d / "my copy.iso").write_bytes(b"i" * 2048)
        detail = classify_own_game(d).detail
        self.assertIn("Warning, estimate only", detail)
        self.assertIn("a heuristic, not a requirement", detail)
        self.assertIn("Studio does not unpack your game", detail)
        self.assertNotIn("at least", detail)

    def test_graffiti_prep_wording_promises_no_pack(self):
        self.assertNotIn("pack", PREP_LABEL.lower())
        self.assertIn("cannot import custom graffiti yet", PREP_LABEL)


class ArchiveCutTests(Base):
    def make_zip(self, entries, name):
        p = self.base / name
        with zipfile.ZipFile(p, "w") as zf:
            for entry, data in entries:
                zf.writestr(entry, data)
        return p

    def test_png_pack_and_mix_recipe_refused_by_name(self):
        report = inspect_zip(self.make_zip(
            [("art/piece.png", png_bytes())], "art.zip"))
        self.assertFalse(report.ok)
        self.assertIn("graffiti pack import is not in this version",
                      str(report.refusals[0]))
        self.assertIn("individually", str(report.refusals[0]))
        for name in ("mix.txt", "Night.mix.txt"):
            report = inspect_zip(self.make_zip(
                [(name, "jsrf-mix 1\n"), ("01.adx", adx_bytes())],
                name + ".zip"))
            self.assertFalse(report.ok)
            self.assertIn("Joined tracks are not available",
                          "; ".join(str(r) for r in report.refusals))


class JoinedGateTests(Base):
    def test_render_refuses_before_anything_with_no_number(self):
        with self.assertRaises(GatedRefusal) as cm:
            render_mix_no_loop([], self.base / "Mix.adx",
                               acknowledge_no_loop=True)
        self.assertEqual(str(cm.exception), JOINED_TRACKS_GATED)
        self.assertFalse(any(c.isdigit() for c in JOINED_TRACKS_GATED))
        self.assertFalse((self.base / "Mix.adx").exists())

    def test_identifiable_joined_install_and_enable_refused(self):
        layout = self.card()
        src = self.base / "in"
        src.mkdir()
        track = src / "Joined.adx"
        track.write_bytes(adx_bytes())
        (src / "mix.txt").write_text("jsrf-mix 1\nname=Joined\n")
        for destination in ("active", "library"):
            plan = plan_install_tracks(layout, [track],
                                       destination=destination)
            self.assertFalse(plan.ok)
            self.assertIn("Joined tracks are not available",
                          " ".join(plan.refusals))
            self.assertEqual(plan.operations, [])
        # Same in the library: a master with its recipe cannot enable.
        masters = self.library / "tracks"
        masters.mkdir(parents=True)
        (masters / "Joined.adx").write_bytes(adx_bytes())
        (masters / "Joined.mix.txt").write_text("jsrf-mix 1\n")
        plan = plan_enable_tracks(layout, ["Joined.adx"])
        self.assertFalse(plan.ok)
        self.assertIn("Joined tracks are not available",
                      " ".join(plan.refusals))
        self.assertEqual(plan.operations, [])

    def test_sidecar_appearing_after_preview_blocks_apply(self):
        layout = self.card()
        src = self.base / "in"
        src.mkdir()
        track = src / "One.adx"
        track.write_bytes(adx_bytes())
        plan = plan_install_tracks(layout, [track])
        self.assertTrue(plan.ok, plan.summary(layout))
        (src / "mix.txt").write_text("jsrf-mix 1\nname=One\n")
        with self.assertRaises(Refusal) as cm:
            apply_plan(layout, plan)
        self.assertEqual(cm.exception.code, "gated")
        self.assertFalse((self.encore / "custom_tracks" / "One.adx").exists())

    def test_ordinary_track_still_stages(self):
        # No duration rule is invented: a plain ADX with no recipe is an
        # ordinary track, because Studio cannot tell it from one.
        layout = self.card()
        src = self.base / "in"
        src.mkdir()
        track = src / "One.adx"
        track.write_bytes(adx_bytes())
        (src / "mix.txt").write_text(
            "jsrf-mix 1\nname=Something Else\n\n[track]\nfile=One.adx\n")
        self.assertTrue(plan_install_tracks(layout, [track]).ok)


class FolderRepairTests(Base):
    def test_no_fresh_install_anywhere(self):
        empty = self.base / "empty"
        empty.mkdir()
        (self.base / "card2" / "switch").mkdir(parents=True)
        for path in (empty, self.base / "card2", self.base / "card2" / "switch"):
            before = tree_snapshot(self.base)
            with self.assertRaises(Refusal):
                detect_layout(path, library_base=self.library)
            self.assertEqual(tree_snapshot(self.base), before)
        # An empty jsrf-encore folder is detected as a folder, but it is
        # not an existing install and repair creates nothing in it.
        bare = self.base / "bare" / "switch" / "jsrf-encore"
        bare.mkdir(parents=True)
        layout = detect_layout(bare, library_base=self.library)
        plan = plan_missing_folder_repair(layout)
        self.assertFalse(plan.ok)
        self.assertIn("does not do a fresh install", plan.summary())
        with self.assertRaises(Refusal):
            apply_missing_folder_repair(layout, plan)
        self.assertEqual(list(bare.iterdir()), [])

    def test_repair_creates_only_custom_tracks(self):
        layout = self.card(custom=False)
        before = tree_snapshot(self.root)
        plan = plan_missing_folder_repair(layout)
        self.assertTrue(plan.ok, plan.summary())
        self.assertEqual(plan.folders, ("custom_tracks",))
        self.assertEqual(tree_snapshot(self.root), before)  # preview only
        self.assertEqual(apply_missing_folder_repair(layout, plan),
                         ("custom_tracks",))
        after = tree_snapshot(self.root)
        self.assertEqual(set(after) - set(before),
                         {"switch/jsrf-encore/custom_tracks/"})
        self.assertTrue(all(after[k] == v for k, v in before.items()))
        again = plan_missing_folder_repair(layout)
        self.assertEqual(again.folders, ())
        with self.assertRaises(Refusal):
            apply_missing_folder_repair(layout, again)

    def test_repair_refuses_file_variant_old_folder_and_missing_nro(self):
        layout = self.card(custom=False)
        (self.encore / "custom_tracks").write_bytes(b"a file")
        plan = plan_missing_folder_repair(layout)
        self.assertFalse(plan.ok)
        self.assertIn("Something else is where custom_tracks belongs",
                      plan.summary())
        (self.encore / "custom_tracks").unlink()
        (self.encore / "Custom_Tracks").mkdir()
        self.assertFalse(plan_missing_folder_repair(layout).ok)
        (self.encore / "Custom_Tracks").rmdir()
        (self.encore / "jsrf-encore.nro").unlink()
        self.assertFalse(plan_missing_folder_repair(layout).ok)
        (self.encore / "jsrf-encore.nro").write_bytes(b"nro")
        (self.root / "switch" / "jsrf-unleashed").mkdir()
        old = detect_layout(self.root, library_base=self.library)
        self.assertFalse(plan_missing_folder_repair(old).ok)
        self.assertFalse((self.encore / "custom_tracks").exists())

    def test_repair_drift_wrong_card_and_damaged_journal_refuse(self):
        layout = self.card(custom=False)
        plan = plan_missing_folder_repair(layout)
        (self.encore / "custom_tracks").mkdir()  # appeared after preview
        with self.assertRaises(Refusal):
            apply_missing_folder_repair(layout, plan)
        (self.encore / "custom_tracks").rmdir()
        plan = plan_missing_folder_repair(layout)
        from encore_studio import FolderRepairPlan
        wrong = FolderRepairPlan(plan.folders, (),
                                 dict(plan.card_fingerprint, encore=-1))
        with self.assertRaises(Refusal) as cm:
            apply_missing_folder_repair(layout, wrong)
        self.assertEqual(cm.exception.code, "wrong_card")
        journal = self.library / "journal"
        journal.mkdir(parents=True)
        (journal / "damaged.jsonl").write_bytes(b"")
        with self.assertRaises(Refusal):
            apply_missing_folder_repair(layout, plan)
        self.assertFalse((self.encore / "custom_tracks").exists())

    def test_hand_made_repair_plan_cannot_name_other_folders(self):
        from encore_studio import FolderRepairPlan
        layout = self.card(custom=False)
        good = plan_missing_folder_repair(layout)
        for folders in (("game",), ("save",), ("custom_tracks", "game")):
            with self.assertRaises(Refusal) as cm:
                apply_missing_folder_repair(layout, FolderRepairPlan(
                    folders, (), good.card_fingerprint))
            self.assertEqual(cm.exception.code, "forbidden_target")
        self.assertFalse((self.encore / "custom_tracks").exists())


if __name__ == "__main__":
    unittest.main()
