"""Pack-it-in core pass, Dec 17, 2026. Synthetic Linux folders only.

History, exact undo Review, user-chosen recovery where observed
hashes prove the state, rename, zip import, graffiti shelves, manifest
summary, FFmpeg progress and cancel, and ugly cards. Nothing here is
Windows, FAT32/exFAT, a real card or hardware proof.
"""
import hashlib
import json
import struct
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from helpers import has_ffmpeg, make_card, png_bytes, tone_wav, tree_snapshot
from encore_studio import (
    Refusal, apply_plan, apply_recovery, apply_undo_plan, backups_inventory,
    checklist, convert_track_no_loop, copy_recovery_evidence, detect_layout,
    ffmpeg_status, list_graffiti_shelves, list_tracks, manifest_summary,
    plan_adopt_unmanaged, plan_disable_tracks, plan_graffiti_import,
    plan_install_tracks, plan_remove_library_tracks, plan_rename_track, plan_track_changes,
    plan_undo_last, prepare_zip_track_import, probe_audio, recovery_options,
    save_backup_status, transaction_history, undo_last, unpack_note,
)
from encore_studio import converter, transactions as tx


def adx(fill=1):
    head = bytearray(36)
    head[:2] = b"\x80\x00"
    struct.pack_into(">H", head, 2, 32)
    head[4], head[5], head[6], head[7] = 3, 18, 4, 2
    struct.pack_into(">II", head, 8, 44100, 3200)
    head[18] = 3
    return bytes(head) + bytes([fill]) * (100 * 18 * 2)


A, B = adx(1), adx(2)


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.base = Path(self.td.name)
        self.root = self.base / "card"
        self.encore = make_card(self.root)
        self.tracks = self.encore / "custom_tracks"
        self.library = self.base / "Documents" / "Encore Studio"
        self.layout = detect_layout(self.root, library_base=self.library)
        self.src = self.base / "in"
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

    def unclose(self, result, keep=2):
        lines = result.journal.read_text(encoding="utf-8").splitlines()
        result.journal.write_text("\n".join(lines[:keep]) + "\n", encoding="utf-8")

    def staged(self, txid, index, directory):
        return directory / f".encore-studio-{txid}-{index:03d}.tmp"


class HistoryUndo(Base):
    def test_empty_then_history_newest_first_exact_and_undoable(self):
        self.assertEqual(transaction_history(self.layout).entries, ())
        first = self.install()
        second = self.install("Two.adx", B)
        history = transaction_history(self.layout)
        self.assertTrue(history.ok)
        self.assertEqual([e.id for e in history.entries], [second.id, first.id])
        top = history.entries[0]
        self.assertTrue(top.closed and top.undoable and top.touches_card)
        self.assertEqual(top.outcome, "committed")
        self.assertRegex(top.created_utc, r"^\d{4}-\d{2}-\d{2}T")
        self.assertTrue(any("Two.adx" in f for f in top.files))
        self.assertEqual(top.summary, top.description)
        self.assertFalse(history.entries[1].undoable)
        self.assertIn("newer", history.entries[1].not_undoable_reason)
        undo_last(self.layout)
        history = transaction_history(self.layout)
        self.assertEqual(history.entries[0].kind, "undo")
        self.assertEqual(history.entries[0].undoes, second.id)
        self.assertTrue(history.entries[2].undoable)  # first, now latest

    def test_backups_inventory_sizes_orphan_missing_changed(self):
        self.install()
        self.install("One.adx", B, on_conflict="replace")
        inventory = backups_inventory(self.layout)
        present = [b for b in inventory if b.state == "present"]
        self.assertEqual(len(present), 2)
        self.assertTrue(all(b.size == len(A) and b.hash_ok for b in present))
        self.assertEqual(transaction_history(self.layout).backups_total_bytes,
                         2 * len(A))
        orphan = self.library / "backups" / "stray" / "x.bin"
        orphan.parent.mkdir(parents=True)
        orphan.write_bytes(b"stray")
        present[0].path.write_bytes(b"changed")
        present[1].path.unlink()
        states = {b.state for b in backups_inventory(self.layout)}
        self.assertTrue({"orphan", "changed", "missing"} <= states)
        self.assertFalse(plan_undo_last(self.layout).ok)
        self.assertFalse(transaction_history(self.layout).entries[0].undoable)

    def test_undo_preview_exact_writes_nothing_then_applies(self):
        self.install()
        self.install("One.adx", B, on_conflict="replace")
        before = (tree_snapshot(self.root), tree_snapshot(self.library))
        plan = plan_undo_last(self.layout)
        self.assertTrue(plan.ok, plan.refusals)
        self.assertIsNotNone(plan.undoes)
        self.assertEqual((tree_snapshot(self.root), tree_snapshot(self.library)), before)
        self.assertTrue(all("One.adx" in f for f in plan.exact_files(self.layout)))
        self.assertGreater(plan.card_byte_cost, 0)
        self.assertGreater(plan.library_byte_cost, plan.backup_bytes)
        self.assertIn("never touches your saves", " ".join(plan.warnings))
        with self.assertRaises(Refusal) as cm:
            apply_plan(self.layout, plan)
        self.assertEqual(cm.exception.code, "undo_plan")
        apply_undo_plan(self.layout, plan)
        self.assertEqual((self.tracks / "One.adx").read_bytes(), A)
        self.assertEqual((self.library / "tracks" / "One.adx").read_bytes(), A)
        self.assertEqual((self.encore / "save" / "save.bin").read_bytes(),
                         b"synthetic save bytes" * 10)

    def test_undo_preview_refusals_and_stale_or_drifted_apply(self):
        self.assertFalse(plan_undo_last(self.layout).ok)
        self.install()
        self.assertFalse(plan_undo_last(self.layout, library_free_bytes=1).ok)
        plan = plan_undo_last(self.layout)
        (self.tracks / "One.adx").write_bytes(B)
        with self.assertRaises(Refusal):
            apply_undo_plan(self.layout, plan)
        self.assertEqual((self.tracks / "One.adx").read_bytes(), B)
        (self.tracks / "One.adx").write_bytes(A)
        plan = plan_undo_last(self.layout)
        self.install("Two.adx", B)  # preview is no longer the latest
        with self.assertRaises(Refusal) as cm:
            apply_undo_plan(self.layout, plan)
        self.assertEqual(cm.exception.code, "drift")
        self.assertTrue((self.tracks / "One.adx").exists())

    def test_damaged_journal_history_fails_closed(self):
        result = self.install()
        result.journal.write_bytes(b"torn")
        history = transaction_history(self.layout)
        self.assertFalse(history.ok)
        self.assertTrue(history.problems)
        self.assertFalse(any(e.undoable for e in history.entries))
        self.assertFalse(plan_undo_last(self.layout).ok)


class Rename(Base):
    def test_active_library_and_unmanaged_rename_and_undo(self):
        self.install()
        plan = plan_rename_track(self.layout, "One.adx", "Night Loop.adx")
        self.assertTrue(plan.ok, plan.refusals + plan.conflicts)
        apply_plan(self.layout, plan)
        self.assertEqual((self.tracks / "Night Loop.adx").read_bytes(), A)
        self.assertEqual((self.library / "tracks" / "Night Loop.adx").read_bytes(), A)
        self.assertFalse((self.tracks / "One.adx").exists())
        undo_last(self.layout)
        self.assertEqual((self.tracks / "One.adx").read_bytes(), A)
        (self.tracks / "Hand.adx").write_bytes(B)
        apply_plan(self.layout, plan_rename_track(self.layout, "Hand.adx", "Kept.adx"))
        self.assertEqual({e.name: e.state for e in list_tracks(self.layout)}["Kept.adx"],
                         "unmanaged")
        self.install("Pc.adx", B, destination="library")
        before = tree_snapshot(self.root)
        plan = plan_rename_track(self.layout, "Pc.adx", "Pc Two.adx")
        self.assertFalse(plan.touches_card)
        apply_plan(self.layout, plan)
        self.assertEqual(tree_snapshot(self.root), before)

    def test_rename_refusals(self):
        self.install()
        self.install("Two.adx", B)
        for new in ("two.ADX", "ONE.adx", "CON.adx", "bad?.adx",
                    "x" * 92 + ".adx", "sub/Name.adx", "Name.wav"):
            self.assertFalse(plan_rename_track(self.layout, "One.adx", new).ok, new)
        self.assertFalse(plan_rename_track(self.layout, "Nope.adx", "New.adx").ok)
        (self.tracks / "One.adx").write_bytes(B)  # drift
        self.assertFalse(plan_rename_track(self.layout, "One.adx", "New.adx").ok)

    def test_overlong_hand_placed_rename_and_cap(self):
        long = "x" * 92 + ".adx"
        (self.tracks / long).write_bytes(A)
        self.assertTrue(plan_rename_track(self.layout, long, "Short.adx").ok)
        for i in range(64):
            (self.tracks / f"T{i:02d}.adx").write_bytes(A)
        plan = plan_rename_track(self.layout, long, "Short.adx")
        self.assertFalse(plan.ok)
        self.assertIn("65 valid tracks", " ".join(plan.refusals))

    def test_adopt_and_remove_still_complete(self):
        (self.tracks / "Hand.adx").write_bytes(A)
        (self.tracks / "Broken.adx").write_bytes(b"not adx")
        apply_plan(self.layout, plan_adopt_unmanaged(self.layout))
        self.assertTrue((self.library / "tracks" / "Hand.adx").exists())
        self.assertFalse(plan_remove_library_tracks(self.layout, ["Hand.adx"]).ok)
        apply_plan(self.layout, plan_disable_tracks(self.layout, ["Hand.adx"]))
        apply_plan(self.layout, plan_remove_library_tracks(self.layout, ["Hand.adx"]))
        self.assertFalse((self.library / "tracks" / "Hand.adx").exists())
        undo_last(self.layout)
        self.assertTrue((self.library / "tracks" / "Hand.adx").exists())


class Recovery(Base):
    def part_done_install(self):
        result = self.install()
        (self.tracks / "One.adx").unlink()
        self.staged(result.id, 1, self.tracks).write_bytes(A)
        self.unclose(result)
        return result

    def test_finish_part_done_and_after_error_record(self):
        result = self.part_done_install()
        tx._append_journal(result.journal, {"event": "error", "id": result.id,
                                            "error": "synthetic stop"})
        options = recovery_options(self.layout, result.id)
        self.assertFalse(options["automatic"])
        self.assertTrue(options["finish"]["available"], options)
        apply_recovery(self.layout, result.id, "finish")
        self.assertEqual((self.tracks / "One.adx").read_bytes(), A)
        self.assertTrue(transaction_history(self.layout).entries[0].undoable)

    def test_recovery_copies_saves_first(self):
        from encore_studio.saves import list_save_copies
        result = self.part_done_install()
        before = len(list_save_copies(self.layout))
        apply_recovery(self.layout, result.id, "finish")
        copies = list_save_copies(self.layout)
        self.assertEqual(len(copies), before + 1)
        self.assertTrue(any(c.reason.startswith("Before recovery (finish)")
                            for c in copies))

    def test_rollback_part_done_keeps_safety_copy(self):
        result = self.part_done_install()
        self.assertTrue(recovery_options(self.layout, result.id)["rollback"]["available"])
        apply_recovery(self.layout, result.id, "rollback")
        self.assertFalse((self.library / "tracks" / "One.adx").exists())
        entry = transaction_history(self.layout).entries[0]
        self.assertEqual(entry.outcome, "rolled_back")
        self.assertFalse(entry.undoable)
        self.assertTrue(any(b.state == "present" for b in entry.backups))

    def test_absent_replace_and_remove_finish(self):
        self.install()
        result = self.install("One.adx", B, on_conflict="replace")
        (self.tracks / "One.adx").unlink()
        self.staged(result.id, 1, self.tracks).write_bytes(B)
        self.unclose(result)
        apply_recovery(self.layout, result.id, "finish")
        self.assertEqual((self.tracks / "One.adx").read_bytes(), B)
        result = apply_plan(self.layout, plan_disable_tracks(self.layout, ["One.adx"]))
        (self.tracks / "One.adx").write_bytes(B)
        self.unclose(result)
        apply_recovery(self.layout, result.id, "finish")
        self.assertFalse((self.tracks / "One.adx").exists())

    def test_contradictory_missing_copies_and_wrong_card_refuse(self):
        result = self.part_done_install()
        self.staged(result.id, 1, self.tracks).unlink()
        self.assertFalse(recovery_options(self.layout, result.id)["finish"]["available"])
        self.assertTrue(recovery_options(self.layout, result.id)["rollback"]["available"])
        (self.tracks / "One.adx").write_bytes(b"other")
        options = recovery_options(self.layout, result.id)
        self.assertFalse(options["finish"]["available"] or options["rollback"]["available"])
        with self.assertRaises(Refusal):
            apply_recovery(self.layout, result.id, "finish")
        self.assertEqual((self.tracks / "One.adx").read_bytes(), b"other")
        other = self.base / "other"
        make_card(other)
        wrong = detect_layout(other, library_base=self.library)
        self.assertFalse(recovery_options(wrong, result.id)["rollback"]["available"])

    def test_undo_and_damaged_journals_evidence_only(self):
        self.install()
        undone = undo_last(self.layout)
        self.unclose(undone, keep=1)
        options = recovery_options(self.layout, undone.id)
        self.assertFalse(options["finish"]["available"])
        self.assertIn("undo", " ".join(options["finish"]["refusals"]))
        before = undone.journal.read_bytes()
        dest = copy_recovery_evidence(self.layout, undone.id)
        self.assertEqual((dest / undone.journal.name).read_bytes(), before)
        self.assertEqual(undone.journal.read_bytes(), before)
        self.assertTrue((dest / "assessment.json").is_file())
        undone.journal.write_bytes(b"torn")
        dest2 = copy_recovery_evidence(self.layout, undone.id)
        self.assertNotEqual(dest, dest2)
        self.assertEqual(undone.journal.read_bytes(), b"torn")


class ZipGraffitiManifest(Base):
    def make_zip(self, entries, name="tracks.zip"):
        p = self.base / name
        with zipfile.ZipFile(p, "w") as zf:
            for entry, data in entries:
                zf.writestr(entry, data)
        return p

    def test_zip_whole_or_nothing(self):
        clean = self.make_zip([("a/One.adx", A), ("b/Two.adx", B)])
        with prepare_zip_track_import(self.layout, clean) as prepared:
            self.assertTrue(prepared.ok, prepared.plan.refusals)
            apply_plan(self.layout, prepared.plan)
        self.assertTrue((self.tracks / "Two.adx").exists())
        bad = self.make_zip([("Three.adx", A), ("art.png", png_bytes())], "bad.zip")
        prepared = prepare_zip_track_import(self.layout, bad)
        self.assertFalse(prepared.ok)
        self.assertIsNone(prepared.staging_dir)
        self.assertIn("art.png", " ".join(prepared.plan.refusals))
        self.assertFalse((self.tracks / "Three.adx").exists())
        invalid = self.make_zip([("Four.adx", A), ("Five.adx", b"junk" * 30)], "i.zip")
        with prepare_zip_track_import(self.layout, invalid) as prepared:
            self.assertFalse(prepared.plan.ok)
            with self.assertRaises(Refusal):
                apply_plan(self.layout, prepared.plan)
        self.assertFalse((self.tracks / "Four.adx").exists())
        dup = self.make_zip([("a/Same.adx", A), ("b/same.adx", B)], "d.zip")
        with prepare_zip_track_import(self.layout, dup) as prepared:
            self.assertFalse(prepared.plan.ok)

    def test_graffiti_shelves_pc_only_no_invented_canvas(self):
        art = self.src / "piece.png"
        art.write_bytes(png_bytes(40, 20))
        before = tree_snapshot(self.root)
        apply_plan(self.layout, plan_graffiti_import(self.layout, [art], "xl"))
        shelf = self.library / "graffiti" / "xl"
        (shelf / "broken.png").write_bytes(b"junk")
        (shelf / "notes.txt").write_text("x")
        shelves = list_graffiti_shelves(self.layout)
        self.assertEqual([s.label for s in shelves], ["SS", "S", "M", "L", "XL"])
        entries = {e.name: e for e in shelves[-1].entries}
        self.assertTrue(entries["piece.png"].ok)
        self.assertEqual(entries["piece.png"].info.width, 40)
        self.assertFalse(entries["broken.png"].ok or entries["notes.txt"].ok)
        self.assertIn("has not been checked on a Switch yet", shelves[-1].note)
        self.assertEqual(tree_snapshot(self.root), before)

    def test_manifest_summary_states_and_unpack_note(self):
        self.assertEqual(manifest_summary(self.encore).state, "missing")
        (self.encore / "package-manifest.json").write_text("not json")
        self.assertEqual(manifest_summary(self.encore).state, "invalid")
        data = (self.encore / "jsrf-encore.nro").read_bytes()
        entries = [
            {"path": "switch/jsrf-encore/game/", "role": "game-dir",
             "type": "directory", "size": None, "sha256": None},
            {"path": "switch/jsrf-encore/jsrf-encore.nro", "role": "nro",
             "type": "file", "size": len(data),
             "sha256": hashlib.sha256(b"different").hexdigest()},
            {"path": "switch/jsrf-encore/package-manifest.json", "role": "manifest",
             "type": "file", "size": None, "sha256": None}]
        (self.encore / "package-manifest.json").write_text(json.dumps(
            {"format": "jsrf-encore-package-manifest", "format_version": 1,
             "version": "0.0.0-synthetic", "note": "Integrity only.",
             "entries": entries}))
        summary = manifest_summary(self.encore)
        self.assertEqual(summary.state, "differences")
        self.assertEqual(summary.counts["changed"], 1)
        self.assertGreater(summary.counts["extra"], 0)
        self.assertEqual(summary.rows()[0][0], "changed")
        root = self.base / "image-card"
        make_card(root, game="one_image")
        layout = detect_layout(root, library_base=self.base / "lib2")
        note = unpack_note(layout, free_bytes=100)
        self.assertTrue(note.heuristic and note.may_not_fit)
        self.assertIn("not a requirement", note.detail)
        self.assertFalse(unpack_note(layout, free_bytes=10 ** 9).may_not_fit)


class UglyAndConverter(Base):
    def test_ugly_card(self):
        for i in range(66):
            (self.tracks / f"T{i:02d}.adx").write_bytes(A)
        (self.tracks / "._T00.adx").write_bytes(b"junk")
        (self.tracks / "réverb.adx").write_bytes(b"junk" * 30)
        (self.tracks / "readme.txt").write_text("x")
        line = next(c for c in checklist(self.layout) if c.id == "tracks")
        self.assertEqual((line.status, line.data["count"]), ("fail", 66))
        self.assertIn("not alphabetical", line.detail)
        self.assertEqual(manifest_summary(self.encore).state, "missing")
        old_root = self.base / "old"
        make_card(old_root)
        (old_root / "switch" / "jsrf-unleashed").mkdir()
        old = detect_layout(old_root, library_base=self.base / "lib3")
        self.assertFalse(plan_install_tracks(
            old, [self.incoming("New.adx")]).ok)
        # options.txt is on every card and is part of the save set.
        self.assertEqual(save_backup_status(self.layout)["state"], "ready")
        self.assertEqual(save_backup_status()["state"], "no_card")

    def test_ffmpeg_missing_state(self):
        with mock.patch.object(converter, "find_ffmpeg", return_value=None):
            status = ffmpeg_status()
            self.assertFalse(status.available or status.looping_available)
            self.assertIn("does not bundle", status.detail)

    @unittest.skipUnless(has_ffmpeg(), "ffmpeg not on PATH")
    def test_convert_progress_cancel_and_no_partial(self):
        wav = tone_wav(self.src / "tone.wav", seconds=2.0)
        self.assertGreater(probe_audio(wav).duration_seconds, 1.5)
        seen = []
        dest = self.base / "out" / "Tone.adx"
        result = convert_track_no_loop(wav, dest, acknowledge_no_loop=True,
                                       progress_callback=seen.append)
        self.assertFalse(result.looping)
        self.assertTrue(seen and seen[-1] == 1.0)
        event = threading.Event()
        event.set()
        with self.assertRaises(Refusal) as cm:
            convert_track_no_loop(wav, self.base / "out" / "No.adx",
                                  acknowledge_no_loop=True, cancel_event=event)
        self.assertEqual(cm.exception.code, "cancelled")
        event = threading.Event()
        with self.assertRaises(Refusal) as cm:
            convert_track_no_loop(
                wav, self.base / "out" / "Mid.adx", acknowledge_no_loop=True,
                progress_callback=lambda _f: event.set(), cancel_event=event)
        self.assertEqual(cm.exception.code, "cancelled")
        self.assertEqual([p.name for p in (self.base / "out").iterdir()], ["Tone.adx"])


class Combined(Base):
    def test_mixed_queue_one_review_cap_and_progress(self):
        for i in range(64):
            (self.tracks / f"T{i:02d}.adx").write_bytes(A)
        self.install("New.adx", B, destination="library")
        self.assertFalse(plan_track_changes(self.layout, enable=["New.adx"]).ok)
        plan = plan_track_changes(self.layout, enable=["New.adx"],
                                  disable=["T00.adx"])
        self.assertTrue(plan.ok, plan.refusals + plan.conflicts)
        seen = []
        apply_plan(self.layout, plan, progress_callback=lambda *a: seen.append(a))
        self.assertTrue((self.tracks / "New.adx").exists())
        self.assertFalse((self.tracks / "T00.adx").exists())
        self.assertEqual(seen[0][0], "staged_and_backed_up")
        self.assertEqual(seen[-1][0], "closed")
        self.assertFalse(plan_track_changes(
            self.layout, enable=["New.adx"], disable=["new.ADX"]).ok)
        self.assertFalse(plan_track_changes(self.layout).ok)
        undo_last(self.layout)
        self.assertTrue((self.tracks / "T00.adx").exists())


if __name__ == "__main__":
    unittest.main()
