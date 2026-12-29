"""Mutation-time containment (Dec 28, 2026 full review, Blocker 1).

Every symlink and allowed-root check used to run in the drift
check, before staging. Staging is a long window (every staged file
and backup copied and hashed, plus the save copy): a target's
parent folder swapped for a link into the save folder during that
window sent the mutation through the link, and the file landed in
save/ — a path the dry run never named, under the standing rule
that saves are never written. Adapted from the review's executed
proof (work/review-proofs-A/p4_symlink_parent_swap.py), which
wrote save/New.adx and returned success against the pre-fix tree.

The fix re-proves containment inside _just_before_mutation, on the
shared mutation path, so apply, undo and recovery all re-check:
plain path under an allowed root, no link on the way down, the
target itself not a link. These tests pin the swap refused on the
apply path and the same swap refused on the undo path, with the
save folder byte-identical afterwards.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import has_ffmpeg, make_card, tone_adx_bytes

from encore_studio import (Refusal, apply_plan, detect_layout,
                           plan_install_tracks, undo_last)
import encore_studio.transactions as tx


def _save_tree(encore: Path) -> dict:
    save = encore / "save"
    return {p.relative_to(save).as_posix(): p.read_bytes()
            for p in sorted(save.rglob("*")) if p.is_file()}


@unittest.skipUnless(has_ffmpeg(), "ffmpeg needed for synthetic ADX")
class MutationContainmentTests(unittest.TestCase):
    def _card(self):
        base = Path(tempfile.mkdtemp())
        encore = make_card(base / "card")
        layout = detect_layout(base / "card", library_base=base / "lib")
        src = base / "in"
        src.mkdir()
        (src / "New.adx").write_bytes(tone_adx_bytes(440, 1.0))
        return base, encore, layout, src

    def _swap_during_staging(self, encore: Path, layout):
        """Patch the staging copy so the first staged copy swaps
        custom_tracks for a link into save/, exactly the window the
        proof used."""
        ct = encore / "custom_tracks"
        save_dir = encore / "save"
        real_copy = tx._copy_verified
        swapped = []

        def swapping_copy(source, destination, digest, what):
            if not swapped:
                shutil.rmtree(ct)
                os.symlink(save_dir, ct)
                swapped.append(True)
            return real_copy(source, destination, digest, what)

        return swapping_copy, real_copy

    def test_parent_symlink_swap_during_apply_is_refused(self):
        base, encore, layout, src = self._card()
        plan = plan_install_tracks(layout, [src / "New.adx"])
        self.assertTrue(plan.ok, plan.summary(layout))
        before = _save_tree(encore)
        patch, real = self._swap_during_staging(encore, layout)
        tx._copy_verified = patch
        try:
            with self.assertRaises(Refusal):
                apply_plan(layout, plan)
        finally:
            tx._copy_verified = real
        # Nothing landed in the saves, and the save tree is untouched.
        self.assertFalse((encore / "save" / "New.adx").exists())
        self.assertEqual(_save_tree(encore), before)

    def test_parent_symlink_swap_during_undo_is_refused(self):
        base, encore, layout, src = self._card()
        plan = plan_install_tracks(layout, [src / "New.adx"])
        self.assertTrue(plan.ok, plan.summary(layout))
        apply_plan(layout, plan)
        self.assertTrue((encore / "custom_tracks" / "New.adx").is_file())
        before = _save_tree(encore)
        # Undo of an add removes the card copy: its pass 2 mutates
        # through the same _just_before_mutation. Swap the parent
        # for a link into save/ at the seam where the undo's staging
        # is done and its mutations have not yet run (the append of
        # staged_and_backed_up to the undo's journal).
        ct = encore / "custom_tracks"
        real_append = tx._append_journal
        swapped = []

        def swapping_append(path, record):
            result = real_append(path, record)
            if not swapped and record.get("event") == "staged_and_backed_up":
                shutil.rmtree(ct)
                os.symlink(encore / "save", ct)
                swapped.append(True)
            return result

        tx._append_journal = swapping_append
        try:
            with self.assertRaises(Refusal):
                undo_last(layout)
        finally:
            tx._append_journal = real_append
        self.assertTrue(swapped)
        self.assertEqual(_save_tree(encore), before)

    def test_direct_mutation_checks(self):
        base, encore, layout, src = self._card()
        target = encore / "custom_tracks" / "New.adx"
        # A plain target in a plain folder passes.
        tx._just_before_mutation(layout, target, None)
        # The target itself as a link is refused.
        os.symlink(encore / "save" / "save.bin", target)
        with self.assertRaises(Refusal):
            tx._just_before_mutation(layout, target, None)
        target.unlink()
        # A target outside every allowed root is refused.
        outside = encore / "save" / "New.adx"
        with self.assertRaises(Refusal):
            tx._just_before_mutation(layout, outside, None)


if __name__ == "__main__":
    unittest.main()
