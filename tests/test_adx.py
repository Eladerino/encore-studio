import struct
import tempfile
import unittest
from pathlib import Path

from helpers import has_ffmpeg, tone_adx_bytes
from encore_studio import verify_adx
from encore_studio.adx import track_name_problem


@unittest.skipUnless(has_ffmpeg(), "ffmpeg needed for synthetic ADX")
class AdxTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name)
        self.good = bytearray(tone_adx_bytes())

    def tearDown(self):
        self.td.cleanup()

    def write(self, data, name="t.adx"):
        p = self.d / name
        p.write_bytes(bytes(data))
        return p

    def test_synthetic_ffmpeg_output_passes_at_several_lengths(self):
        for seconds in (0.1, 1.0, 2.3):
            result = verify_adx(self.write(tone_adx_bytes(440, seconds), f"t{seconds}.adx"))
            self.assertTrue(result.ok, result.reason)
            self.assertEqual(result.info.sample_rate, 44100)
            self.assertEqual(result.info.channels, 2)

    def test_larger_header_with_padding_is_not_false_rejected(self):
        # A proper encoder may write a longer header than FFmpeg. Rebuild
        # the synthetic file with a 512 byte header and alignment padding.
        data = bytes(self.good)
        header, audio = bytearray(data[:36]), data[36:]
        struct.pack_into(">H", header, 2, 512 - 4)
        padded = bytes(header) + bytes(512 - 36) + audio + bytes(1024)
        result = verify_adx(self.write(padded))
        self.assertTrue(result.ok, result.reason)

    def test_strict_refusals_name_the_reason(self):
        cases = []
        def case(label, mutate, needle):
            data = bytearray(self.good)
            mutate(data)
            cases.append((label, bytes(data), needle))
        case("renamed", lambda d: d.__setitem__(slice(0, 2), b"ID"), "not an ADX")
        case("rate", lambda d: struct.pack_into(">I", d, 8, 48000), "48000")
        case("mono", lambda d: d.__setitem__(7, 1), "mono")
        case("channels", lambda d: d.__setitem__(7, 6), "6 channels")
        case("encoding", lambda d: d.__setitem__(4, 4), "encoding 4")
        case("version", lambda d: d.__setitem__(18, 4), "version 4")
        case("encrypted", lambda d: d.__setitem__(19, 0x08), "encrypted")
        case("zero", lambda d: struct.pack_into(">I", d, 12, 0), "zero samples")
        case("block", lambda d: d.__setitem__(5, 20), "unusual ADX blocks")
        for label, data, needle in cases:
            result = verify_adx(self.write(data, f"{label}.adx"))
            self.assertFalse(result.ok, label)
            self.assertIn(needle, result.reason, label)

    def test_truncation_and_glued_garbage_refused(self):
        self.assertIn("cut off", verify_adx(self.write(self.good[:5000], "a.adx")).reason)
        self.assertIn("longer than its header explains",
                      verify_adx(self.write(bytes(self.good) + bytes(100000), "b.adx")).reason)
        lying = bytearray(self.good)
        struct.pack_into(">I", lying, 12, 44100 * 60)
        self.assertFalse(verify_adx(self.write(lying, "c.adx")).ok)
        self.assertFalse(verify_adx(self.write(b"\x80\x00" + bytes(10), "d.adx")).ok)

    def test_name_rules_95_bytes_flat(self):
        self.assertIsNone(track_name_problem("a" * 91 + ".adx"))
        self.assertIn("96 bytes", track_name_problem("a" * 92 + ".adx"))
        self.assertIn("flat", track_name_problem("sub/t.adx"))
        self.assertIsNotNone(track_name_problem(".adx"))
        self.assertIsNotNone(track_name_problem("t.mp3"))
        # Bytes, not characters.
        self.assertIsNotNone(track_name_problem("é" * 50 + ".adx"))


if __name__ == "__main__":
    unittest.main()
