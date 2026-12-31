"""Mod packs for Encore's mods folder: graffiti and song packs, and putting
packs on the card and taking them off with backups and undo. Synthetic
folders, generated art and tones only; no game data. The stock names are
empty placeholder files made here."""
import struct
import tempfile
import unittest
import zlib
from unittest import mock
from pathlib import Path

from helpers import has_ffmpeg, make_card, tone_wav, tree_snapshot
from encore_studio import Refusal, apply_plan, detect_layout, undo_last
from encore_studio import mods
from encore_studio.adx import read_loop, verify_adx


def png(width, height, pixels, *, color_type=6, bit_depth=8, filters=(0,),
        plte=b"", trns=None):
    """A real PNG from rows of raw samples, each row run through one of
    the given filters in turn, so the decoder's unfiltering is tested."""
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
    bpp = max(1, channels * bit_depth // 8)
    stride = (width * channels * bit_depth + 7) // 8
    raw = bytearray()
    prev = bytes(stride)
    for y, row in enumerate(pixels):
        row = bytes(row)
        assert len(row) == stride
        kind = filters[y % len(filters)]
        out = bytearray()
        for i, v in enumerate(row):
            a = row[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if kind == 0:
                pred = 0
            elif kind == 1:
                pred = a
            elif kind == 2:
                pred = b
            elif kind == 3:
                pred = (a + b) >> 1
            else:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
            out.append((v - pred) & 255)
        raw += bytes([kind]) + out
        prev = row

    def chunk(kind, body):
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(
        ">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0))
    if plte:
        data += chunk(b"PLTE", plte)
    if trns is not None:
        data += chunk(b"tRNS", trns)
    return data + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b"")


def art(width, height):
    """A tag-like test picture: a coloured disc on a clear background."""
    rows = []
    for y in range(height):
        row = bytearray()
        for x in range(width):
            inside = (x - width / 2) ** 2 + (y - height / 2) ** 2 < (min(width, height) / 2.5) ** 2
            row += bytes((255, 40 + (x * 200 // width), 90, 255 if inside else 0))
        rows.append(row)
    return rows


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.base = Path(self.td.name)
        self.root = self.base / "card"
        self.library = self.base / "Documents" / "Encore Studio"
        self.encore = make_card(self.root)
        (self.encore / "mods").mkdir()
        tex = self.encore / "game" / "Media" / "Mark" / "TEX"
        tex.mkdir(parents=True)
        # Zero-filled placeholders at the documented one-byte-a-pixel
        # size, so the stock size check has something to agree with.
        for name, size in (("grf_0_1.prs", 128 * 128), ("grf_0_1.grf", 0),
                           ("grf_2_3.prs", 384 * 256), ("grf_4_10.prs", 1024 * 256),
                           ("sai_01_2.prs", 128 * 128), ("notes.txt", 0)):
            (tex / name).write_bytes(bytes(size))
        bgm = self.encore / "game" / "Media" / "Z_ADX" / "BGM"
        bgm.mkdir(parents=True)
        for name in ("concept.adx", "Funky.ADX", "readme.txt"):
            (bgm / name).write_bytes(b"")
        self.layout = detect_layout(self.root, library_base=self.library)
        self.art = self.base / "tag.png"
        self.art.write_bytes(png(128, 128, art(128, 128), filters=(0, 1, 2, 3, 4)))

    def tearDown(self):
        self.td.cleanup()


class StockNamesTests(Base):
    def test_slots_and_songs_come_from_names_only(self):
        slots = mods.stock_graffiti(self.layout)
        self.assertEqual([s.stem for s in slots],
                         ["grf_0_1", "sai_01_2", "grf_2_3", "grf_4_10"])
        self.assertEqual(slots[2].canvas, (384, 256))
        self.assertEqual(slots[3].canvas, (1024, 256))
        self.assertEqual(mods.stock_songs(self.layout), ("concept", "Funky"))

    def test_stock_sizes_come_from_the_listing(self):
        slots = {s.stem: s for s in mods.stock_graffiti(self.layout)}
        self.assertEqual(slots["grf_2_3"].stock_bytes, 384 * 256)
        self.assertTrue(all(s.size_matches for s in slots.values()))

    def test_no_game_means_no_names(self):
        import shutil
        shutil.rmtree(self.encore / "game" / "Media")
        self.assertEqual(mods.stock_graffiti(self.layout), ())
        self.assertEqual(mods.stock_songs(self.layout), ())


class PngDecodeTests(Base):
    def test_every_filter_round_trips(self):
        w, h, rgba = mods.decode_png(self.art)
        self.assertEqual((w, h), (128, 128))
        want = b"".join(bytes(r) for r in art(128, 128))
        self.assertEqual(rgba, want)

    def test_palette_grey_and_sixteen_bit(self):
        p = self.base / "pal.png"
        p.write_bytes(png(4, 1, [bytes([0b00011011])], color_type=3, bit_depth=2,
                          plte=bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 9, 9, 9]),
                          trns=bytes([0, 255])))
        self.assertEqual(mods.decode_png(p)[2],
                         bytes([255, 0, 0, 0, 0, 255, 0, 255, 0, 0, 255, 255, 9, 9, 9, 255]))
        g = self.base / "grey.png"
        g.write_bytes(png(2, 1, [bytes([0x12, 0x34, 0xAB, 0xCD])], color_type=0, bit_depth=16))
        self.assertEqual(mods.decode_png(g)[2], bytes([0x12] * 3 + [255] + [0xAB] * 3 + [255]))

    def test_interlaced_is_refused_by_name(self):
        data = bytearray(png(4, 4, art(4, 4)))
        data[28] = 1  # interlace byte in IHDR
        crc = zlib.crc32(bytes(data[12:29])) & 0xFFFFFFFF
        data[29:33] = struct.pack(">I", crc)
        p = self.base / "lace.png"
        p.write_bytes(bytes(data))
        with self.assertRaises(Refusal) as cm:
            mods.decode_png(p)
        self.assertIn("interlaced", str(cm.exception))


class EncodeTests(unittest.TestCase):
    def test_dxt3_round_trip_is_close_and_alpha_exact_in_steps(self):
        rgba = b"".join(bytes(r) for r in art(16, 8))
        data = mods.encode_dxt3(16, 8, rgba)
        self.assertEqual(len(data), 16 * 8)  # DXT3 is one byte a pixel
        back = mods.decode_dxt3(16, 8, data)
        for i in range(0, len(rgba), 4):
            self.assertEqual(back[i + 3], (rgba[i + 3] * 15 + 127) // 255 * 17)
            if rgba[i + 3]:
                for k in range(3):
                    self.assertLess(abs(back[i + k] - rgba[i + k]), 40)

    def test_colour_blocks_are_four_colour(self):
        rgba = b"".join(bytes(r) for r in art(32, 32))
        data = mods.encode_dxt3(32, 32, rgba)
        for pos in range(0, len(data), 16):
            c0, c1 = struct.unpack("<HH", data[pos + 8:pos + 12])
            self.assertTrue(c0 > c1 or c0 == c1 == 0)

    def test_tga_header_and_bottom_row_first(self):
        rgba = bytes([1, 2, 3, 4]) * 2 + bytes([5, 6, 7, 8]) * 2
        tga = mods.encode_tga(2, 2, rgba)
        self.assertEqual(struct.unpack("<HH", tga[12:16]), (2, 2))
        self.assertEqual(tga[2], 2)
        self.assertEqual(tga[16:18], bytes([32, 8]))
        self.assertEqual(tga[18:22], bytes([7, 6, 5, 8]))  # bottom row, BGRA

    def test_fit_keeps_shape_and_clears_the_rest(self):
        rgba = bytes([200, 100, 50, 255]) * (64 * 32)
        out = mods.fit_to_canvas(64, 32, rgba, 128, 128)
        self.assertEqual(len(out), 128 * 128 * 4)
        top_left = out[0:4]
        middle = out[(64 * 128 + 64) * 4:(64 * 128 + 64) * 4 + 4]
        self.assertEqual(top_left[3], 0)
        self.assertEqual(tuple(middle), (200, 100, 50, 255))


class GraffitiPackTests(Base):
    def test_make_graffiti_writes_the_pair_in_the_library_only(self):
        before = tree_snapshot(self.root)
        slot = mods.stock_graffiti(self.layout)[0]
        result = mods.make_graffiti(self.layout, self.art, slot)
        self.assertEqual(tree_snapshot(self.root), before)  # card untouched
        self.assertEqual(result.texture, self.library / "mods" / "My graffiti"
                         / "Media" / "Mark" / "TEX" / "grf_0_1.prs")
        self.assertEqual(result.texture.stat().st_size, 128 * 128)
        self.assertEqual(result.preview.read_bytes()[12:16], struct.pack("<HH", 128, 128))
        self.assertFalse(result.fitted)
        with self.assertRaises(Refusal):
            mods.make_graffiti(self.layout, self.art, slot)
        mods.make_graffiti(self.layout, self.art, slot, overwrite=True)

    def _pack_tex(self):
        return self.library / "mods" / "My graffiti" / "Media" / "Mark" / "TEX"

    def _leftovers(self):
        tex = self._pack_tex()
        return sorted(p.name for p in tex.iterdir()
                      if p.name.startswith(".encore-studio-")) \
            if tex.is_dir() else []

    def test_a_failed_preview_leaves_no_half_pair(self):
        # Row 1879 d: the .prs was written before the .grf was made.
        slot = mods.stock_graffiti(self.layout)[0]
        with mock.patch.object(mods, "encode_tga",
                               side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                mods.make_graffiti(self.layout, self.art, slot)
        tex = self._pack_tex()
        self.assertFalse((tex / "grf_0_1.prs").exists())
        self.assertFalse((tex / "grf_0_1.grf").exists())
        self.assertEqual(self._leftovers(), [])

    def test_a_failed_second_commit_takes_the_first_back(self):
        slot = mods.stock_graffiti(self.layout)[0]
        real = mods._commit_one
        calls = []

        def flaky(scratch, path, overwrite):
            calls.append(path.name)
            if len(calls) == 2:
                raise OSError("card pulled")
            real(scratch, path, overwrite)

        with mock.patch.object(mods, "_commit_one", flaky):
            with self.assertRaises(OSError):
                mods.make_graffiti(self.layout, self.art, slot)
        tex = self._pack_tex()
        self.assertEqual(calls, ["grf_0_1.prs", "grf_0_1.grf"])
        self.assertFalse((tex / "grf_0_1.prs").exists())
        self.assertFalse((tex / "grf_0_1.grf").exists())
        self.assertEqual(self._leftovers(), [])

    def test_a_failed_replace_puts_the_old_pair_back(self):
        slot = mods.stock_graffiti(self.layout)[0]
        first = mods.make_graffiti(self.layout, self.art, slot)
        old = (first.texture.read_bytes(), first.preview.read_bytes())
        other = self.base / "other.png"
        other.write_bytes(png(64, 64, art(64, 64)))
        real = mods._commit_one
        calls = []

        def flaky(scratch, path, overwrite):
            calls.append(path.name)
            if len(calls) == 2:
                raise OSError("card pulled")
            real(scratch, path, overwrite)

        with mock.patch.object(mods, "_commit_one", flaky):
            with self.assertRaises(OSError):
                mods.make_graffiti(self.layout, other, slot, overwrite=True)
        self.assertEqual((first.texture.read_bytes(),
                          first.preview.read_bytes()), old)
        self.assertEqual(self._leftovers(), [])
        # And a replace that works changes both.
        second = mods.make_graffiti(self.layout, other, slot, overwrite=True)
        self.assertNotEqual(second.preview.read_bytes(), old[1])
        self.assertEqual(self._leftovers(), [])

    def test_a_failed_copy_without_hard_links_leaves_no_partial_file(self):
        # Sudo's review of the pair fix: where hard links are refused,
        # a copy failing half way left a truncated .grf behind.
        slot = mods.stock_graffiti(self.layout)[0]
        real_open = open

        class HalfWriter:
            def __init__(self, fh):
                self.fh = fh

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.fh.close()
                return False

            def write(self, data):
                self.fh.write(data[:len(data) // 2])
                self.fh.flush()
                raise OSError("card pulled")

            def flush(self):
                self.fh.flush()

            def fileno(self):
                return self.fh.fileno()

        def fake_open(path, mode="r", *a, **k):
            fh = real_open(path, mode, *a, **k)
            if mode == "xb" and str(path).endswith(".grf"):
                return HalfWriter(fh)
            return fh

        with mock.patch.object(mods.os, "link",
                               side_effect=PermissionError("no links")), \
                mock.patch("builtins.open", fake_open):
            with self.assertRaises(OSError):
                mods.make_graffiti(self.layout, self.art, slot)
        tex = self._pack_tex()
        self.assertFalse((tex / "grf_0_1.prs").exists())
        self.assertFalse((tex / "grf_0_1.grf").exists())
        self.assertEqual(self._leftovers(), [])

    def test_other_sizes_are_fitted_and_said(self):
        slot = [s for s in mods.stock_graffiti(self.layout) if s.size == 2][0]
        result = mods.make_graffiti(self.layout, self.art, slot)
        self.assertTrue(result.fitted)
        self.assertEqual(result.texture.stat().st_size, 384 * 256)
        self.assertIn("scaled it to fit", result.notes[0])

    def test_a_slot_whose_stock_size_differs_is_refused(self):
        tex = self.encore / "game" / "Media" / "Mark" / "TEX"
        (tex / "grf_2_3.prs").write_bytes(bytes(1000))
        slot = [s for s in mods.stock_graffiti(self.layout) if s.stem == "grf_2_3"][0]
        self.assertFalse(slot.size_matches)
        with self.assertRaises(Refusal) as caught:
            mods.make_graffiti(self.layout, self.art, slot)
        self.assertEqual(caught.exception.code, "canvas_mismatch")
        self.assertFalse((self.library / "mods").exists())

    def test_art_from_the_game_or_saves_is_not_read(self):
        inside = self.encore / "game" / "Media" / "x.png"
        inside.write_bytes(self.art.read_bytes())
        with self.assertRaises(Refusal):
            mods.make_graffiti(self.layout, inside, mods.stock_graffiti(self.layout)[0])

    def test_bad_pack_names_are_refused(self):
        slot = mods.stock_graffiti(self.layout)[0]
        for name in ("", ".hidden", "a/b", "con"):
            with self.assertRaises(Refusal):
                mods.make_graffiti(self.layout, self.art, slot, pack=name)


class CardTests(Base):
    def make_pack(self):
        slot = mods.stock_graffiti(self.layout)[0]
        mods.make_graffiti(self.layout, self.art, slot)

    def test_pack_on_card_undo_and_off(self):
        self.make_pack()
        packs = mods.list_packs(self.layout)
        self.assertEqual([(p.name, p.state) for p in packs], [("My graffiti", "off")])
        plan = mods.plan_pack_on_card(self.layout, "my GRAFFITI",
                                      card_free_bytes=10**9, library_free_bytes=10**9)
        self.assertTrue(plan.ok, plan.refusals)
        self.assertEqual([o.kind for o in plan.operations], ["add", "add"])
        self.assertTrue(any("next time Encore starts" in w for w in plan.warnings))
        apply_plan(self.layout, plan, card_free_bytes=10**9, library_free_bytes=10**9)
        on = self.encore / "mods" / "My graffiti" / "Media" / "Mark" / "TEX" / "grf_0_1.prs"
        self.assertEqual(on.read_bytes(), (self.library / "mods" / "My graffiti"
                                           / "Media/Mark/TEX/grf_0_1.prs").read_bytes())
        self.assertEqual(mods.list_packs(self.layout)[0].state, "on")
        # Nothing to do the second time.
        again = mods.plan_pack_on_card(self.layout, "My graffiti",
                                       card_free_bytes=10**9, library_free_bytes=10**9)
        self.assertEqual(again.operations, [])
        undo_last(self.layout, card_free_bytes=10**9, library_free_bytes=10**9)
        self.assertFalse(on.exists())
        apply_plan(self.layout, mods.plan_pack_on_card(
            self.layout, "My graffiti", card_free_bytes=10**9, library_free_bytes=10**9),
            card_free_bytes=10**9, library_free_bytes=10**9)
        off = mods.plan_pack_off_card(self.layout, "My graffiti",
                                      card_free_bytes=10**9, library_free_bytes=10**9)
        self.assertEqual([o.kind for o in off.operations], ["remove", "remove"])
        apply_plan(self.layout, off, card_free_bytes=10**9, library_free_bytes=10**9)
        self.assertFalse(on.exists())
        self.assertEqual(mods.list_packs(self.layout)[0].state, "off")
        undo_last(self.layout, card_free_bytes=10**9, library_free_bytes=10**9)
        self.assertTrue(on.exists())

    def test_changed_pack_replaces_with_a_backup(self):
        self.make_pack()
        apply_plan(self.layout, mods.plan_pack_on_card(
            self.layout, "My graffiti", card_free_bytes=10**9, library_free_bytes=10**9),
            card_free_bytes=10**9, library_free_bytes=10**9)
        other = self.base / "other.png"
        other.write_bytes(png(128, 128, art(128, 128)[::-1]))
        mods.make_graffiti(self.layout, other, mods.stock_graffiti(self.layout)[0],
                           overwrite=True)
        self.assertEqual(mods.list_packs(self.layout)[0].state, "changed")
        plan = mods.plan_pack_on_card(self.layout, "My graffiti",
                                      card_free_bytes=10**9, library_free_bytes=10**9)
        self.assertEqual(sorted(o.kind for o in plan.operations), ["replace", "replace"])

    def test_extra_files_on_the_card_read_as_changed(self):
        self.make_pack()
        apply_plan(self.layout, mods.plan_pack_on_card(
            self.layout, "My graffiti", card_free_bytes=10**9, library_free_bytes=10**9),
            card_free_bytes=10**9, library_free_bytes=10**9)
        self.assertEqual(mods.list_packs(self.layout)[0].state, "on")
        extra = self.encore / "mods" / "My graffiti" / "Media" / "Mark" / "TEX" / "grf_2_3.prs"
        extra.write_bytes(b"left by hand")
        self.assertEqual(mods.list_packs(self.layout)[0].state, "changed")

    def test_missing_mods_folder_is_refused_not_created(self):
        self.make_pack()
        (self.encore / "mods").rmdir()
        plan = mods.plan_pack_on_card(self.layout, "My graffiti",
                                      card_free_bytes=10**9, library_free_bytes=10**9)
        self.assertFalse(plan.ok)
        self.assertTrue(any("mod support" in r for r in plan.refusals))
        self.assertFalse((self.encore / "mods").exists())

    def test_overlap_names_the_winner(self):
        self.make_pack()
        hand = self.encore / "mods" / "Zed" / "Media" / "Mark" / "TEX"
        hand.mkdir(parents=True)
        (hand / "GRF_0_1.prs").write_bytes(b"hand made")
        plan = mods.plan_pack_on_card(self.layout, "My graffiti",
                                      card_free_bytes=10**9, library_free_bytes=10**9)
        self.assertTrue(any("Encore uses Zed's" in w for w in plan.warnings), plan.warnings)
        apply_plan(self.layout, plan, card_free_bytes=10**9, library_free_bytes=10**9)
        overlaps = mods.pack_overlaps(self.layout)
        self.assertEqual(list(overlaps.values()), [("My graffiti", "Zed")])
        packs = {p.name: p.state for p in mods.list_packs(self.layout)}
        self.assertEqual(packs, {"My graffiti": "on", "Zed": "card_only"})

    def test_mods_files_do_not_count_as_tracks(self):
        """A song pack's .adx files are not custom tracks: the 64 cap and
        the custom_tracks folder check leave them alone."""
        bgm = self.library / "mods" / "My songs" / "Media" / "Z_ADX" / "BGM"
        bgm.mkdir(parents=True)
        (bgm / "concept.adx").write_bytes(b"not even real adx")
        (self.encore / "custom_tracks").rmdir()
        plan = mods.plan_pack_on_card(self.layout, "My songs",
                                      card_free_bytes=10**9, library_free_bytes=10**9)
        self.assertTrue(plan.ok, plan.refusals)
        apply_plan(self.layout, plan, card_free_bytes=10**9, library_free_bytes=10**9)
        self.assertTrue((self.encore / "mods" / "My songs" / "Media" / "Z_ADX"
                         / "BGM" / "concept.adx").is_file())

    def test_hidden_files_and_links_in_packs(self):
        self.make_pack()
        pack = self.library / "mods" / "My graffiti"
        (pack / "Media" / "._junk").write_bytes(b"mac")
        packs = mods.list_packs(self.layout)
        self.assertEqual(len(packs[0].library_files), 2)
        try:
            (pack / "Media" / "link.prs").symlink_to(self.art)
        except OSError:
            self.skipTest("no symlinks here")
        plan = mods.plan_pack_on_card(self.layout, "My graffiti",
                                      card_free_bytes=10**9, library_free_bytes=10**9)
        self.assertFalse(plan.ok)


@unittest.skipUnless(has_ffmpeg(), "FFmpeg is needed to convert a song")
class SongPackTests(Base):
    def test_song_replaces_a_stock_name_and_loops(self):
        src = tone_wav(self.base / "mine.wav", seconds=2.0)
        result = mods.make_song(self.layout, src, "Funky",
                                play_once=False)
        self.assertEqual(result.path, self.library / "mods" / "My songs" / "Media"
                         / "Z_ADX" / "BGM" / "Funky.adx")
        self.assertTrue(verify_adx(result.path).ok)
        self.assertIsNotNone(read_loop(result.path))
        with self.assertRaises(Refusal):
            mods.make_song(self.layout, src, "Funky")
        mods.make_song(self.layout, src, "funky", overwrite=True)
        self.assertEqual(sorted(p.name for p in result.path.parent.iterdir()
                                if not p.name.startswith(".")), ["Funky.adx", "Funky.txt"])
        self.assertEqual((result.path.parent / "Funky.txt").read_text(encoding="utf-8"),
                         "mine\n")

    def test_song_can_play_once_by_choice(self):
        src = tone_wav(self.base / "mine.wav", seconds=2.0)
        result = mods.make_song(self.layout, src, "concept", play_once=True)
        self.assertTrue(verify_adx(result.path).ok)
        self.assertIsNone(read_loop(result.path))
        self.assertFalse(result.looping)

    def test_song_name_file_has_title_and_artist(self):
        src = tone_wav(self.base / "late_night_tag.wav", seconds=2.0)
        result = mods.make_song(self.layout, src, "concept",
                                title="  Late Night\nTag ", artist="DJ Somebody")
        self.assertEqual(result.path.with_suffix(".txt").read_text(encoding="utf-8"),
                         "Late Night Tag\nDJ Somebody\n")


class SongNameTests(Base):
    def test_default_title_is_the_file_name(self):
        self.assertEqual(mods.default_song_title("/x/My_Song.mp3"), "My Song")

    def test_name_file_replaces_one_in_another_case(self):
        folder = self.base / "BGM"
        folder.mkdir()
        adx = folder / "concept.adx"
        adx.write_bytes(b"x")
        (folder / "CONCEPT.TXT").write_text("old\n", encoding="utf-8")
        out = mods.write_song_name(adx, "Caf\u00e9 Theme", "")
        self.assertEqual(out.name, "CONCEPT.TXT")
        self.assertEqual(out.read_text(encoding="utf-8"), "Caf\u00e9 Theme\n")
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["CONCEPT.TXT", "concept.adx"])

    def test_no_title_writes_nothing(self):
        adx = self.base / "a.adx"
        adx.write_bytes(b"x")
        self.assertIsNone(mods.write_song_name(adx, " \t ", "Artist"))
        self.assertFalse((self.base / "a.txt").exists())

    def test_clearing_the_name_removes_the_old_file(self):
        adx = self.base / "a.adx"
        adx.write_bytes(b"x")
        (self.base / "A.TXT").write_text("Old Name\n", encoding="utf-8")
        self.assertIsNone(mods.write_song_name(adx, "", ""))
        self.assertEqual([p.name for p in self.base.iterdir() if p.suffix.lower() == ".txt"], [])
        self.assertTrue(adx.is_file())

    def test_names_are_capped_in_bytes_on_a_character_boundary(self):
        title = mods.clean_song_name("\u00e9" * 200)          # two bytes each
        self.assertEqual(len(title.encode("utf-8")), mods.TITLE_MAX_BYTES)
        cut = mods.clean_song_name("a" + "\u6f22" * 60)        # three bytes each
        self.assertLessEqual(len(cut.encode("utf-8")), mods.TITLE_MAX_BYTES)
        self.assertEqual(cut, "a" + "\u6f22" * 49)
        artist = mods.clean_song_name("x" * 500, mods.ARTIST_MAX_BYTES)
        self.assertEqual(len(artist), mods.ARTIST_MAX_BYTES)
        adx = self.base / "b.adx"
        adx.write_bytes(b"x")
        out = mods.write_song_name(adx, "t" * 400, "y" * 400)
        first, second = out.read_text(encoding="utf-8").splitlines()
        self.assertEqual((len(first.encode()), len(second.encode())),
                         (mods.TITLE_MAX_BYTES, mods.ARTIST_MAX_BYTES))

    def test_tape_unshown_names_what_the_tape_cannot_draw(self):
        self.assertEqual(mods.tape_unshown("Rockin' the Mic (Remix) & More?"), "")
        self.assertEqual(mods.tape_unshown("Caf\u00e9 \u00dcber"), "")
        self.assertEqual(mods.tape_unshown("Song #1 \u2013 \u6f22\u6f22"), "#\u2013\u6f22")


if __name__ == "__main__":
    unittest.main()
