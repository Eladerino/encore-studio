"""Pack-it-in adversarial review regressions, Dec 17, 2026.

Synthetic Linux folders only. Each test names a bug the review found:
journal ids lost on damage, schema holes that crashed instead of
failing closed, forged journal paths, the 64 cap and fingerprint not
rechecked at apply, remediation trapped by the cap, symlinks read
through, and conversion cancel/destination holes.
"""
import json
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from helpers import has_ffmpeg, make_card, tone_wav
from encore_studio import (
    ConvertOptions, Refusal, apply_plan, apply_recovery, assess_recovery,
    convert_track_no_loop, copy_recovery_evidence, detect_layout,
    display_path, find_unclosed_journals, plan_disable_tracks,
    plan_enable_tracks, plan_install_tracks, plan_track_changes,
    plan_undo_last, recovery_options, transaction_history, undo_last,
)
from encore_studio import converter, transactions as tx
from test_pack_it_in import A, B, Base


def reseal(journal, mutate):
    lines = [json.loads(x) for x in journal.read_text().splitlines()]
    mutate(lines[0])
    lines[0] = tx._sealed({k: v for k, v in lines[0].items()
                           if k not in ("seq", "checksum")}, 0)
    journal.write_text("\n".join(json.dumps(x, sort_keys=True)
                                 for x in lines) + "\n")


class JournalIds(Base):
    def test_damaged_missing_unlisted_carry_their_id(self):
        result = self.install()
        result.journal.write_bytes(b"torn")
        item = assess_recovery(self.layout)[0]
        self.assertEqual((item["id"], item["state"]),
                         (result.id, "damaged_journal"))
        self.assertEqual(find_unclosed_journals(self.layout)[0]["id"], result.id)
        # The evidence copy the UI could not offer before.
        self.assertTrue(recovery_options(self.layout, item["id"])
                        ["evidence_copy"]["available"])
        dest = copy_recovery_evidence(self.layout, item["id"])
        self.assertEqual((dest / result.journal.name).read_bytes(), b"torn")
        result.journal.unlink()  # listed but missing: named, no evidence
        item = assess_recovery(self.layout)[0]
        self.assertEqual(item["id"], result.id)
        self.assertFalse(recovery_options(self.layout, item["id"])
                         ["evidence_copy"]["available"])

    def test_unlisted_and_index_damage(self):
        result = self.install()
        stray = result.journal.parent / "conflict-copy.jsonl"
        stray.write_bytes(b"torn")
        ids = {i["id"] for i in assess_recovery(self.layout)}
        self.assertIn("conflict-copy", ids)
        stray.unlink()
        index = self.library / "journal-index.json"
        data = {"format": 1, "ids": [{"not": "a string"}]}
        data["checksum"] = tx._checksum(data)
        index.write_text(json.dumps(data))
        items = assess_recovery(self.layout)  # damaged, never a TypeError
        self.assertTrue(items and items[0]["id"] == "")

    def test_schema_hole_fails_closed_not_keyerror(self):
        result = self.install()
        reseal(result.journal,
               lambda b: b["operations"][0].pop("source_size"))
        self.assertFalse(transaction_history(self.layout).ok)
        self.assertEqual(assess_recovery(self.layout)[0]["id"], result.id)
        with self.assertRaises(Refusal):
            undo_last(self.layout)

    def test_forged_journal_never_reads_the_game(self):
        result = self.install()
        self.unclose(result, keep=1)
        reseal(result.journal, lambda b: b["operations"][1].update(
            target={"root": "card",
                    "path": "jsrf-encore/game/default.xbe"}))
        with mock.patch.object(tx, "sha256_file",
                               wraps=tx.sha256_file) as hashed:
            item = assess_recovery(self.layout)[0]
        self.assertEqual(item["state"], "contradictory")
        self.assertEqual(item["operations"], [])
        self.assertFalse(any("default.xbe" in str(c) for c in hashed.call_args_list))
        self.assertFalse(recovery_options(self.layout, result.id)
                         ["finish"]["available"])


class ApplyRechecks(Base):
    def hand(self, n, start=0):
        for i in range(start, start + n):
            (self.tracks / f"T{i:02d}.adx").write_bytes(A)

    def test_cap_rechecked_at_apply(self):
        self.hand(63)
        self.install("New.adx", B, destination="library")
        plan = plan_enable_tracks(self.layout, ["New.adx"])
        self.assertTrue(plan.ok, plan.refusals)
        self.hand(1, start=63)  # copied on by hand after Review
        with self.assertRaises(Refusal) as cm:
            apply_plan(self.layout, plan)
        self.assertEqual(cm.exception.code, "cap")
        self.assertFalse((self.tracks / "New.adx").exists())

    def test_volume_and_size_in_plan_are_not_trusted(self):
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx")])
        for op in plan.operations:
            op.volume = "library"  # claim the card target is on the PC
        plan.card_fingerprint = dict(plan.card_fingerprint, volume_bytes=1)
        with self.assertRaises(Refusal) as cm:
            apply_plan(self.layout, plan)
        self.assertEqual(cm.exception.code, "plan_edited")
        tx._seal_plan(plan)  # past the seal, the rechecks still hold
        with self.assertRaises(Refusal) as cm:
            apply_plan(self.layout, plan)
        self.assertEqual(cm.exception.code, "wrong_card")
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx")])
        plan.operations[0].source_size = 0  # space-cost bypass attempt
        with self.assertRaises(Refusal):
            apply_plan(self.layout, plan)
        self.assertFalse((self.tracks / "One.adx").exists())

    def test_disable_only_and_recovery_remediation_not_cap_trapped(self):
        self.hand(66)
        plan = plan_track_changes(self.layout, disable=["T00.adx"])
        self.assertTrue(plan.ok, plan.refusals)  # 66 -> 65 is the fix, allowed
        result = apply_plan(self.layout, plan)
        (self.tracks / "T00.adx").write_bytes(A)  # stopped before the remove
        self.unclose(result, keep=2)
        self.assertTrue(recovery_options(self.layout, result.id)
                        ["finish"]["available"])
        apply_recovery(self.layout, result.id, "finish")
        self.assertFalse((self.tracks / "T00.adx").exists())

    def test_undo_cap(self):
        self.install()
        apply_plan(self.layout, plan_disable_tracks(self.layout, ["One.adx"]))
        self.hand(64)
        self.assertFalse(plan_undo_last(self.layout).ok)
        with self.assertRaises(Refusal) as cm:
            undo_last(self.layout)
        self.assertEqual(cm.exception.code, "cap")
        self.assertFalse((self.tracks / "One.adx").exists())

    def test_symlinked_staged_copy_never_read_through(self):
        result = self.install()
        (self.tracks / "One.adx").unlink()
        self.unclose(result)
        try:
            self.staged(result.id, 1, self.tracks).symlink_to(
                self.library / "tracks" / "One.adx")
        except OSError:
            self.skipTest("no symlinks here")
        self.assertFalse(recovery_options(self.layout, result.id)
                         ["finish"]["available"])

    def test_card_apply_never_creates_custom_tracks_silently(self):
        self.tracks.rmdir()
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx")])
        self.assertFalse(plan.ok)
        with self.assertRaises(Refusal):
            apply_plan(self.layout, plan)
        self.assertFalse(self.tracks.exists())

    def test_display_path_keeps_parenthesised_name_whole(self):
        name = "Song (live).adx"
        self.assertTrue(display_path(self.layout, self.tracks / name)
                        .endswith(name))


class ConverterAndZip(Base):
    def test_folded_destination_and_bad_times_refuse(self):
        src = self.incoming("song.wav", b"not audio")
        out = self.base / "out"; out.mkdir()
        (out / "tone.adx").write_bytes(A)
        with self.assertRaises(Refusal):
            convert_track_no_loop(src, out / "Tone.adx",
                                  acknowledge_no_loop=True)
        for options in (ConvertOptions(trim_start=-1),
                        ConvertOptions(fade_out=float("nan")),
                        ConvertOptions(trim_end=float("inf"))):
            with self.assertRaises(Refusal):
                converter._build_filter(src, options, 10.0)

    def test_zip_close_never_masks_the_outcome(self):
        from encore_studio import ZipTrackImport
        prepared = ZipTrackImport.__new__(ZipTrackImport)
        prepared._temp = mock.Mock()
        prepared._temp.cleanup.side_effect = OSError("locked")
        prepared.close(); prepared.close()  # no raise, idempotent

    @unittest.skipUnless(has_ffmpeg(), "ffmpeg not on PATH")
    def test_cancel_after_last_progress_line_still_counts(self):
        wav = tone_wav(self.src / "tone.wav", seconds=1.0)
        event = threading.Event()
        with self.assertRaises(Refusal) as cm:
            convert_track_no_loop(
                wav, self.base / "out" / "Late.adx",
                acknowledge_no_loop=True, cancel_event=event,
                progress_callback=lambda f: event.set() if f >= 1.0 else None)
        self.assertEqual(cm.exception.code, "cancelled")
        self.assertEqual(list((self.base / "out").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
