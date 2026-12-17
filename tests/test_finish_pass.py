"""Finish-pass additions, Dec 17, 2026: the PNG safety cap (Studio's
own limit, not a game fact) and the user-picked FFmpeg file (supply
call: v1 bundles no FFmpeg; PATH or a file the user picks, verified by
its -version answer before use). Synthetic fixtures only."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from encore_studio import (MAX_PNG_SIDE, Refusal, clear_ffmpeg_path,
                           ffmpeg_status, inspect_png, set_ffmpeg_path)
from helpers import png_bytes


class PngCapTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_over_side_cap_refused_by_name(self):
        p = self.root / "huge.png"
        p.write_bytes(png_bytes(width=MAX_PNG_SIDE + 1, height=8))
        result = inspect_png(p)
        self.assertFalse(result.ok)
        self.assertIn("4096", result.reason)
        self.assertIn("Studio's", result.reason)

    def test_at_cap_still_checked_normally(self):
        p = self.root / "edge.png"
        p.write_bytes(png_bytes(width=MAX_PNG_SIDE, height=8))
        self.assertTrue(inspect_png(p).ok)

    def test_over_byte_cap_refused_before_reading(self):
        p = self.root / "fat.png"
        p.write_bytes(png_bytes())
        with open(p, "ab") as f:
            f.truncate(16 * 1024 * 1024 + 1)
        result = inspect_png(p)
        self.assertFalse(result.ok)
        self.assertIn("16 MB", result.reason)

    def test_over_side_height_refused(self):
        p = self.root / "tall.png"
        p.write_bytes(png_bytes(width=8, height=MAX_PNG_SIDE + 1))
        result = inspect_png(p)
        self.assertFalse(result.ok)
        self.assertIn("4096", result.reason)

    def test_side_cap_bites_before_the_rest_is_walked(self):
        # Over-cap IHDR followed by garbage: the refusal must be the
        # side cap, not a truncation or CRC complaint about later
        # chunks, which proves the check runs on the first chunk.
        p = self.root / "early.png"
        p.write_bytes(png_bytes(width=MAX_PNG_SIDE + 1, height=8)[:40]
                      + b"\xff" * 64)
        result = inspect_png(p)
        self.assertFalse(result.ok)
        self.assertIn("4096", result.reason)

    def test_at_byte_cap_boundary_not_a_size_refusal(self):
        # A sparse file exactly at the byte cap is not refused for
        # size; whatever else it fails as, the reason is not the cap.
        from encore_studio.graffiti import MAX_PNG_BYTES
        p = self.root / "edgebytes.png"
        with open(p, "wb") as fh:
            fh.truncate(MAX_PNG_BYTES)
        result = inspect_png(p)
        self.assertFalse(result.ok)
        self.assertNotIn("16 MB", result.reason)


@unittest.skipIf(os.name == "nt", "fake ffmpeg is a POSIX shell script")
class FfmpegPickTests(unittest.TestCase):
    def setUp(self):
        clear_ffmpeg_path()
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        clear_ffmpeg_path()
        self.td.cleanup()

    def _fake(self, name="ffmpeg", body="ffmpeg version 7.1-test"):
        p = self.root / name
        p.write_text(f"#!/bin/sh\necho '{body}'\n")
        p.chmod(0o755)
        return p

    def test_pick_verified_and_used(self):
        status = set_ffmpeg_path(self._fake())
        self.assertTrue(status.available)
        self.assertIn("you picked", status.detail)
        self.assertEqual(ffmpeg_status().path, str(self.root / "ffmpeg"))

    def test_pick_wrong_name_refused_and_not_kept(self):
        with self.assertRaises(Refusal):
            set_ffmpeg_path(self._fake(name="notffmpeg"))
        self.assertNotIn("you picked", ffmpeg_status().detail)

    def test_pick_that_does_not_answer_like_ffmpeg_refused(self):
        with self.assertRaises(Refusal):
            set_ffmpeg_path(self._fake(body="hello there"))
        self.assertFalse(ffmpeg_status().available
                         and "picked" in ffmpeg_status().detail)

    def test_missing_pick_refused(self):
        with self.assertRaises(Refusal):
            set_ffmpeg_path(self.root / "ffmpeg")

    def test_pick_that_disappears_is_dropped(self):
        from encore_studio import ffmpeg_override, find_ffmpeg
        fake = self._fake()
        set_ffmpeg_path(fake)
        self.assertEqual(find_ffmpeg(), str(fake))
        fake.unlink()
        self.assertNotEqual(find_ffmpeg(), str(fake))
        self.assertIsNone(ffmpeg_override())

    def test_failed_repick_keeps_the_earlier_pick(self):
        from encore_studio import ffmpeg_override
        fake = self._fake()
        set_ffmpeg_path(fake)
        with self.assertRaises(Refusal):
            set_ffmpeg_path(self._fake(name="notffmpeg"))
        self.assertEqual(ffmpeg_override(), fake)


if __name__ == "__main__":
    unittest.main()
