"""Save copies before every change, loop headers, and joined tracks.
Synthetic folders and generated tones only; no game data."""
import json
import struct
import tempfile
import unittest
from pathlib import Path

from helpers import has_ffmpeg, make_card, tone_adx_bytes, tone_wav
from encore_studio import (
    LoopRequest, Refusal, apply_plan, convert_track, detect_layout,
    plan_install_tracks, render_joined_track, save_backup_status, undo_last,
    verify_adx, with_loop,
)
from encore_studio import converter
from encore_studio.saves import (PUT_BACK_STEPS, check_save_copy, copy_saves,
                                 list_save_copies, save_sources)


def adx_bytes(samples=3200):
    head = bytearray(36)
    head[:2] = b"\x80\x00"
    struct.pack_into(">H", head, 2, 32)
    head[4], head[5], head[6], head[7] = 3, 18, 4, 2
    struct.pack_into(">II", head, 8, 44100, samples)
    struct.pack_into(">H", head, 16, 500)
    head[18] = 3
    frames = -(-samples // 32)
    return bytes(head) + bytes([1]) * (frames * 18 * 2)


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.base = Path(self.td.name)
        self.root = self.base / "card"
        self.library = self.base / "Documents" / "Encore Studio"
        self.encore = make_card(self.root)
        self.layout = detect_layout(self.root, library_base=self.library)

    def tearDown(self):
        self.td.cleanup()

    def add_saves(self):
        udata = self.encore / "game" / "UDATA" / "4d530004"
        udata.mkdir(parents=True)
        (udata / "save1.bin").write_bytes(b"synthetic save one" * 20)
        (udata / "TitleMeta.xbx").write_bytes(b"synthetic meta")
        title = self.encore / "save" / "TitleData"
        title.mkdir(parents=True)
        (title / "progress.dat").write_bytes(b"synthetic title save" * 4)
        user = self.encore / "save" / "UserData" / "slot0"
        user.mkdir(parents=True)
        (user / "profile.dat").write_bytes(b"synthetic user save" * 4)
        (self.encore / "save" / "Cache").mkdir()
        (self.encore / "save" / "Cache" / "scratch.bin").write_bytes(b"c" * 32)
        (self.encore / "save" / "SystemData").mkdir()
        (self.encore / "settings").write_text("scale=1\n")

    def incoming(self, name="New.adx"):
        d = self.base / "in"
        d.mkdir(exist_ok=True)
        (d / name).write_bytes(adx_bytes())
        return d / name


class SaveCopyTests(Base):
    def test_no_saves_yet_is_said_plainly_and_changes_still_go(self):
        (self.encore / "options.txt").unlink()
        self.assertEqual(save_sources(self.layout), [])
        self.assertIsNone(copy_saves(self.layout))
        self.assertEqual(save_backup_status(self.layout)["state"], "no_saves")
        plan = plan_install_tracks(self.layout, [self.incoming()])
        apply_plan(self.layout, plan)
        self.assertEqual(list_save_copies(self.layout), [])

    def test_options_alone_is_copied(self):
        # options.txt ships on every card; it is part of the save set.
        names = [rel for rel, _p in save_sources(self.layout)]
        self.assertEqual(names, ["options.txt"])
        copy = copy_saves(self.layout, "test")
        self.assertEqual(copy.files, 1)
        self.assertEqual(save_backup_status(self.layout)["state"], "ready")

    def test_copy_takes_the_whole_save_set_and_nothing_else(self):
        self.add_saves()
        self.assertEqual([rel for rel, _p in save_sources(self.layout)],
                         ["game/UDATA", "save/TitleData", "save/UserData",
                          "settings", "options.txt"])
        copy = copy_saves(self.layout, "test")
        names = sorted(p.relative_to(copy.path).as_posix()
                       for p in copy.path.rglob("*") if p.is_file())
        self.assertEqual(names, ["game/UDATA/4d530004/TitleMeta.xbx",
                                 "game/UDATA/4d530004/save1.bin",
                                 "options.txt",
                                 "save-copy.json",
                                 "save/TitleData/progress.dat",
                                 "save/UserData/slot0/profile.dat",
                                 "settings"])
        self.assertEqual(check_save_copy(copy.path), (True, "every file matches its record"))
        # Engine scratch in save/ and the game itself are not copied.
        self.assertFalse(any(n.startswith(("save/Cache", "save/SystemData"))
                             or n in ("save/save.bin", "game/default.xbe")
                             for n in names))
        self.assertEqual(save_backup_status(self.layout)["state"], "ready")

    def test_empty_save_drive_is_kept_as_a_folder(self):
        (self.encore / "save" / "UserData").mkdir()
        copy = copy_saves(self.layout, "test")
        self.assertTrue((copy.path / "save" / "UserData").is_dir())

    def test_put_back_steps_name_every_save_folder(self):
        for name in ("game/UDATA", "save/TitleData", "save/UserData",
                     "settings", "options.txt"):
            self.assertIn(name, PUT_BACK_STEPS)

    def test_every_card_change_and_undo_copies_saves_first(self):
        self.add_saves()
        plan = plan_install_tracks(self.layout, [self.incoming()])
        apply_plan(self.layout, plan)
        self.assertEqual(len(list_save_copies(self.layout)), 1)
        undo_last(self.layout)
        copies = list_save_copies(self.layout)
        self.assertEqual(len(copies), 2)
        self.assertTrue(any(c.reason.startswith("Before undo") for c in copies))

    def test_library_only_change_needs_no_save_copy(self):
        self.add_saves()
        plan = plan_install_tracks(self.layout, [self.incoming()],
                                   destination="library")
        apply_plan(self.layout, plan)
        self.assertEqual(list_save_copies(self.layout), [])

    def test_failed_copy_stops_the_change(self):
        self.add_saves()
        link = self.encore / "game" / "UDATA" / "elsewhere"
        # Planned before the link appears, so Review passed; the copy
        # at apply time still stops the change.
        plan = plan_install_tracks(self.layout, [self.incoming()])
        self.assertTrue(plan.ok, plan.refusals)
        try:
            link.symlink_to(self.base)
        except OSError:
            self.skipTest("no symlinks here")
        # Planned with the link there, Review itself refuses now.
        self.assertFalse(plan_install_tracks(
            self.layout, [self.incoming()]).ok)
        with self.assertRaises(Refusal) as cm:
            apply_plan(self.layout, plan)
        self.assertEqual(cm.exception.code, "save_link")
        self.assertFalse((self.encore / "custom_tracks" / "New.adx").exists())
        self.assertEqual(list(self.library.glob("save-copies/.partial-*")), [])

    def test_changed_copy_is_caught(self):
        self.add_saves()
        copy = copy_saves(self.layout)
        (copy.path / "settings").write_text("scale=4\n")
        ok, why = check_save_copy(copy.path)
        self.assertFalse(ok)
        self.assertIn("settings", why)
        self.assertIn("by hand", PUT_BACK_STEPS)


class LoopHeaderTests(unittest.TestCase):
    def test_loop_header_keeps_frames_and_reads_back(self):
        raw = adx_bytes(44100)
        looped = with_loop(raw, 1000, 40000)
        self.assertEqual(looped[struct.unpack(">H", looped[2:4])[0] + 4:],
                         raw[36:])
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.adx"
            p.write_bytes(looped)
            info = verify_adx(p).info
        self.assertEqual(info.loop.start_sample, 992)   # down to a frame
        self.assertEqual(info.loop.end_sample, 40000)
        self.assertEqual(info.loop.start_byte % 0x800, 0)
        self.assertEqual(looped[info.header_size - 6:info.header_size], b"(c)CRI")

    def test_bad_loops_refused(self):
        raw = adx_bytes(44100)
        for start, end in ((40000, 1000), (0, 50000), (0, 64)):
            with self.assertRaises(ValueError):
                with_loop(raw, start, end)

    def test_broken_loop_fields_fail_verify(self):
        looped = bytearray(with_loop(adx_bytes(44100)))
        struct.pack_into(">I", looped, 0x20, 12345)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.adx"
            p.write_bytes(bytes(looped))
            self.assertFalse(verify_adx(p).ok)


@unittest.skipUnless(has_ffmpeg(), "ffmpeg needed")
class ConvertAndJoinTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_convert_with_loop(self):
        wav = tone_wav(self.d / "a.wav", 440, 4.0)
        r = convert_track(wav, self.d / "lib" / "A.adx", loop=LoopRequest(1.0))
        self.assertTrue(r.looping)
        loop = verify_adx(r.path).info.loop
        self.assertEqual(loop.start_sample, (44100 // 32) * 32)

    def test_convert_without_loop_needs_the_ack(self):
        wav = tone_wav(self.d / "a.wav", 440, 2.0)
        with self.assertRaises(Refusal):
            convert_track(wav, self.d / "A.adx")
        self.assertFalse((self.d / "A.adx").exists())

    def test_loop_past_the_end_refused(self):
        wav = tone_wav(self.d / "a.wav", 440, 2.0)
        with self.assertRaises(Refusal):
            convert_track(wav, self.d / "A.adx", loop=LoopRequest(5.0))
        self.assertFalse((self.d / "A.adx").exists())

    def test_join_crossfades_and_loops(self):
        a = tone_wav(self.d / "a.wav", 440, 4.0)
        b = tone_wav(self.d / "b.wav", 660, 3.0)
        c = self.d / "c.adx"
        c.write_bytes(tone_adx_bytes(550, 3.0))
        r = render_joined_track([a, b, c], self.d / "Joined.adx", 1.0, loop=True)
        info = verify_adx(r.path).info
        self.assertTrue(r.looping)
        self.assertEqual(info.loop.start_sample, 0)
        self.assertAlmostEqual(info.duration_seconds, 8.0, delta=0.15)

    def test_join_refuses_whole_on_a_missing_song(self):
        a = tone_wav(self.d / "a.wav", 440, 3.0)
        with self.assertRaises(Refusal) as cm:
            render_joined_track([a, self.d / "gone.wav"], self.d / "J.adx")
        self.assertIn("gone.wav", str(cm.exception))
        self.assertFalse((self.d / "J.adx").exists())

    def test_join_cap(self):
        a = tone_wav(self.d / "a.wav", 440, 3.0)
        b = tone_wav(self.d / "b.wav", 660, 3.0)
        old = converter.MAX_JOINED_SECONDS
        converter.MAX_JOINED_SECONDS = 4
        try:
            with self.assertRaises(Refusal) as cm:
                render_joined_track([a, b], self.d / "J.adx", 1.0)
        finally:
            converter.MAX_JOINED_SECONDS = old
        self.assertEqual(cm.exception.code, "joined_too_long")


if __name__ == "__main__":
    unittest.main()


class EntryPointTests(unittest.TestCase):
    def test_python_m_opens_the_qt_window(self):
        from pathlib import Path
        src = (Path(__file__).resolve().parents[1] / "src" / "encore_studio"
               / "__main__.py").read_text(encoding="utf-8")
        self.assertIn("from .qt_app import main", src)
        self.assertNotIn("ui_app", src)
