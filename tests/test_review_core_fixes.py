"""Core-module fixes from the Dec 21 source sweep (Sheet row 566).

Each test pins one defect found reading main 18b8ad3, so it cannot
come back: strict decoding of FFmpeg output, the Duration regex, the
shared probe deadline, partial tracks on a failed copy, save copies
over unreadable folders, titles line rules, detection with two Encore
folders, AppleDouble files, LF song names, manifest refusals, zip
file/folder clashes, the update page rule, early spelling checks,
lock cleanup and personal paths in journals."""
from __future__ import annotations

import json
import os
import shutil
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import has_ffmpeg, make_card, tone_adx_bytes, tone_wav

from encore_studio import converter, saves, settings, titles, tools, updates
from encore_studio.archive import inspect_zip
from encore_studio.common import Refusal, name_problem
from encore_studio.detection import Layout, classify_own_game, detect_layout
from encore_studio import manifest
from encore_studio import mods
from encore_studio import transactions as tx


def wav_with_title(path: Path, title: bytes, seconds: float = 3.0) -> Path:
    """A tone WAV carrying a LIST/INFO title tag of raw bytes."""
    tone_wav(path, 440, seconds)
    data = path.read_bytes()
    value = title + b"\x00"
    if len(value) % 2:
        value += b"\x00"
    info = b"INFO" + b"INAM" + struct.pack("<I", len(value)) + value
    chunk = b"LIST" + struct.pack("<I", len(info)) + info
    data = data + chunk
    data = data[:4] + struct.pack("<I", len(data) - 8) + data[8:]
    path.write_bytes(data)
    return path


class TmpCase(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)


@unittest.skipUnless(has_ffmpeg(), "needs FFmpeg")
class FfmpegOutputTests(TmpCase):
    def test_non_utf8_tag_does_not_crash_the_probe(self):
        for title in (b"Caf\xe9", b"\x8b\xc8"):  # Latin-1, Shift-JIS
            src = wav_with_title(self.d / "song.wav", title)
            self.assertAlmostEqual(converter.probe_duration(src), 3.0,
                                   places=1)

    def test_duration_in_a_tag_is_not_the_duration(self):
        src = wav_with_title(self.d / "song.wav", b"Duration: 00:00:01.00")
        self.assertAlmostEqual(converter.probe_duration(src), 3.0, places=1)


class ProbeDeadlineTests(unittest.TestCase):
    def test_no_module_level_deadline(self):
        self.assertFalse(hasattr(tools, "_ACTIVE_DEADLINE"))

    def test_find_tool_passes_its_deadline_explicitly(self):
        seen = []

        def fake(name, path, timeout=10.0, deadline=None):
            seen.append(deadline)
            return None

        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "ffmpeg"
            exe.write_bytes(b"x")
            with mock.patch.object(tools, "_candidates",
                                   return_value=iter([(exe, "PATH")])), \
                    mock.patch.object(tools, "_probe", side_effect=fake):
                tools.find_tool("ffmpeg")
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(seen[0])


class CommitFallbackTests(TmpCase):
    def test_failed_copy_leaves_no_partial_track(self):
        scratch = self.d / "scratch.adx"
        # Any bytes do: _commit moves files, it does not read audio.
        scratch.write_bytes(b"\x80\x00" + b"x" * 8190)
        dest = self.d / "lib" / "song.adx"
        dest.parent.mkdir()

        def full(a, b, *args, **kwargs):
            b.write(a.read(64))
            raise OSError(28, "No space left on device")

        with mock.patch.object(converter.sys, "platform", "linux"), \
                mock.patch.object(converter.os, "link",
                                  side_effect=OSError(1, "no links")), \
                mock.patch.object(converter.shutil, "copyfileobj",
                                  side_effect=full):
            with self.assertRaises(Refusal):
                converter._commit(scratch, dest, overwrite=False)
        self.assertFalse(dest.exists())


class SaveCopyTests(TmpCase):
    def _layout(self):
        game = self.d / "card/switch/jsrf-encore"
        ud = game / "save/UserData"
        (ud / "slot1").mkdir(parents=True)
        (ud / "top.bin").write_bytes(b"a")
        (ud / "slot1/precious.sav").write_bytes(b"b" * 10)
        return Layout("game", "x", game.parent, game, None, self.d / "lib")

    def test_unreadable_save_folder_refuses_instead_of_copying_less(self):
        lay = self._layout()
        real = os.scandir

        def flaky(p="."):
            if str(p).endswith("slot1"):
                raise OSError(5, "Input/output error")
            return real(p)

        with mock.patch("os.scandir", side_effect=flaky):
            with self.assertRaises(Refusal) as cm:
                saves.copy_saves(lay)
        self.assertEqual(cm.exception.code, "save_unreadable")
        copies = self.d / "lib" / saves.SAVE_COPIES
        if copies.exists():
            self.assertEqual([p for p in copies.iterdir()
                              if not p.name.startswith(".")], [])

    def test_unlistable_game_folder_is_not_no_saves(self):
        lay = self._layout()
        real = Path.iterdir

        def flaky(self_):
            if self_.name == "jsrf-encore":
                raise OSError(5, "Input/output error")
            return real(self_)

        with mock.patch.object(Path, "iterdir", flaky):
            with self.assertRaises(Refusal):
                saves.copy_saves(lay)
            # Status reads stay lenient.
            self.assertEqual(saves.save_sources(lay), [])


class TitlesTests(TmpCase):
    def test_line_breakers_refused_on_entry(self):
        for bad in ("a\u2028b", "a\x85b", "a\x0cb", "a\x1eb", "a\tb"):
            self.assertIsNotNone(titles.title_problem(bad), repr(bad))
            self.assertIsNotNone(titles.artist_problem(bad), repr(bad))
        self.assertIsNone(titles.title_problem("Café 曲"))

    def test_parser_splits_on_lf_only_and_takes_a_bom(self):
        table = titles.TitlesTable()
        titles.set_entry(table, "track01.adx", "One", "Artist")
        raw = titles.render_titles(table)
        again = titles.parse_titles_bytes(b"\xef\xbb\xbf" + raw)
        self.assertEqual(again.get("track01.adx").title, "One")
        crlf = raw.replace(b"\n", b"\r\n")
        self.assertEqual(titles.parse_titles_bytes(crlf)
                         .get("track01.adx").artist, "Artist")

    def test_master_write_is_atomic(self):
        table = titles.TitlesTable()
        titles.set_entry(table, "track01.adx", "One")
        target = self.d / "jsrf-titles.txt"
        target.write_bytes(b"old")
        with mock.patch("os.replace", side_effect=OSError(28, "full")):
            with self.assertRaises(OSError):
                titles.write_titles_file(table, target)
        self.assertEqual(target.read_bytes(), b"old")
        self.assertEqual([p.name for p in self.d.iterdir()],
                         ["jsrf-titles.txt"])

    def test_names_refuse_unicode_line_separators(self):
        for bad in ("a\u2028.adx", "a\u2029.adx", "a\x85.adx"):
            self.assertIsNotNone(name_problem(bad), repr(bad))


class DetectionTests(TmpCase):
    def test_two_encore_folders_are_not_guessed_at(self):
        sd = self.d / "SD"
        (sd / "switch/jsrf-encore").mkdir(parents=True)
        (sd / "jsrf-encore").mkdir()
        with self.assertRaises(Refusal) as cm:
            detect_layout(sd, library_base=self.d / "lib")
        self.assertEqual(cm.exception.code, "two_encore_folders")

    def test_switch_folder_still_detected(self):
        sd = self.d / "SD"
        (sd / "switch/jsrf-encore").mkdir(parents=True)
        lay = detect_layout(sd / "switch", library_base=self.d / "lib")
        self.assertEqual(lay.game_dir.name, "jsrf-encore")

    def test_appledouble_files_are_not_games_or_songs(self):
        g = self.d / "jsrf-encore/game"
        g.mkdir(parents=True)
        (g / "JSRF.iso").write_bytes(b"x" * 100)
        (g / "._JSRF.iso").write_bytes(b"\0\5\26\7" + b"\0" * 60)
        self.assertEqual(classify_own_game(g).state, "one_image")
        bgm = g / "Media/Z_ADX/BGM"
        bgm.mkdir(parents=True)
        (bgm / "bgm01.adx").write_bytes(b"")
        (bgm / "._bgm01.adx").write_bytes(b"")
        lay = Layout("game", "x", self.d, self.d / "jsrf-encore", None,
                     self.d / "lib")
        self.assertEqual(mods.stock_songs(lay), ("bgm01",))


class SongNameTests(TmpCase):
    def test_name_file_is_lf_bytes(self):
        adx = self.d / "bgm01.adx"
        adx.write_bytes(b"")
        written = mods.write_song_name(adx, "Title", "Artist")
        self.assertEqual(written.read_bytes(), b"Title\nArtist\n")


class ManifestTests(TmpCase):
    def test_non_utf8_and_deep_nesting_refuse_cleanly(self):
        p = self.d / "manifest.json"
        p.write_bytes(b"\xff\xfe{}")
        with self.assertRaises(Refusal) as cm:
            manifest.load_package_manifest(p)
        self.assertEqual(cm.exception.code, "manifest_invalid")
        with self.assertRaises(Refusal):
            manifest.parse_package_manifest("[" * 100000 + "]" * 100000)


class ZipTests(TmpCase):
    def test_file_and_folder_with_one_name_refused(self):
        import zipfile
        z = self.d / "x.zip"
        with zipfile.ZipFile(z, "w") as zf:
            # inspect_zip judges names and sizes, not audio, so no
            # FFmpeg is needed here.
            zf.writestr("a.adx", b"x" * 64)
            zf.writestr("a.adx/b.adx", b"x" * 64)
        report = inspect_zip(z)
        self.assertFalse(report.ok)
        self.assertTrue(any("also a folder" in r.reason
                            for r in report.refusals))


class UpdateRuleTests(unittest.TestCase):
    def test_superscript_digits_are_not_a_version(self):
        self.assertIsNone(updates.parse_version("v1.\u00b2"))
        rel = {"tag_name": "v9.\u00b2", "prerelease": False, "draft": False,
               "html_url": "https://github.com/Eladerino/encore-studio/"
                           "releases/tag/v9"}
        self.assertIsNone(updates.find_update([rel], current="0.1.3"))

    def test_only_studio_release_pages_on_github(self):
        def rel(url):
            return {"tag_name": "v9.0.0", "prerelease": False,
                    "draft": False, "html_url": url}
        good = "https://github.com/Eladerino/encore-studio/releases/tag/v9.0.0"
        self.assertIsNotNone(updates.find_update([rel(good)], "0.1.3"))
        for bad in ("https://api.github.com/repos/Eladerino/encore-studio/"
                    "releases/1",
                    "https://github.com/someone/else/releases/tag/v9.0.0",
                    "http://github.com/Eladerino/encore-studio/releases/x",
                    "https://github.com:444/Eladerino/encore-studio/releases/x"):
            self.assertIsNone(updates.find_update([rel(bad)], "0.1.3"), bad)


@unittest.skipUnless(has_ffmpeg(), "needs FFmpeg to make a real ADX track")
class EarlySpellingCheckTests(TmpCase):
    def setUp(self):
        super().setUp()
        root = self.d / "card"
        make_card(root)
        self.lay = detect_layout(root, library_base=self.d / "lib")
        src = self.d / "Song.adx"
        src.write_bytes(tone_adx_bytes(440, 1.0))
        tx.apply_plan(self.lay, tx.plan_install_tracks(self.lay, [src]))

    @staticmethod
    def _case_rename(folder: Path, old: str, new: str) -> None:
        """A case-only rename, as Explorer does it; works on case-
        sensitive and case-insensitive file systems alike."""
        tmp = folder / (old + ".tmp-rename")
        os.rename(folder / old, tmp)
        os.rename(tmp, folder / new)

    def test_undo_after_a_case_only_rename_refuses_before_writing(self):
        lib = self.lay.library_dir / "tracks"
        preview = tx.plan_undo_last(self.lay)
        self._case_rename(lib, "Song.adx", "song.adx")
        with self.assertRaises(Refusal):
            tx.apply_undo_plan(self.lay, preview)
        self.assertEqual([p.name for p in self.lay.custom_tracks.iterdir()
                          if p.suffix.lower() == ".adx"], ["Song.adx"])
        self.assertEqual(tx.find_unclosed_journals(self.lay), [])

    def test_apply_after_a_case_only_rename_refuses_before_writing(self):
        plan = tx.plan_disable_tracks(self.lay, ["Song.adx"])
        self._case_rename(self.lay.custom_tracks, "Song.adx", "song.adx")
        with self.assertRaises(Refusal):
            tx.apply_plan(self.lay, plan)
        self.assertEqual([p.name for p in self.lay.custom_tracks.iterdir()
                          if p.suffix.lower() == ".adx"], ["song.adx"])
        self.assertEqual(tx.find_unclosed_journals(self.lay), [])


class LockAndJournalTests(TmpCase):
    def test_failed_lock_write_leaves_no_lock(self):
        root = self.d / "card"
        make_card(root)
        lay = detect_layout(root, library_base=self.d / "lib")
        lay.library_dir.mkdir(parents=True, exist_ok=True)
        lock_cm = tx._writer_lock
        with mock.patch.object(tx.os, "fsync",
                               side_effect=OSError(28, "full")):
            with self.assertRaises(OSError):
                with lock_cm(lay):
                    pass
        leftovers = [p.name for p in lay.library_dir.iterdir()
                     if "lock" in p.name.lower()]
        self.assertEqual(leftovers, [])

    def test_error_text_has_no_personal_path(self):
        exc = PermissionError(13, "Permission denied",
                              r"C:\Users\someone\Documents\Encore Studio\x.adx")
        text = tx._error_text(exc)
        self.assertNotIn("someone", text)
        self.assertIn("x.adx", text)
        self.assertIn("Permission denied", text)


class SettingsReplaceTests(TmpCase):
    def test_brief_sharing_violation_is_retried(self):
        target = self.d / "settings.json"
        real = os.replace
        calls = {"n": 0}

        def flaky(a, b):
            calls["n"] += 1
            if calls["n"] < 3:
                raise PermissionError(13, "in use")
            return real(a, b)

        with mock.patch("os.replace", side_effect=flaky), \
                mock.patch.object(settings.time, "sleep"):
            settings.save_settings({"tools": {}}, target)
        self.assertEqual(json.loads(target.read_text()), {"tools": {}})


if __name__ == "__main__":
    unittest.main()
