"""The six serious items from the Dec 29 review (Sheet row 1879) that
are not about tool pins or detection: a refused plan armed by editing
it, half a graffiti pair, and the save copy left out of Review's space
check. Synthetic folders only."""
import unittest

from encore_studio import (Refusal, apply_plan, plan_install_tracks,
                           plan_undo_last)
from encore_studio.transactions import apply_undo_plan
from test_pack_it_in import A, B, Base


class ArmedPlanTests(Base):
    """c. A refused plan cannot be armed by changing its lists."""

    def test_a_space_refusal_cannot_be_cleared_away(self):
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx")],
                                   card_free_bytes=1)
        self.assertFalse(plan.ok)
        plan.refusals.clear()
        self.assertTrue(plan.ok)  # the lists alone now say yes
        with self.assertRaises(Refusal) as cm:
            apply_plan(self.layout, plan, card_free_bytes=10**9,
                       library_free_bytes=10**9)
        self.assertEqual(cm.exception.code, "plan_edited")
        self.assertFalse((self.tracks / "One.adx").exists())

    def test_a_conflict_cannot_be_cleared_away(self):
        self.install("One.adx", A)
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx", B)])
        self.assertTrue(plan.conflicts, plan.summary(self.layout))
        plan.conflicts.clear()
        plan.refusals.clear()
        with self.assertRaises(Refusal) as cm:
            apply_plan(self.layout, plan)
        self.assertEqual(cm.exception.code, "plan_edited")
        self.assertEqual((self.tracks / "One.adx").read_bytes(), A)

    def test_an_operation_cannot_be_swapped_after_review(self):
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx")])
        self.assertTrue(plan.ok)
        plan.operations[0].target = self.tracks / "Other.adx"
        with self.assertRaises(Refusal) as cm:
            apply_plan(self.layout, plan)
        self.assertEqual(cm.exception.code, "plan_edited")
        self.assertFalse((self.tracks / "Other.adx").exists())
        self.assertFalse((self.tracks / "One.adx").exists())

    def test_a_refused_undo_cannot_be_armed(self):
        self.install("One.adx", A)
        (self.tracks / "One.adx").write_bytes(B)  # changed since
        plan = plan_undo_last(self.layout)
        self.assertFalse(plan.ok)
        plan.refusals.clear()
        with self.assertRaises(Refusal) as cm:
            apply_undo_plan(self.layout, plan)
        self.assertEqual(cm.exception.code, "plan_edited")
        self.assertEqual((self.tracks / "One.adx").read_bytes(), B)

    def test_an_untouched_plan_and_undo_still_apply(self):
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx")])
        apply_plan(self.layout, plan)
        self.assertEqual((self.tracks / "One.adx").read_bytes(), A)
        apply_undo_plan(self.layout, plan_undo_last(self.layout))
        self.assertFalse((self.tracks / "One.adx").exists())


if __name__ == "__main__":
    unittest.main()
