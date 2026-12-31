"""Adversarial synthetic tests for the Dec 17 core safety fixes.

Linux temporary folders only. These prove the portable logic, never
Windows, FAT32, exFAT, OneDrive, readers or a real card.
"""
import json
import os
import struct
import tempfile
import unicodedata
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from helpers import make_card, png_bytes
from encore_studio import (
    Refusal, apply_plan, assess_recovery, card_fingerprint, checklist,
    detect_layout, find_unclosed_journals, inspect_zip, is_listable_adx,
    plan_disable_tracks, plan_graffiti_import,
    plan_install_tracks, undo_last, verify_adx,
)
from encore_studio import transactions as tx
from encore_studio.adx import track_name_problem
from encore_studio.manifest import _path_problem
from encore_studio.mix import parse_mix_manifest  # internal prototype


def adx(samples=3200, channels=2, rate=44100, encoding=3, version=3, fill=1):
    head = bytearray(36)
    head[:2] = b"\x80\x00"
    struct.pack_into(">H", head, 2, 32)
    head[4], head[5], head[6], head[7] = encoding, 18, 4, channels
    struct.pack_into(">II", head, 8, rate, samples)
    head[18] = version
    audio = bytes([fill]) * (100 * 18 * 2)
    return bytes(head) + audio


A, B = adx(fill=1), adx(fill=2)


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        base = Path(self.td.name)
        self.root = base / "card"
        self.encore = make_card(self.root)
        self.tracks = self.encore / "custom_tracks"
        self.library = base / "Documents" / "Encore Studio"
        self.layout = detect_layout(self.root, library_base=self.library)
        self.src = base / "in"
        self.src.mkdir()

    def tearDown(self):
        self.td.cleanup()

    def incoming(self, name, data=A):
        p = self.src / name
        p.write_bytes(data)
        return p

    def install(self, name="One.adx", data=A, **kw):
        return apply_plan(self.layout, plan_install_tracks(
            self.layout, [self.incoming(name, data)], **kw))

    def unclose(self, result):
        lines = result.journal.read_text().splitlines()
        result.journal.write_text("\n".join(lines[:-1]) + "\n")


class CountingAndNames(Base):
    def test_listable_game_gates_are_not_studio_strict(self):
        loose = self.incoming("loose.adx", adx(channels=1, rate=48000,
                                               encoding=4, version=4))
        self.assertTrue(is_listable_adx(loose))
        self.assertFalse(verify_adx(loose).ok)
        bad = {
            "sig.adx": b"ID" + A[2:], "enc.adx": adx(encoding=5),
            "ver.adx": adx(version=5), "ch.adx": adx(channels=3),
            "low.adx": adx(rate=7999), "high.adx": adx(rate=96001),
            "zero.adx": adx(samples=0), "tiny.adx": A[:63],
            "note.txt": A, "x" * 92 + ".adx": A,
        }
        for name, data in bad.items():
            self.assertFalse(is_listable_adx(self.incoming(name, data)), name)

    def test_invalid_and_sidecars_take_no_slot(self):
        for i in range(63):
            (self.tracks / f"t{i:02d}.adx").write_bytes(A)
        (self.tracks / "broken.adx").write_bytes(b"nope" * 30)
        (self.tracks / "README.txt").write_text("x")
        (self.tracks / ".encore-studio-x.tmp").write_bytes(A)
        plan = plan_install_tracks(self.layout, [self.incoming("Last.adx", B)])
        self.assertTrue(plan.ok, plan.summary(self.layout))
        (self.tracks / "t63.adx").write_bytes(A)
        plan = plan_install_tracks(self.layout, [self.incoming("Last.adx", B)])
        self.assertFalse(plan.ok)
        self.assertIn("arbitrary FAT directory order", " ".join(plan.refusals))
        line = {l.id: l for l in checklist(self.layout)}["tracks"]
        self.assertEqual((line.data["count"], line.data["invalid"]), (64, 1))

    def test_shared_validator_every_path(self):
        for name in ("a:b.adx", "CON.adx", "COM0.adx", "COM¹.adx", "LPT9.adx",
                     "TRACK~1.ADX", "a\x01b.adx", "a?.adx", "a*.adx"):
            self.assertIsNotNone(track_name_problem(name), name)
        self.assertIsNotNone(_path_problem("switch/jsrf-encore/a:b.txt"))
        art = self.incoming("CON.png", png_bytes())
        self.assertFalse(plan_graffiti_import(self.layout, [art], "s").ok)
        z = self.src / "p.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("Ärger.adx", A)
            zf.writestr("ärger.ADX", A)
            zf.writestr("a:b.adx", A)
        self.assertFalse(inspect_zip(z).ok)
        mix = self.src / "mix.txt"
        mix.write_text("jsrf-mix 1\nname=X\n\n[track]\nfile=Ä.adx\n"
                       "\n[track]\nfile=ä.ADX\n", encoding="utf-8")
        with self.assertRaises(Refusal):
            parse_mix_manifest(mix)
        decomposed = unicodedata.normalize("NFD", "Éclair.adx")
        plan = plan_install_tracks(self.layout, [self.incoming(decomposed)])
        self.assertEqual(plan.operations[0].target.name, "Éclair.adx")


class RacesLockSpaceCard(Base):
    def race(self, intruder_name):
        real = tx._copy_verified
        done = []

        def hooked(source, destination, digest, what):
            real(source, destination, digest, what)
            if destination.parent == self.tracks and not done:
                done.append(1)
                (self.tracks / intruder_name).write_bytes(b"sole copy")
        plan = plan_install_tracks(self.layout, [self.incoming("Ärger.adx")])
        with mock.patch.object(tx, "_copy_verified", hooked):
            with self.assertRaises(Refusal):
                apply_plan(self.layout, plan)
        self.assertEqual((self.tracks / intruder_name).read_bytes(), b"sole copy")

    def test_add_race_exact_and_unicode_folded(self):
        self.race("Ärger.adx")

    def test_add_race_case_unicode_variant(self):
        self.race("ärger.ADX")

    def test_replace_edit_after_backup_is_not_destroyed(self):
        (self.tracks / "One.adx").write_bytes(A)
        real = tx._copy_verified

        def hooked(source, destination, digest, what):
            real(source, destination, digest, what)
            if "backups" in destination.parts:
                (self.tracks / "One.adx").write_bytes(b"hand edit")
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx", B)],
                                   on_conflict="replace")
        with mock.patch.object(tx, "_copy_verified", hooked):
            with self.assertRaises(Refusal):
                apply_plan(self.layout, plan)
        self.assertEqual((self.tracks / "One.adx").read_bytes(), b"hand edit")

    def test_lock_fails_closed_and_stale_is_not_stolen(self):
        self.library.mkdir(parents=True)
        lock = self.library / ".encore-studio.lock"
        lock.write_text("old pid=1\n")
        os.utime(lock, (0, 0))
        with self.assertRaises(Refusal) as cm:
            self.install()
        self.assertEqual(cm.exception.code, "locked")
        self.assertTrue(lock.exists())

    def test_stored_plan_space_rechecked_at_apply(self):
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx")])
        self.assertTrue(plan.ok)
        with self.assertRaises(Refusal) as cm:
            apply_plan(self.layout, plan, card_free_bytes=10)
        self.assertEqual(cm.exception.code, "no_space")
        self.assertFalse((self.tracks / "One.adx").exists())

    def test_fingerprint_ignores_game_and_catches_wrong_card(self):
        before = card_fingerprint(self.layout)
        (self.encore / "game" / "default.xbe").write_bytes(b"changed" * 99)
        self.assertEqual(card_fingerprint(self.layout), before)
        self.install()
        other_root = Path(self.td.name) / "other"
        other = make_card(other_root)
        (other / "custom_tracks" / "One.adx").write_bytes(A)
        other_layout = detect_layout(other_root, library_base=self.library)
        with self.assertRaises(Refusal) as cm:
            undo_last(other_layout)
        self.assertEqual(cm.exception.code, "wrong_card")
        self.assertEqual((other / "custom_tracks" / "One.adx").read_bytes(), A)
        plan = plan_install_tracks(self.layout, [self.incoming("Two.adx", B)])
        plan.card_fingerprint = dict(plan.card_fingerprint, volume_bytes=1)
        with self.assertRaises(Refusal) as cm:
            apply_plan(self.layout, plan)
        self.assertEqual(cm.exception.code, "plan_edited")
        tx._seal_plan(plan)  # past the seal, the fingerprint still holds
        with self.assertRaises(Refusal) as cm:
            apply_plan(self.layout, plan)
        self.assertEqual(cm.exception.code, "wrong_card")


class Journals(Base):
    def test_first_run_clean_then_every_damage_fails_closed(self):
        self.assertEqual(find_unclosed_journals(self.layout), [])
        result = self.install()
        original = result.journal.read_text()
        lines = original.splitlines()
        cases = {
            "empty": "",
            "torn": original[:-10],
            "checksum": original.replace("Install", "Xnstall", 1),
            "reordered": "\n".join([lines[1], lines[0]] + lines[2:]) + "\n",
            "blank": original + "\n",
            "closed_not_last": original + lines[1] + "\n",
            "legacy": json.dumps({"event": "begin", "id": result.id}) + "\n",
        }
        for label, text in cases.items():
            result.journal.write_text(text)
            found = find_unclosed_journals(self.layout)
            self.assertTrue(found and found[0]["code"] == "damaged_journal", label)
            with self.assertRaises(Refusal):
                apply_plan(self.layout, plan_install_tracks(
                    self.layout, [self.incoming("Two.adx", B)]))
        result.journal.write_text(original)
        result.journal.unlink()
        self.assertEqual(find_unclosed_journals(self.layout)[0]["code"],
                         "damaged_journal")

    def test_missing_journal_folder_with_evidence_and_unlisted(self):
        result = self.install()
        (result.journal.parent / "conflict-copy.jsonl").write_text(
            result.journal.read_text())
        self.assertTrue(find_unclosed_journals(self.layout))
        (result.journal.parent / "conflict-copy.jsonl").unlink()
        result.journal.unlink()
        result.journal.parent.rmdir()
        self.assertTrue(find_unclosed_journals(self.layout))

    def test_undo_order_is_index_not_mtime(self):
        first = self.install("One.adx", A)
        second = self.install("Two.adx", B)
        os.utime(first.journal, (2000000000, 2000000000))
        os.utime(second.journal, (1000000000, 1000000000))
        undo_last(self.layout)
        self.assertTrue((self.tracks / "One.adx").exists())
        self.assertFalse((self.tracks / "Two.adx").exists())


class Recovery(Base):
    def test_all_new_part_done_contradictory_and_no_writes(self):
        result = self.install()
        self.unclose(result)
        self.assertEqual(assess_recovery(self.layout)[0]["state"], "all_new")
        (self.tracks / "One.adx").unlink()
        state = assess_recovery(self.layout)[0]
        self.assertEqual(state["state"], "part_done")
        self.assertEqual(state["action"], "none_automatic")
        (self.tracks / "One.adx").write_bytes(b"other")
        self.assertEqual(assess_recovery(self.layout)[0]["state"], "contradictory")
        self.assertEqual((self.tracks / "One.adx").read_bytes(), b"other")

    def test_absent_replace_is_part_done(self):
        (self.tracks / "One.adx").write_bytes(A)
        result = apply_plan(self.layout, plan_install_tracks(
            self.layout, [self.incoming("One.adx", B)], on_conflict="replace"))
        self.unclose(result)
        (self.tracks / "One.adx").unlink()
        state = assess_recovery(self.layout)[0]
        self.assertEqual(state["state"], "part_done")
        self.assertIn("absent_replace", [r["state"] for r in state["operations"]])

    def test_remove_has_no_temp_and_pc_only_and_read_error(self):
        self.install()
        result = apply_plan(self.layout, plan_disable_tracks(self.layout, ["One.adx"]))
        self.unclose(result)
        (self.tracks / "One.adx").write_bytes(A)  # not done
        state = assess_recovery(self.layout)[0]
        self.assertEqual(state["state"], "all_old")
        self.assertTrue(state["finishable_in_principle"])
        self.assertEqual(state["operations"][0]["staged"], "not_applicable")
        with mock.patch.object(tx, "sha256_file", side_effect=OSError("io")):
            self.assertEqual(assess_recovery(self.layout)[0]["state"], "read_error")

    def test_pc_only_and_partial_undo_fail_closed(self):
        result = self.install(destination="library")
        self.unclose(result)
        state = assess_recovery(self.layout)[0]
        self.assertTrue(state["pc_only"])
        self.assertEqual(state["state"], "all_new")

    def test_partial_undo_blocks(self):
        self.install()
        undone = undo_last(self.layout)
        self.unclose(undone)
        (self.tracks / "One.adx").write_bytes(A)
        state = assess_recovery(self.layout)[0]
        self.assertEqual(state["kind"], "undo")
        self.assertEqual(state["state"], "part_done")
        with self.assertRaises(Refusal):
            undo_last(self.layout)


if __name__ == "__main__":
    unittest.main()
