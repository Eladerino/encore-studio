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
    Refusal, apply_plan, apply_recovery, detect_layout,
    find_unclosed_journals, plan_install_tracks, recovery_options,
    transaction_history, undo_last,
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


A, B = adx(1), adx(2)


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


if __name__ == "__main__":
    unittest.main()
