"""The journal-creation wedge has an in-app remedy (Dec 28, 2026
full review, S3).

_apply_plan_locked used to register the txid in journal-index.json
before creating the journal. A crash in that window left an index
entry with no journal: every later apply or undo refused
damaged_journal, recovery offered nothing (no journal to finish,
roll back or copy), and the only exit was hand-editing the index.
Adapted from the review's executed proof
(work/review-proofs-A/p5_journal_index_wedge.py), which reproduced
the wedge against the pre-fix tree.

Now the journal is created before it is registered, and both
orphan shapes a crash at creation can leave — an index entry whose
journal was never created, or a begin-only journal the index
never learned — have a user-chosen set-aside
(set_aside_orphaned_journal), offered through recovery_options
only when the change provably never started. These tests pin:
both shapes wedge writes, both are offered the set-aside, both
clear it and let a real change apply afterwards, and a change
that actually started (records beyond begin, or backup copies on
disk) is never set-aside-able.
"""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import has_ffmpeg, make_card, tone_adx_bytes

from encore_studio import (Refusal, apply_plan, detect_layout,
                           find_unclosed_journals, plan_install_tracks,
                           recovery_options, set_aside_orphaned_journal)
import encore_studio.transactions as tx


@unittest.skipUnless(has_ffmpeg(), "ffmpeg needed for synthetic ADX")
class JournalSetAsideTests(unittest.TestCase):
    def _card(self):
        base = Path(tempfile.mkdtemp())
        encore = make_card(base / "card")
        layout = detect_layout(base / "card", library_base=base / "lib")
        src = base / "in"
        src.mkdir()
        (src / "One.adx").write_bytes(tone_adx_bytes(440, 1.0))
        return base, encore, layout, src

    def _plan(self, layout, src):
        plan = plan_install_tracks(layout, [src / "One.adx"])
        self.assertTrue(plan.ok, plan.summary(layout))
        return plan

    def test_index_without_journal_wedge_and_remedy(self):
        base, encore, layout, src = self._card()
        lib = layout.library_dir
        lib.mkdir(parents=True, exist_ok=True)
        tx._journal_dir(layout).mkdir(parents=True, exist_ok=True)
        # The pre-fix crash window, in its real order: the id was
        # registered, the journal never created.
        tx._register_journal(layout, "20990101T000000-deadbeef")
        # Writes are wedged...
        with self.assertRaises(Refusal) as caught:
            apply_plan(layout, self._plan(layout, src))
        self.assertEqual(caught.exception.code, "damaged_journal")
        # ...recovery offers no finish, rollback or evidence copy...
        opts = recovery_options(layout, "20990101T000000-deadbeef")
        self.assertFalse(opts["finish"]["available"])
        self.assertFalse(opts["rollback"]["available"])
        self.assertFalse(opts["evidence_copy"]["available"])
        # ...but the set-aside is offered, and it clears the wedge.
        self.assertTrue(opts["set_aside"]["available"], opts)
        dest = set_aside_orphaned_journal(layout, "20990101T000000-deadbeef")
        self.assertTrue((dest / "note.json").is_file())
        self.assertEqual(find_unclosed_journals(layout), [])
        result = apply_plan(layout, self._plan(layout, src))
        self.assertTrue((encore / "custom_tracks" / "One.adx").is_file(),
                        result)

    def test_journal_without_index_wedge_and_remedy(self):
        base, encore, layout, src = self._card()
        lib = layout.library_dir
        lib.mkdir(parents=True, exist_ok=True)
        tx._journal_dir(layout).mkdir(parents=True, exist_ok=True)
        # The create-before-register window: a journal holding only
        # its begin record, its id never registered. The begin
        # record is a real plan's, serialized the way apply does it.
        plan = self._plan(layout, src)
        txid = "20990101T000000-beefdead"
        ops = [tx._serialize_op(layout, op, i, txid)
               for i, op in enumerate(plan.operations)]
        journal = tx._journal_dir(layout) / f"{txid}.jsonl"
        tx._create_journal(journal, {
            "event": "begin", "id": txid, "kind": "change",
            "card_fingerprint": plan.card_fingerprint,
            "description": plan.description,
            "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                         time.gmtime()),
            "operations": ops})
        unclosed = find_unclosed_journals(layout)
        self.assertIn(txid, [u["id"] for u in unclosed])
        self.assertTrue(any(u["code"] == "damaged_journal"
                            for u in unclosed), unclosed)
        with self.assertRaises(Refusal):
            apply_plan(layout, self._plan(layout, src))
        opts = recovery_options(layout, txid)
        self.assertTrue(opts["set_aside"]["available"], opts)
        dest = set_aside_orphaned_journal(layout, txid)
        # The journal itself moved into the set-aside folder.
        self.assertTrue((dest / f"{txid}.jsonl").is_file())
        self.assertFalse(journal.exists())
        self.assertEqual(find_unclosed_journals(layout), [])
        apply_plan(layout, self._plan(layout, src))
        self.assertTrue((encore / "custom_tracks" / "One.adx").is_file())

    def test_a_started_change_is_never_set_aside(self):
        base, encore, layout, src = self._card()
        # A real change, applied and closed: not an orphan.
        result = apply_plan(layout, self._plan(layout, src))
        opts = recovery_options(layout, result.id)
        self.assertFalse(opts["set_aside"]["available"])
        with self.assertRaises(Refusal):
            set_aside_orphaned_journal(layout, result.id)
        # An index orphan whose backups hold a file may have
        # started: refused even though its journal is missing.
        txid = "20990101T000000-cafef00d"
        tx._register_journal(layout, txid)
        kept = layout.library_dir / "backups" / txid
        kept.mkdir(parents=True)
        (kept / "000-One.adx").write_bytes(b"a staged copy")
        opts = recovery_options(layout, txid)
        self.assertFalse(opts["set_aside"]["available"])
        with self.assertRaises(Refusal):
            set_aside_orphaned_journal(layout, txid)

    def test_set_aside_is_never_silent(self):
        base, encore, layout, src = self._card()
        lib = layout.library_dir
        lib.mkdir(parents=True, exist_ok=True)
        tx._journal_dir(layout).mkdir(parents=True, exist_ok=True)
        tx._register_journal(layout, "20990101T000000-deadbeef")
        dest = set_aside_orphaned_journal(layout, "20990101T000000-deadbeef")
        # The quarantine stays on disk, with its note, and a second
        # set-aside of the same id has nothing left to do.
        self.assertEqual(dest.parent.name, "journal-set-asides")
        note = (dest / "note.json").read_text(encoding="utf-8")
        self.assertIn("20990101T000000-deadbeef", note)
        with self.assertRaises(Refusal):
            set_aside_orphaned_journal(layout, "20990101T000000-deadbeef")


if __name__ == "__main__":
    unittest.main()
