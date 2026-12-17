import struct
import tempfile
import unittest
from pathlib import Path

from helpers import has_ffmpeg, make_card, tone_adx_bytes, tree_snapshot
from encore_studio import Refusal, checklist, classify_own_game, detect_layout
from encore_studio.detection import OLD_FOLDER_MESSAGE


class DetectionTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name) / "card"
        self.encore = make_card(self.root)
        self.library = Path(self.td.name) / "Documents" / "Encore Studio"

    def tearDown(self):
        self.td.cleanup()

    def detect(self, path):
        return detect_layout(path, library_base=self.library)

    def test_accepts_sd_root_switch_and_game_and_says_which(self):
        cases = [(self.root, "sd_root"), (self.root / "switch", "switch"),
                 (self.encore, "game")]
        for path, kind in cases:
            layout = self.detect(path)
            self.assertEqual(layout.understood, kind)
            self.assertEqual(layout.game_dir, self.encore)
            self.assertTrue(layout.understood_text)
            self.assertEqual(layout.library_dir, self.library)
            self.assertFalse(self.library.exists())  # detection writes nothing

    def test_library_is_on_the_pc_and_overlap_with_card_is_refused(self):
        layout = self.detect(self.root)
        self.assertEqual(layout.library_dir.name, "Encore Studio")
        self.assertEqual(layout.library_dir.parent.name, "Documents")
        for bad in (self.root / "switch" / "Encore Studio",
                    self.encore / "Encore Studio", self.root, self.root.parent):
            with self.assertRaises(Refusal) as cm:
                detect_layout(self.root, library_base=bad)
            self.assertEqual(cm.exception.code, "library_on_card")

    def test_misclicks_refused_with_plain_reasons_and_no_writes(self):
        downloads = Path(self.td.name) / "Downloads"
        downloads.mkdir()
        (downloads / "notes.txt").write_text("x")
        before = tree_snapshot(downloads)
        for path in (downloads, downloads / "notes.txt",
                     Path(self.td.name) / "nope", self.encore / "custom_tracks"):
            with self.assertRaises(Refusal) as cm:
                self.detect(path)
            self.assertTrue(str(cm.exception))
        self.assertEqual(tree_snapshot(downloads), before)

    def test_switch_without_encore_refused(self):
        other = Path(self.td.name) / "other"
        (other / "switch").mkdir(parents=True)
        with self.assertRaises(Refusal) as cm:
            self.detect(other)
        self.assertIn("no jsrf-encore", str(cm.exception))

    def test_old_folder_only_says_start_encore_once(self):
        old_root = Path(self.td.name) / "oldcard"
        (old_root / "switch" / "jsrf-unleashed").mkdir(parents=True)
        with self.assertRaises(Refusal) as cm:
            self.detect(old_root)
        self.assertEqual(cm.exception.code, "old_folder")
        self.assertIn("start JSRF Encore once", str(cm.exception))
        self.assertIn("will not rename, merge or fix it", str(cm.exception))

    def test_old_beside_new_blocks_staging(self):
        (self.root / "switch" / "jsrf-unleashed").mkdir()
        layout = self.detect(self.root)
        self.assertEqual(layout.staging_refusal, OLD_FOLDER_MESSAGE)
        lines = {l.id: l for l in checklist(layout)}
        self.assertEqual(lines["old_folder"].status, "fail")

    def test_checklist_nro_size_hash_no_version_or_authenticity(self):
        layout = self.detect(self.root)
        lines = {l.id: l for l in checklist(layout, free_bytes=10**9)}
        self.assertEqual(lines["nro"].status, "pass")
        self.assertEqual(len(lines["nro"].data["sha256"]), 64)
        self.assertIn("does not claim a version", lines["nro"].detail)
        self.assertIn("does not prove where a file came from", lines["nro"].detail)
        self.assertEqual(lines["own_game"].status, "pass")
        self.assertEqual(lines["tracks"].data["cap"], 64)
        self.assertEqual(lines["free_space"].data["free_bytes"], 10**9)

    def test_second_nro_is_a_warning(self):
        (self.encore / "other.nro").write_bytes(b"x")
        lines = {l.id: l for l in checklist(self.detect(self.root))}
        self.assertEqual(lines["second_nro"].status, "warning")
        self.assertIn("other.nro", lines["second_nro"].detail)

    def test_missing_nro_fails(self):
        (self.encore / "jsrf-encore.nro").unlink()
        lines = {l.id: l for l in checklist(self.detect(self.root))}
        self.assertEqual(lines["nro"].status, "fail")

    @unittest.skipUnless(has_ffmpeg(), "ffmpeg needed for synthetic ADX")
    def test_track_count_full_and_over_cap(self):
        data = tone_adx_bytes()
        for i in range(64):
            (self.encore / "custom_tracks" / f"t{i:02d}.adx").write_bytes(data)
        lines = {l.id: l for l in checklist(self.detect(self.root))}
        self.assertEqual(lines["tracks"].status, "warning")
        (self.encore / "custom_tracks" / "t64.ADX").write_bytes(data)
        lines = {l.id: l for l in checklist(self.detect(self.root))}
        self.assertEqual(lines["tracks"].status, "fail")
        self.assertIn("not alphabetical", lines["tracks"].detail)


class OwnGameTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name) / "game"
        self.d.mkdir()

    def tearDown(self):
        self.td.cleanup()

    def test_default_xbe_wins_outright_over_two_images(self):
        (self.d / "default.xbe").write_bytes(b"x")
        (self.d / "a.iso").write_bytes(b"i")
        (self.d / "b.iso").write_bytes(b"i")
        self.assertEqual(classify_own_game(self.d).state, "extracted")

    def test_exactly_one_image_case_insensitive(self):
        (self.d / "My Copy.ISO").write_bytes(b"i" * 10)
        result = classify_own_game(self.d)
        self.assertEqual(result.state, "one_image")
        self.assertIn("cannot tell whether it is the supported version", result.detail)

    def test_bare_iso_and_iso_txt_excluded(self):
        (self.d / ".iso").write_bytes(b"i")
        (self.d / "x.iso.txt").write_bytes(b"i")
        self.assertEqual(classify_own_game(self.d).state, "missing")

    def test_media_alone_is_missing(self):
        (self.d / "Media").mkdir()
        (self.d / "Media" / "a.txt").write_text("x")
        self.assertEqual(classify_own_game(self.d).state, "missing")

    def test_multiple_images_named_never_deleted(self):
        (self.d / "a.iso").write_bytes(b"i")
        (self.d / "b.iso").write_bytes(b"i" * 5)
        result = classify_own_game(self.d)
        self.assertEqual(result.state, "multiple_images")
        self.assertEqual(result.image_names, ("a.iso", "b.iso"))
        self.assertTrue((self.d / "a.iso").exists() and (self.d / "b.iso").exists())

    def test_no_invented_image_extensions(self):
        for name in ("a.xiso", "a.cso", "a.img", "a.bin"):
            (self.d / name).write_bytes(b"i")
        self.assertEqual(classify_own_game(self.d).state, "missing")

    def test_extracted_without_media_warns_as_studio_observation(self):
        root = Path(self.td.name) / "card"
        encore = make_card(root, game="none")
        (encore / "game" / "default.xbe").write_bytes(b"x")
        lines = {l.id: l for l in checklist(detect_layout(root, library_base=Path(self.td.name) / 'Documents' / 'Encore Studio'))}
        self.assertEqual(lines["media"].status, "warning")
        self.assertIn("Studio's own observation", lines["media"].detail)


if __name__ == "__main__":
    unittest.main()
