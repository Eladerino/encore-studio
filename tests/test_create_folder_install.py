"""Create-the-folder (missing-folder repair) on an install target.

Dec 28, 2026: Brandon's hands-on run of the current build, with his
PC install chosen and assessed fine, offered CREATE IT for the
missing custom tracks folder, but the Review page refused: "That is
not the JSRF Encore folder in a switch folder, so Studio will not
create anything in it." plan_missing_folder_repair was written in
the card-only V1 (Dec 17) and never learned the install kind: it
demanded the card's shape (a folder named jsrf-encore inside a
switch folder) and the card's NRO, neither of which an install
folder has. These tests pin the fix: an install target plans and
applies into exactly the custom_tracks folder the checklist reader
counts (game_dir/custom_tracks), with the same preview, fingerprint
and drift fences as the card; the card path, including its refusal
wording, is byte-identical; and a refused plan never arms the
Review page's primary button.

Qt tests skip cleanly where PySide6 is absent.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from helpers import make_card, make_install

from encore_studio import (FolderRepairPlan, Layout, Refusal,
                           apply_missing_folder_repair, detect_layout,
                           plan_missing_folder_repair)

try:
    from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel
    HAVE_QT = True
except Exception:
    HAVE_QT = False


def tree_snapshot(root: Path) -> set[str]:
    out = set()
    for p in sorted(root.rglob("*")):
        out.add(p.relative_to(root).as_posix() + ("/" if p.is_dir() else ""))
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.base = Path(self.td.name)
        self.library = self.base / "Documents" / "Encore Studio"

    def tearDown(self):
        self.td.cleanup()

    def install(self, *, custom: bool = False, parent: bool = False):
        root = self.base / "Games"
        install = make_install(root)
        if not custom:
            (install / "custom_tracks").rmdir()
        layout = detect_layout(root if parent else install,
                               library_base=self.library)
        self.assertEqual(layout.kind, "install")
        return layout, install


class InstallRepairTests(Base):
    def test_plan_and_apply_creates_the_folder_the_reader_counts(self):
        layout, install = self.install()
        self.assertEqual(layout.custom_tracks, install / "custom_tracks")
        games = self.base / "Games"
        before = tree_snapshot(games)
        plan = plan_missing_folder_repair(layout)
        self.assertTrue(plan.ok, plan.summary())
        self.assertEqual(plan.folders, ("custom_tracks",))
        self.assertEqual(tree_snapshot(games), before)  # preview only
        self.assertEqual(apply_missing_folder_repair(layout, plan),
                         ("custom_tracks",))
        self.assertTrue((install / "custom_tracks").is_dir())
        self.assertEqual(tree_snapshot(games) - before,
                         {"JSRF Encore/custom_tracks/"})
        # And now there is nothing left to repair.
        again = plan_missing_folder_repair(layout)
        self.assertEqual(again.folders, ())
        with self.assertRaises(Refusal):
            apply_missing_folder_repair(layout, again)

    def test_install_chosen_by_parent_folder_repairs_the_child(self):
        layout, install = self.install(parent=True)
        plan = plan_missing_folder_repair(layout)
        self.assertTrue(plan.ok, plan.summary())
        apply_missing_folder_repair(layout, plan)
        self.assertTrue((install / "custom_tracks").is_dir())

    def test_install_drift_and_wrong_fingerprint_refuse(self):
        layout, install = self.install()
        plan = plan_missing_folder_repair(layout)
        (install / "custom_tracks").mkdir()  # appeared after preview
        with self.assertRaises(Refusal):
            apply_missing_folder_repair(layout, plan)
        (install / "custom_tracks").rmdir()
        plan = plan_missing_folder_repair(layout)
        wrong = FolderRepairPlan(plan.folders, (),
                                 dict(plan.card_fingerprint, encore=-1))
        with self.assertRaises(Refusal) as cm:
            apply_missing_folder_repair(layout, wrong)
        self.assertEqual(cm.exception.code, "wrong_card")
        self.assertFalse((install / "custom_tracks").exists())

    def test_install_refusals_speak_install_words(self):
        # A folder that is not an install at all, handed in as one.
        plain = self.base / "plain"
        (plain / "game").mkdir(parents=True)
        layout = Layout("install", "hand-built", plain.parent, plain,
                        library_dir=self.library, kind="install")
        plan = plan_missing_folder_repair(layout)
        self.assertFalse(plan.ok)
        self.assertIn("not a JSRF Encore install folder", plan.summary())
        self.assertNotIn("switch folder", plan.summary())
        with self.assertRaises(Refusal):
            apply_missing_folder_repair(layout, plan)
        # A missing install folder: fresh-install refusal, install words.
        gone = Layout("install", "hand-built", plain.parent,
                      self.base / "gone", library_dir=self.library,
                      kind="install")
        plan = plan_missing_folder_repair(gone)
        self.assertFalse(plan.ok)
        self.assertIn("install folder is not there", plan.summary())
        self.assertIn("does not do a fresh install", plan.summary())

    def test_install_file_where_custom_tracks_belongs_refuses(self):
        layout, install = self.install(custom=True)
        (install / "custom_tracks").rmdir()
        (install / "custom_tracks").write_bytes(b"a file")
        plan = plan_missing_folder_repair(layout)
        self.assertFalse(plan.ok)
        self.assertIn("Something else is where custom_tracks belongs",
                      plan.summary())


class CardRepairUnchangedTests(Base):
    def test_card_round_trip_still_exact(self):
        root = self.base / "card"
        make_card(root, custom=False)
        layout = detect_layout(root, library_base=self.library)
        plan = plan_missing_folder_repair(layout)
        self.assertTrue(plan.ok, plan.summary())
        self.assertEqual(apply_missing_folder_repair(layout, plan),
                         ("custom_tracks",))
        self.assertTrue(
            (root / "switch" / "jsrf-encore" / "custom_tracks").is_dir())

    def test_card_shape_refusal_wording_is_the_historic_string(self):
        # A jsrf-encore folder NOT inside a switch folder, card kind:
        # the refusal Brandon would have seen before this fix, kept
        # byte-identical for card targets.
        stray = self.base / "loose" / "jsrf-encore"
        stray.mkdir(parents=True)
        (stray / "jsrf-encore.nro").write_bytes(b"nro")
        layout = Layout("game", "hand-built", self.base / "elsewhere",
                        stray, library_dir=self.library, kind="card")
        plan = plan_missing_folder_repair(layout)
        self.assertFalse(plan.ok)
        self.assertEqual(
            plan.summary(),
            "That is not the JSRF Encore folder in a switch folder, "
            "so Studio will not create anything in it.")

    def test_unrelated_folder_is_refused_at_detection(self):
        junk = self.base / "junk"
        (junk / "whatever").mkdir(parents=True)
        with self.assertRaises(Refusal) as cm:
            detect_layout(junk, library_base=self.library)
        self.assertEqual(cm.exception.code, "misclick")


def _wait_for(test, predicate, what, timeout=15.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while not predicate() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    test.assertTrue(predicate(), f"timed out waiting for {what}")


def _texts(widget):
    from encore_studio import qt_app as qa
    parts = [w.text() for w in widget.findChildren(QLabel)]
    parts += [w.accessibleName() for w in widget.findChildren(qa.Strip)]
    return " ".join(parts)


def _button(widget, name):
    for b in widget.findChildren(QAbstractButton):
        if b.accessibleName() == name:
            return b
    return None


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class RepairReviewUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _window(self, target: Path, library: Path):
        from encore_studio import qt_app as qa
        win = qa.StudioWindow(card_path=str(target), library_dir=library)
        self.addCleanup(win.close)
        _wait_for(self, lambda: not win.busy, "the first checks")
        return win

    def test_install_review_names_the_install_path_and_arms_create(self):
        base = Path(tempfile.mkdtemp())
        install = make_install(base / "Games")
        (install / "custom_tracks").rmdir()
        win = self._window(install, base / "Documents")
        win.go("card")
        _wait_for(self, lambda: _button(win, "Create it…") is not None,
                  "the Create it button")
        _button(win, "Create it…").click()
        _wait_for(self, lambda: win.page == "review", "the review page")
        text = _texts(win)
        self.assertIn("Install JSRF Encore/custom_tracks", text)
        self.assertNotIn("switch/jsrf-encore", text)
        self.assertNotIn("in a switch folder", text)
        primary = _button(win, "Create the folder")
        self.assertIsNotNone(primary)
        self.assertTrue(primary.isEnabled())

    def test_refused_repair_review_never_arms_create(self):
        base = Path(tempfile.mkdtemp())
        encore = make_card(base / "card", custom=False)
        (encore / "jsrf-encore.nro").unlink()  # repair must refuse: no NRO
        win = self._window(base / "card", base / "Documents")
        win.go("card")
        _wait_for(self, lambda: _button(win, "Create it…") is not None,
                  "the Create it button")
        _button(win, "Create it…").click()
        _wait_for(self, lambda: win.page == "review", "the review page")
        text = _texts(win)
        self.assertIn("was not found in the Encore folder", text)
        primary = _button(win, "Create the folder")
        self.assertIsNotNone(primary)
        self.assertFalse(primary.isEnabled())
        primary.click()  # a disabled button cannot fire
        self.assertEqual(win.page, "review")
        self.assertFalse((encore / "custom_tracks").exists())


if __name__ == "__main__":
    unittest.main()
