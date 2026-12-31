"""The six serious items from the Dec 29 review (Sheet row 1879) that
are not about tool pins or detection: a refused plan armed by editing
it, half a graffiti pair, and the save copy left out of Review's space
check. Synthetic folders only."""
import unittest

from encore_studio import (Refusal, apply_plan, plan_install_tracks,
                           plan_undo_last)
from encore_studio import transactions as tx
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


class ReviewCountsTheSaveCopy(Base):
    """e. Review's space check counts the save copy, as apply does."""

    def setUp(self):
        super().setUp()
        titled = self.encore / "save" / "TitleData"
        titled.mkdir()
        (titled / "big.bin").write_bytes(b"s" * 5000)
        self.save_bytes = tx._save_copy_bytes(self.layout)
        self.assertGreater(self.save_bytes, 5000)

    def test_review_refuses_what_apply_would_refuse(self):
        roomy = plan_install_tracks(self.layout, [self.incoming("One.adx")],
                                    card_free_bytes=10**12,
                                    library_free_bytes=10**12)
        self.assertEqual(roomy.save_copy_bytes, self.save_bytes)
        self.assertEqual(roomy.library_peak_bytes,
                         roomy.library_byte_cost + self.save_bytes)
        self.assertIn("copy of your saves", roomy.summary(self.layout))
        # Room for the change but not for the save copy before it. The
        # test folders share one volume, so both free numbers are the
        # same and the check adds the card and PC costs together.
        old_fit = roomy.card_byte_cost + roomy.library_byte_cost
        tight = plan_install_tracks(self.layout, [self.incoming("One.adx")],
                                    card_free_bytes=old_fit,
                                    library_free_bytes=old_fit)
        self.assertFalse(tight.ok)
        self.assertTrue(any("free space" in r for r in tight.refusals),
                        tight.refusals)
        new_fit = roomy.card_byte_cost + roomy.library_peak_bytes
        just = plan_install_tracks(self.layout, [self.incoming("One.adx")],
                                   card_free_bytes=new_fit,
                                   library_free_bytes=new_fit)
        self.assertTrue(just.ok, just.refusals)

    def test_a_library_only_change_takes_no_save_copy(self):
        plan = plan_install_tracks(self.layout, [self.incoming("One.adx")],
                                   destination="library")
        self.assertEqual(plan.save_copy_bytes, 0)
        self.assertEqual(plan.library_peak_bytes, plan.library_byte_cost)
        self.assertNotIn("copy of your saves", plan.summary(self.layout))


if __name__ == "__main__":
    unittest.main()
