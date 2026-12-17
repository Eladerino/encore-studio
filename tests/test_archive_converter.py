import hashlib
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path

from helpers import has_ffmpeg, png_bytes, tone_adx_bytes, tone_wav
from encore_studio import (
    ConvertOptions, GatedRefusal, LoopingEncoderConfig, Refusal,
    convert_track_no_loop, encode_looping_adx, encoder_status,
    extract_zip_safely, inspect_zip, render_mix_no_loop, verify_adx,
)
# Internal prototype only, not the v1 API (joined tracks are gated).
from encore_studio.mix import (MixManifest, MixTrack, parse_mix_manifest,
                               validate_mix_folder, write_mix_manifest)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def make_zip(self, entries, name="pack.zip", compression=zipfile.ZIP_DEFLATED):
        p = self.d / name
        with zipfile.ZipFile(p, "w", compression) as zf:
            for entry, data in entries:
                if isinstance(entry, zipfile.ZipInfo):
                    zf.writestr(entry, data)
                else:
                    zf.writestr(entry, data)
        return p

    def assert_refused(self, entries, needle, name="pack.zip"):
        report = inspect_zip(self.make_zip(entries, name))
        self.assertFalse(report.ok, entries)
        text = "; ".join(str(r) for r in report.refusals)
        self.assertIn(needle, text)
        for r in report.refusals:
            self.assertTrue(r.entry and r.reason)
        return report

    def make_backslash_zip(self, stored_name, data, name):
        # ZipInfo() and writestr(str) rewrite backslashes to forward
        # slashes on Windows, so a plain string fixture never stores
        # the attack there. Assign the name after construction, which
        # is what a hostile or foreign zip writer can put on disk, and
        # prove the stored central-directory name really kept it.
        info = zipfile.ZipInfo("placeholder.adx")
        info.filename = info.orig_filename = stored_name
        p = self.make_zip([(info, data)], name)
        with zipfile.ZipFile(p) as zf:
            self.assertEqual(zf.infolist()[0].orig_filename, stored_name)
        return p

    def test_attacks_each_named_with_reason(self):
        adx = tone_adx_bytes() if has_ffmpeg() else b"x" * 100
        self.assert_refused([("../evil.adx", adx)], "traversal", "a.zip")
        self.assert_refused([("/abs.adx", adx)], "absolute", "b.zip")
        self.assert_refused([("C:/abs.adx", adx)], "absolute", "c.zip")
        # Backslashes are refused as backslashes, traversal or not:
        # "folder\song.adx" is the case Windows zipfile would otherwise
        # normalize into a clean, acceptable "folder/song.adx".
        for stored, zip_name in (("a\\..\\evil.adx", "d.zip"),
                                 ("folder\\song.adx", "d2.zip")):
            report = inspect_zip(self.make_backslash_zip(stored, adx, zip_name))
            self.assertFalse(report.ok, stored)
            self.assertIn("backslashes",
                          "; ".join(str(r) for r in report.refusals))
            self.assertEqual(report.refusals[0].entry, stored)
        self.assert_refused([("Track.adx", adx), ("track.ADX", adx)],
                            "capital letters are ignored", "e.zip")
        self.assert_refused([("CON.adx", adx)], "reserved", "f.zip")
        self.assert_refused([("song.adx ", adx)], "dot or space", "g.zip")
        self.assert_refused([("folder./song.adx", adx)], "dot or space", "h.zip")
        self.assert_refused([("run.exe", b"MZ")], "never code", "i.zip")
        self.assert_refused([("setup.ps1", b"x")], "never code", "j.zip")
        self.assert_refused([("game.nro", b"x")], "never code", "k.zip")
        self.assert_refused([("inner.zip", b"PK")], "archives inside archives", "l.zip")
        self.assert_refused([("readme.docx", b"x")], "Studio v1 understands", "m.zip")
        self.assert_refused([("disc.iso", b"x")], "archives inside archives", "n.zip")

    def test_symlink_refused(self):
        info = zipfile.ZipInfo("link.adx")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        self.assert_refused([(info, "/etc/passwd")], "symbolic links")

    def test_zip_bomb_ratio_and_absurd_total(self):
        self.assert_refused([("huge.adx", bytes(8 * 1024 * 1024))], "zip bomb", "bomb.zip")
        p = self.make_zip([("a.adx", b"x" * 5000)], "total.zip",
                          compression=zipfile.ZIP_STORED)
        report = inspect_zip(p, max_total_bytes=1000)
        self.assertFalse(report.ok)
        self.assertIn("more than Studio will import", str(report.refusals[-1]))

    @unittest.skipUnless(has_ffmpeg(), "ffmpeg needed for synthetic ADX")
    def test_clean_zip_extracts_and_unsafe_extract_writes_nothing(self):
        p = self.make_zip([("01.adx", tone_adx_bytes()),
                           ("02.adx", tone_adx_bytes(660))], "clean.zip")
        report = inspect_zip(p)
        self.assertTrue(report.ok, report.refusals)
        written = extract_zip_safely(p, self.d / "out")
        self.assertEqual(len(written), 2)
        self.assertTrue(verify_adx(self.d / "out" / "01.adx").ok)
        bad = self.make_zip([("../evil.adx", tone_adx_bytes())], "bad.zip")
        with self.assertRaises(Refusal):
            extract_zip_safely(bad, self.d / "out2")
        self.assertFalse((self.d / "evil.adx").exists())
        self.assertFalse((self.d / "out2").exists())


@unittest.skipUnless(has_ffmpeg(), "ffmpeg needed for synthetic audio")
class ConverterTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_no_loop_mode_is_explicit_and_labelled(self):
        wav = tone_wav(self.d / "tone.wav", 440, 2.0)  # 48 kHz mono in
        with self.assertRaises(Refusal) as cm:
            convert_track_no_loop(wav, self.d / "Tone.adx")
        self.assertEqual(cm.exception.code, "no_loop_not_acknowledged")
        self.assertIn("play once", str(cm.exception))
        result = convert_track_no_loop(
            wav, self.d / "Tone.adx",
            ConvertOptions(trim_end=1.0, fade_out=0.1),
            acknowledge_no_loop=True)
        self.assertFalse(result.looping)
        self.assertIn("then the game will go silent", " ".join(result.warnings))
        self.assertNotIn("loudness", " ".join(result.warnings).lower())
        checked = verify_adx(result.path)
        self.assertTrue(checked.ok, checked.reason)
        self.assertAlmostEqual(checked.info.duration_seconds, 1.0, delta=0.1)
        with self.assertRaises(Refusal):
            convert_track_no_loop(wav, self.d / "Tone.adx", acknowledge_no_loop=True)

    def test_looping_encoder_gated_in_every_unverified_shape(self):
        wav = tone_wav(self.d / "tone.wav")
        status = encoder_status()
        self.assertFalse(status["looping_verified"])
        with self.assertRaises(GatedRefusal) as cm:
            encode_looping_adx(wav, self.d / "x.adx", 0)
        self.assertIn("FFmpeg cannot write loop points", str(cm.exception))
        self.assertIn("will not forge", str(cm.exception))
        fake = self.d / "VGAudioCli"
        fake.write_bytes(b"not a real encoder")
        with self.assertRaises(GatedRefusal):
            encode_looping_adx(wav, self.d / "x.adx", 0, config=LoopingEncoderConfig(
                "vgaudio", fake, "0" * 64))
        digest = hashlib.sha256(fake.read_bytes()).hexdigest()
        with self.assertRaises(GatedRefusal) as cm:
            encode_looping_adx(wav, self.d / "x.adx", 0, config=LoopingEncoderConfig(
                "vgaudio", fake, digest))
        self.assertIn("not been proven", str(cm.exception))
        self.assertFalse((self.d / "x.adx").exists())

    def test_joined_render_gated_whole_with_no_number(self):
        a = tone_wav(self.d / "a.wav", 440, 3.0)
        b = tone_wav(self.d / "b.wav", 660, 3.0)
        with self.assertRaises(GatedRefusal) as cm:
            render_mix_no_loop([a, b], self.d / "Mix.adx",
                               crossfade_seconds=1.0, acknowledge_no_loop=True)
        self.assertIn("not yet proved a real length bound", str(cm.exception))
        self.assertFalse(any(c.isdigit() for c in str(cm.exception)))
        self.assertFalse((self.d / "Mix.adx").exists())


@unittest.skipUnless(has_ffmpeg(), "ffmpeg needed for synthetic ADX")
class MixTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name) / "mix"
        self.d.mkdir()
        (self.d / "01 - One.adx").write_bytes(tone_adx_bytes(440, 1.0))
        (self.d / "02 - Two.adx").write_bytes(tone_adx_bytes(660, 1.0))
        self.manifest = MixManifest("Night Drive", tracks=[
            MixTrack("01 - One.adx", "One", duration_ms=1000),
            MixTrack("02 - Two.adx", "Two", duration_ms=1000,
                     extra={"crossfade_ms": "2000"})])

    def tearDown(self):
        self.td.cleanup()

    def test_round_trip_and_validate(self):
        write_mix_manifest(self.manifest, self.d / "mix.txt")
        text = (self.d / "mix.txt").read_text()
        self.assertTrue(text.startswith("jsrf-mix 1\n"))
        parsed = validate_mix_folder(self.d)
        self.assertEqual(parsed.name, "Night Drive")
        self.assertEqual(parsed.tracks[1].extra["crossfade_ms"], "2000")

    def test_missing_track_refuses_whole_mix_by_name(self):
        write_mix_manifest(self.manifest, self.d / "mix.txt")
        (self.d / "02 - Two.adx").unlink()
        with self.assertRaises(Refusal) as cm:
            validate_mix_folder(self.d)
        self.assertIn("refused whole", str(cm.exception))
        self.assertIn("02 - Two.adx", str(cm.exception))

    def test_corrupt_track_refuses_whole_mix_by_name(self):
        write_mix_manifest(self.manifest, self.d / "mix.txt")
        (self.d / "01 - One.adx").write_bytes(tone_adx_bytes()[:4000])
        with self.assertRaises(Refusal) as cm:
            validate_mix_folder(self.d)
        self.assertIn("01 - One.adx", str(cm.exception))
        self.assertIn("cut off", str(cm.exception))

    def test_version_paths_and_duplicates_refused(self):
        cases = {
            "jsrf-mix 2\nname=X\n\n[track]\nfile=01 - One.adx\n": "newer",
            "jsrf-mix 1\nname=X\n\n[track]\nfile=../evil.adx\n": "bare names",
            ("jsrf-mix 1\nname=X\n\n[track]\nfile=A.adx\n\n[track]\nfile=a.ADX\n"):
                "same",
        }
        for text, needle in cases.items():
            (self.d / "mix.txt").write_text(text)
            with self.assertRaises(Refusal) as cm:
                parse_mix_manifest(self.d / "mix.txt")
            self.assertIn(needle, str(cm.exception))


if __name__ == "__main__":
    unittest.main()
