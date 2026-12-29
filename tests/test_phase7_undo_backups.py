"""Phase 7 (undo-and-backups), Dec 21, 2026 design, sheet row 578.

A: undo is two-phase. A failure while staging and backing up changes
nothing, closes the undo journal aborted_clean, and leaves the
original change undoable. A failure during the mutation pass leaves
an unclosed undo journal.

B: that unclosed undo journal is recoverable: rollback returns every
target to the state before the undo started, finish completes the
undo from its staged copies, and a forged undo journal pointing
outside custom_tracks and the PC library refuses.

D: the space check counts the save copy Studio writes to the PC
library before a card change, an undo or a recovery.

Synthetic folders only, like the rest of the suite.
"""
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import make_card
from encore_studio import (
    DriftRefusal, Refusal, apply_plan, apply_recovery, detect_layout,
    find_unclosed_journals, plan_disable_tracks, plan_install_tracks,
    plan_undo_last, recovery_options, transaction_history, undo_last,
)
from encore_studio import transactions as tx


def adx(fill=1):
    head = bytearray(36)
    head[:2] = b"\x80\x00"
    struct.pack_into(">H", head, 2, 32)
    head[4], head[5], head[6], head[7] = 3, 18, 4, 2
    struct.pack_into(">II", head, 8, 44100, 3200)
    head[18] = 3
    return bytes(head) + bytes([fill]) * (100 * 18 * 2)


A, B, C = adx(1), adx(2), adx(3)


def reseal(journal, mutate):
    lines = [json.loads(x) for x in journal.read_text().splitlines()]
    mutate(lines[0])
    lines[0] = tx._sealed({k: v for k, v in lines[0].items()
                           if k not in ("seq", "checksum")}, 0)
    journal.write_text("\n".join(json.dumps(x, sort_keys=True)
                                 for x in lines) + "\n")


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

    def replace_one(self):
        """One track on card and library, then replaced by B on both:
        a two-operation change whose undo stages two restores."""
        self.install()
        return self.install("One.adx", B, on_conflict="replace")

    def fail_copy_verified(self, fail_on):
        real = tx._copy_verified
        calls = {"n": 0}

        def flaky(source, destination, digest, what):
            calls["n"] += 1
            if calls["n"] == fail_on:
                raise OSError("synthetic staging failure")
            return real(source, destination, digest, what)

        return mock.patch.object(tx, "_copy_verified", side_effect=flaky)

    def staged_leftovers(self):
        return [p for p in list(self.tracks.iterdir())
                + list((self.library / "tracks").iterdir())
                if p.name.startswith(".encore-studio-")]


class UndoTwoPhase(Base):
    def test_pass1_failure_aborts_clean_and_change_stays_undoable(self):
        self.replace_one()
        # Undo pass 1, reversed order: card safety copy (1), card
        # staged restore (2), library safety copy (3, fails).
        with self.fail_copy_verified(3):
            with self.assertRaises(OSError):
                undo_last(self.layout)
        # Nothing changed on either volume, and no staged copy the
        # aborted undo wrote is left beside a target.
        self.assertEqual((self.tracks / "One.adx").read_bytes(), B)
        self.assertEqual((self.library / "tracks" / "One.adx").read_bytes(), B)
        self.assertEqual(self.staged_leftovers(), [])
        # The undo journal closed itself aborted_clean: not unclosed,
        # and the original change is still the undoable one.
        self.assertEqual(find_unclosed_journals(self.layout), [])
        history = transaction_history(self.layout)
        self.assertTrue(history.ok)
        top = history.entries[0]
        self.assertEqual((top.kind, top.outcome), ("undo", "aborted_clean"))
        original = history.entries[1]
        self.assertTrue(original.undoable, original.not_undoable_reason)
        # And the undo really does still run, byte for byte.
        undo_last(self.layout)
        self.assertEqual((self.tracks / "One.adx").read_bytes(), A)
        self.assertEqual((self.library / "tracks" / "One.adx").read_bytes(), A)

    def test_clean_undo_still_commits_and_names_staged_event(self):
        self.replace_one()
        result = undo_last(self.layout)
        events = [json.loads(x)["event"]
                  for x in result.journal.read_text().splitlines()]
        self.assertEqual(events[1], "staged_and_backed_up")
        self.assertEqual(events[-1], "closed")
        self.assertEqual((self.tracks / "One.adx").read_bytes(), A)


def strip_event(journal, event):
    lines = [json.loads(x) for x in journal.read_text().splitlines()]
    kept = [r for r in lines if r["event"] != event]
    out = [tx._sealed({k: v for k, v in r.items()
                       if k not in ("seq", "checksum")}, i)
           for i, r in enumerate(kept)]
    journal.write_text("\n".join(json.dumps(x, sort_keys=True)
                                 for x in out) + "\n")


class UndoRecovery(Base):
    def stopped_undo_of_three_adds(self):
        """Install three library tracks in one change, then stop its
        undo at the second mutation of pass 2: the first reversed
        operation (Three) is undone, the other two are not."""
        apply_plan(self.layout, plan_install_tracks(
            self.layout, [self.incoming("One.adx", A),
                          self.incoming("Two.adx", B),
                          self.incoming("Three.adx", C)],
            destination="library"))
        real = tx._just_before_mutation
        calls = {"n": 0}

        def flaky(layout, target, expected):
            calls["n"] += 1
            if calls["n"] == 2:
                raise DriftRefusal("synthetic pass-2 stop")
            return real(layout, target, expected)

        with mock.patch.object(tx, "_just_before_mutation",
                               side_effect=flaky):
            with self.assertRaises(Refusal):
                undo_last(self.layout)
        unclosed = find_unclosed_journals(self.layout)
        self.assertEqual(len(unclosed), 1)
        self.assertFalse((self.library / "tracks" / "Three.adx").exists())
        return unclosed[0]["id"]

    def entry(self, txid):
        return next(e for e in transaction_history(self.layout).entries
                    if e.id == txid)

    def test_pass2_stop_rollback_restores_exactly(self):
        txid = self.stopped_undo_of_three_adds()
        options = recovery_options(self.layout, txid)
        self.assertTrue(options["rollback"]["available"], options)
        self.assertTrue(options["finish"]["available"], options)
        apply_recovery(self.layout, txid, "rollback")
        for name, data in (("One.adx", A), ("Two.adx", B), ("Three.adx", C)):
            self.assertEqual((self.library / "tracks" / name).read_bytes(), data)
        self.assertEqual(self.entry(txid).outcome, "rolled_back")
        # The undo was put back, so the original change is undoable
        # again, and a fresh undo removes all three.
        original = next(e for e in transaction_history(self.layout).entries
                        if e.kind == "change")
        self.assertTrue(original.undoable, original.not_undoable_reason)
        undo_last(self.layout)
        self.assertEqual(list((self.library / "tracks").iterdir()), [])

    def test_pass2_stop_finish_completes_exactly(self):
        txid = self.stopped_undo_of_three_adds()
        apply_recovery(self.layout, txid, "finish")
        self.assertEqual(list((self.library / "tracks").iterdir()), [])
        self.assertEqual(self.entry(txid).outcome, "committed")
        original = next(e for e in transaction_history(self.layout).entries
                        if e.kind == "change")
        self.assertFalse(original.undoable)
        self.assertEqual(original.undone_by, txid)
        self.assertFalse(plan_undo_last(self.layout).ok)

    def stopped_undo_of_replace(self):
        """Replace One on both volumes, then stop the undo at the
        second mutation: the card copy is restored, the library
        master is not yet."""
        self.replace_one()
        real = tx._just_before_mutation
        calls = {"n": 0}

        def flaky(layout, target, expected):
            calls["n"] += 1
            if calls["n"] == 2:
                raise DriftRefusal("synthetic pass-2 stop")
            return real(layout, target, expected)

        with mock.patch.object(tx, "_just_before_mutation",
                               side_effect=flaky):
            with self.assertRaises(Refusal):
                undo_last(self.layout)
        self.assertEqual((self.tracks / "One.adx").read_bytes(), A)
        self.assertEqual((self.library / "tracks" / "One.adx").read_bytes(), B)
        return find_unclosed_journals(self.layout)[0]["id"]

    def test_replace_stop_rollback_puts_back_the_before_state(self):
        txid = self.stopped_undo_of_replace()
        self.assertTrue(recovery_options(self.layout, txid)
                        ["rollback"]["available"])
        apply_recovery(self.layout, txid, "rollback")
        self.assertEqual((self.tracks / "One.adx").read_bytes(), B)
        self.assertEqual((self.library / "tracks" / "One.adx").read_bytes(), B)

    def test_replace_stop_finish_restores_both(self):
        txid = self.stopped_undo_of_replace()
        self.assertTrue(recovery_options(self.layout, txid)
                        ["finish"]["available"])
        apply_recovery(self.layout, txid, "finish")
        self.assertEqual((self.tracks / "One.adx").read_bytes(), A)
        self.assertEqual((self.library / "tracks" / "One.adx").read_bytes(), A)

    def test_restored_remove_rolls_back_with_a_safety_copy(self):
        # Undo a disable, but stop the undo journal's own close: the
        # card file is back (the undo's after state) with the journal
        # still unclosed.
        self.install()
        apply_plan(self.layout, plan_disable_tracks(self.layout, ["One.adx"]))
        real_append = tx._append_journal

        def flaky(path, record):
            if record.get("event") == "closed":
                raise OSError("synthetic stop at close")
            return real_append(path, record)

        with mock.patch.object(tx, "_append_journal", side_effect=flaky):
            with self.assertRaises(OSError):
                undo_last(self.layout)
        self.assertEqual((self.tracks / "One.adx").read_bytes(), A)
        txid = find_unclosed_journals(self.layout)[0]["id"]
        self.assertTrue(recovery_options(self.layout, txid)
                        ["rollback"]["available"])
        apply_recovery(self.layout, txid, "rollback")
        self.assertFalse((self.tracks / "One.adx").exists())
        safety = (self.library / "backups" / txid / "rollback-000-One.adx")
        self.assertEqual(safety.read_bytes(), A)
        self.assertEqual(self.entry(txid).outcome, "rolled_back")

    def test_finish_not_offered_before_the_staged_event(self):
        txid = self.stopped_undo_of_three_adds()
        journal = self.library / "journal" / f"{txid}.jsonl"
        strip_event(journal, "staged_and_backed_up")
        options = recovery_options(self.layout, txid)
        self.assertFalse(options["finish"]["available"], options)
        self.assertTrue(options["rollback"]["available"], options)
        with self.assertRaises(Refusal):
            apply_recovery(self.layout, txid, "finish")

    def test_forged_undo_journal_pointing_outside_refuses(self):
        self.replace_one()
        undone = undo_last(self.layout)
        lines = undone.journal.read_text().splitlines()
        undone.journal.write_text("\n".join(lines[:-1]) + "\n")
        reseal(undone.journal, lambda b: b["operations"][1].update(
            target={"root": "card",
                    "path": "jsrf-encore/game/default.xbe"}))
        options = recovery_options(self.layout, undone.id)
        self.assertFalse(options["finish"]["available"], options)
        self.assertFalse(options["rollback"]["available"], options)
        with self.assertRaises(Refusal):
            apply_recovery(self.layout, undone.id, "rollback")
        self.assertEqual((self.tracks / "One.adx").read_bytes(), A)


class SaveCopySpace(Base):
    """D: apply, undo and recovery each copy the saves into the PC
    library after their space check, so the check counts a cheap
    size estimate of that copy whenever the change touches the
    card. Each tight case below passes the old arithmetic exactly
    and must refuse with the save copy counted."""

    def setUp(self):
        super().setUp()
        titled = self.encore / "save" / "TitleData"
        titled.mkdir()
        (titled / "save.bin").write_bytes(b"s" * 1000)
        self.save_bytes = tx._save_copy_bytes(self.layout)
        self.assertGreater(self.save_bytes, 1000)

    def test_apply_counts_the_save_copy(self):
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx")])
        self.assertTrue(plan.ok, plan.refusals)
        with self.assertRaises(Refusal) as cm:
            apply_plan(self.layout, plan, card_free_bytes=10**12,
                       library_free_bytes=plan.library_byte_cost)
        self.assertEqual(cm.exception.code, "no_space")
        self.assertFalse((self.tracks / "One.adx").exists())
        self.assertFalse((self.library / "journal").exists())
        room = (plan.library_byte_cost + self.save_bytes
                + plan.card_byte_cost + 1)
        apply_plan(self.layout, plan, card_free_bytes=room,
                   library_free_bytes=room)
        self.assertEqual((self.tracks / "One.adx").read_bytes(), A)

    def test_undo_counts_the_save_copy(self):
        self.install()
        base = tx.JOURNAL_ALLOWANCE + 2 * len(A)
        with self.assertRaises(Refusal) as cm:
            undo_last(self.layout, card_free_bytes=10**12,
                      library_free_bytes=base)
        self.assertEqual(cm.exception.code, "no_space")
        self.assertEqual((self.tracks / "One.adx").read_bytes(), A)
        undo_last(self.layout, card_free_bytes=10**12,
                  library_free_bytes=base + self.save_bytes)
        self.assertFalse((self.tracks / "One.adx").exists())

    def test_recovery_counts_the_save_copy(self):
        result = self.install()
        (self.tracks / "One.adx").unlink()
        staged = self.tracks / f".encore-studio-{result.id}-001.tmp"
        staged.write_bytes(A)
        lines = result.journal.read_text().splitlines()
        result.journal.write_text("\n".join(lines[:2]) + "\n")
        # The old finish arithmetic for this stop: the journal
        # allowance alone (the library master is already after; only
        # the card copy is unfinished, and its staged size counts on
        # the card, not here).
        base = tx.JOURNAL_ALLOWANCE
        with self.assertRaises(Refusal) as cm:
            apply_recovery(self.layout, result.id, "finish",
                           card_free_bytes=10**12, library_free_bytes=base)
        self.assertEqual(cm.exception.code, "no_space")
        self.assertFalse((self.tracks / "One.adx").exists())
        apply_recovery(self.layout, result.id, "finish",
                       card_free_bytes=10**12,
                       library_free_bytes=base + self.save_bytes + len(A))
        self.assertEqual((self.tracks / "One.adx").read_bytes(), A)


if __name__ == "__main__":
    unittest.main()
