import struct
import tempfile
import unittest
from pathlib import Path

from helpers import (has_ffmpeg, make_card, make_install, tone_adx_bytes,
                     tree_snapshot)
from encore_studio import Refusal, checklist, classify_own_game, detect_layout
from encore_studio.detection import OLD_FOLDER_MESSAGE
from encore_studio.saves import PUT_BACK_STEPS, put_back_steps
from encore_studio.transactions import (MODS_FOLDER_MISSING,
                                        mods_folder_missing)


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


class InstallTargetTests(unittest.TestCase):
    """An Encore install folder off the Switch as a staging target."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.games = Path(self.td.name) / "Games"
        self.install = make_install(self.games)
        self.library = Path(self.td.name) / "Documents" / "Encore Studio"

    def tearDown(self):
        self.td.cleanup()

    def detect(self, path):
        return detect_layout(path, library_base=self.library)

    def test_install_folder_detected_itself_and_by_parent(self):
        for path in (self.install, self.games):
            layout = self.detect(path)
            self.assertEqual(layout.understood, "install")
            self.assertEqual(layout.kind, "install")
            self.assertEqual(layout.game_dir, self.install)
            self.assertEqual(layout.switch_dir, self.games)
            self.assertEqual(layout.library_dir, self.library)
            self.assertFalse(self.library.exists())  # detection writes nothing

    def test_card_layouts_still_say_card(self):
        root = Path(self.td.name) / "card"
        encore = make_card(root)
        self.assertEqual(self.detect(root).kind, "card")
        self.assertEqual(self.detect(encore).kind, "card")

    def test_incomplete_signature_is_refused(self):
        bare = Path(self.td.name) / "bare"
        (bare / "game").mkdir(parents=True)
        with self.assertRaises(Refusal):
            self.detect(bare)
        (bare / "save").mkdir()  # game + save, but no options or settings
        with self.assertRaises(Refusal):
            self.detect(bare)

    def test_two_install_folders_refused_as_ambiguous(self):
        both = Path(self.td.name) / "both"
        both.mkdir()
        make_install(both)  # both/JSRF Encore
        second = both / "Encore Again"
        (second / "game").mkdir(parents=True)
        (second / "save").mkdir()
        (second / "options.txt").write_text("x")
        (second / "custom_tracks").mkdir()  # a sign of Encore itself
        with self.assertRaises(Refusal) as cm:
            self.detect(both)
        self.assertEqual(cm.exception.code, "two_install_folders")

    def test_library_overlap_still_refused_for_installs(self):
        with self.assertRaises(Refusal) as cm:
            detect_layout(self.install,
                          library_base=self.install / "Encore Studio")
        self.assertEqual(cm.exception.code, "library_on_card")
        # A library elsewhere on the same drive is fine: the install's
        # parent folder is not a volume root to stay clear of.
        layout = detect_layout(self.install, library_base=self.library)
        self.assertEqual(layout.kind, "install")

    def test_install_checklist_program_line_from_engine_exe(self):
        lines = {l.id: l for l in checklist(self.detect(self.install),
                                            free_bytes=10**9)}
        self.assertNotIn("nro", lines)
        self.assertEqual(lines["program"].status, "pass")
        self.assertEqual(lines["program"].data["name"], "jsrf_recomp.exe")
        self.assertEqual(len(lines["program"].data["sha256"]), 64)
        self.assertIn("on this drive", lines["free_space"].detail)
        self.assertEqual(lines["own_game"].status, "pass")

    def test_install_checklist_without_program_warns_not_fails(self):
        bare = Path(self.td.name) / "phonecopy"
        install = make_install(bare, exe=False)
        lines = {l.id: l for l in checklist(self.detect(install),
                                            free_bytes=10**9)}
        self.assertEqual(lines["program"].status, "warning")
        self.assertIn("phone or Mac", lines["program"].detail)
        self.assertFalse([l for l in lines.values() if l.status == "fail"])

    def test_install_wording_for_mods_and_save_steps(self):
        layout = self.detect(self.install)
        self.assertNotIn("card", mods_folder_missing(layout))
        self.assertIn("start Encore once", mods_folder_missing(layout))
        card_root = Path(self.td.name) / "card2"
        make_card(card_root)
        card = self.detect(card_root)
        self.assertEqual(mods_folder_missing(card), MODS_FOLDER_MISSING)
        self.assertIn("install folder", put_back_steps(layout))
        self.assertEqual(put_back_steps(card), PUT_BACK_STEPS)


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


class LooseFolderTests(unittest.TestCase):
    """Detection needs a sign of Encore, not just a folder name or the
    common names game, save and options.txt (row 1879 b)."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.base = Path(self.td.name)
        self.library = self.base / "Documents" / "Encore Studio"

    def tearDown(self):
        self.td.cleanup()

    def detect(self, path):
        return detect_layout(path, library_base=self.library)

    def test_any_folder_named_jsrf_encore_is_not_enough(self):
        loose = self.base / "Downloads" / "jsrf-encore"
        (loose / "src").mkdir(parents=True)
        for chosen in (loose, loose.parent):
            with self.assertRaises(Refusal) as cm:
                self.detect(chosen)
            self.assertEqual(cm.exception.code, "loose_encore_folder",
                             str(chosen))

    def test_a_copied_card_folder_off_the_card_is_not_enough(self):
        # The Switch folder copied to the PC: Encore never reads it.
        loose = self.base / "backup" / "jsrf-encore"
        loose.mkdir(parents=True)
        (loose / "jsrf-encore.nro").write_bytes(b"nro")
        with self.assertRaises(Refusal) as cm:
            self.detect(loose)
        self.assertEqual(cm.exception.code, "loose_encore_folder")

    def test_game_save_and_options_alone_are_not_an_install(self):
        other = self.base / "Some Other Game"
        (other / "game").mkdir(parents=True)
        (other / "save").mkdir()
        (other / "options.txt").write_text("volume=3\n")
        for chosen in (other, self.base):
            with self.assertRaises(Refusal) as cm:
                self.detect(chosen)
            self.assertEqual(cm.exception.code, "misclick", str(chosen))

    def test_each_sign_of_encore_admits_an_install(self):
        for sign in ("custom_tracks", "engine", "xbe", "iso"):
            folder = self.base / f"install-{sign}"
            (folder / "game").mkdir(parents=True)
            (folder / "save").mkdir()
            (folder / "options.txt").write_text("x")
            if sign == "custom_tracks":
                (folder / "custom_tracks").mkdir()
            elif sign == "engine":
                (folder / "engine").mkdir()
                (folder / "engine" / "jsrf_recomp.exe").write_bytes(b"e")
            elif sign == "xbe":
                (folder / "game" / "default.xbe").write_bytes(b"x")
            else:
                (folder / "game" / "My Copy.iso").write_bytes(b"i")
            self.assertEqual(self.detect(folder).kind, "install", sign)

    def test_install_named_jsrf_encore_off_the_card_is_an_install(self):
        install = self.base / "Games" / "jsrf-encore"
        (install / "game").mkdir(parents=True)
        (install / "save").mkdir()
        (install / "options.txt").write_text("x")
        (install / "custom_tracks").mkdir()
        for chosen in (install, install.parent):
            layout = self.detect(chosen)
            self.assertEqual(layout.kind, "install", str(chosen))
            self.assertEqual(layout.game_dir, install)

    def test_switch_shapes_still_detected(self):
        card = self.base / "SD"
        (card / "switch" / "jsrf-encore").mkdir(parents=True)
        for chosen in (card, card / "switch", card / "switch" / "jsrf-encore"):
            self.assertEqual(self.detect(chosen).game_dir.name, "jsrf-encore")
        upper = self.base / "SD2" / "Switch" / "jsrf-encore"
        upper.mkdir(parents=True)
        self.assertEqual(self.detect(upper.parent).game_dir, upper)


if __name__ == "__main__":
    unittest.main()
