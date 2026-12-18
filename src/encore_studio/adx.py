"""Strict ADX verification for custom tracks, and loop headers.

What this proves: the file has a real ADX header in the converter profile
(44100 Hz, stereo, standard encoding 3, version 3, unencrypted, nonzero
samples, 18 byte blocks of 4 bit samples), the header fits inside the
file, and the file is at least as large as the declared sample count
needs, without a large unexplained tail.

Loops: JSRF Encore's own custom_tracks README says loops come from the
file itself. Studio reads and writes the standard CRI ADX version 3 loop
fields (the layout public decoders such as vgmstream and VGAudio read):
0x14 alignment samples, 0x16 and 0x18 loop flag, 0x1C loop start sample,
0x20 loop start byte, 0x24 loop end sample, 0x28 loop end byte. A loop
Studio writes reuses FFmpeg's ADX frames unchanged and only grows the
header, so the audio is the same audio the no-loop mode makes.

What this does not prove: that the audio sounds right, that a loop is
musical, or that the game will accept a very long file. Looping has not
been played on a Switch by Studio's makers yet, and the app says so.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from pathlib import Path

from .common import name_problem

RATE = 44100
CHANNELS = 2
ENCODING_STANDARD = 3
VERSION = 3
BLOCK_SIZE = 18
BITS_PER_SAMPLE = 4
SAMPLES_PER_BLOCK = 32
ENCRYPTION_FLAG = 0x08
MAX_NAME_BYTES = 95
MAX_ACTIVE_TRACKS = 64
# Trailing allowance past the declared audio: an end block (18 bytes in
# synthetic FFmpeg output) plus alignment padding. Public encoder notes
# in the records mention 0x800 alignment in some cases, so 4096 bytes
# covers that with room while still catching a header glued to garbage.
MAX_TRAILING_BYTES = 4096

NO_LOOP_WARNING = (
    "This track has no loop points. It will play once, then the game "
    "will go silent until it changes music or you pick something else."
)


@dataclass(frozen=True)
class AdxInfo:
    path: Path
    size: int
    header_size: int
    encoding: int
    block_size: int
    bits_per_sample: int
    channels: int
    sample_rate: int
    samples: int
    version: int
    flags: int
    expected_audio_bytes: int
    trailing_bytes: int
    loop: "LoopInfo | None" = None

    @property
    def duration_seconds(self) -> float:
        return self.samples / self.sample_rate if self.sample_rate else 0.0


@dataclass(frozen=True)
class AdxResult:
    ok: bool
    reason: str
    info: AdxInfo | None = None


def track_name_problem(name: str) -> str | None:
    """Plain reason a leaf name would not work in custom_tracks, or None."""
    return name_problem(name, suffix=".adx", max_bytes=MAX_NAME_BYTES,
                        flat_reason="tracks go in the folder flat, with no subfolders")


def is_adx_leaf(name: str) -> bool:
    return len(name) > 4 and name.lower().endswith(".adx")


def verify_adx(path: str | Path) -> AdxResult:
    p = Path(path)
    try:
        size = p.stat().st_size
        with open(p, "rb") as fh:
            head = fh.read(64)
    except OSError as exc:
        return AdxResult(False, f"cannot read the file ({exc.strerror or exc})")
    if size < 64 or len(head) < 32:
        return AdxResult(False, "too small to be a real ADX track")
    if head[:2] != b"\x80\x00":
        return AdxResult(
            False,
            "not an ADX file (missing ADX header). A renamed MP3 or WAV "
            "will not play; convert it first",
        )
    header_size = struct.unpack(">H", head[2:4])[0] + 4
    encoding, block_size, bits, channels = head[4], head[5], head[6], head[7]
    rate, samples = struct.unpack(">II", head[8:16])
    version, flags = head[18], head[19]

    if header_size < 32:
        return AdxResult(False, f"the ADX header size ({header_size} bytes) is not believable")
    if header_size >= size:
        return AdxResult(False, "the ADX header claims the whole file, with no audio after it")
    if encoding != ENCODING_STANDARD:
        return AdxResult(False, f"ADX encoding {encoding}; Encore Studio only stages standard encoding (3)")
    if block_size != BLOCK_SIZE or bits != BITS_PER_SAMPLE:
        return AdxResult(
            False,
            f"unusual ADX blocks ({block_size} bytes, {bits} bits per sample); "
            "the expected shape is 18 byte blocks of 4 bit samples",
        )
    if channels != CHANNELS:
        word = "mono" if channels == 1 else f"{channels} channels"
        return AdxResult(False, f"{word}; Encore tracks should be stereo")
    if rate != RATE:
        return AdxResult(False, f"sample rate {rate} Hz; Encore tracks should be {RATE} Hz")
    if samples == 0:
        return AdxResult(False, "the header says zero samples, so there is no track here")
    if version != VERSION:
        return AdxResult(False, f"ADX header version {version}; the converter profile is version 3")
    if flags & ENCRYPTION_FLAG:
        return AdxResult(False, "this ADX is marked encrypted; Encore needs unencrypted tracks")

    expected = math.ceil(samples / SAMPLES_PER_BLOCK) * BLOCK_SIZE * channels
    audio_bytes = size - header_size
    if audio_bytes < expected:
        return AdxResult(
            False,
            f"the file looks cut off: the header promises {samples} samples "
            f"({expected} bytes of audio) but only {audio_bytes} bytes follow it",
        )
    trailing = audio_bytes - expected
    if trailing > MAX_TRAILING_BYTES:
        return AdxResult(
            False,
            f"the file is {trailing} bytes longer than its header explains, "
            "so the header and the audio do not belong together",
        )
    loop = None
    try:
        with open(p, "rb") as fh:
            loop = _parse_loop(fh.read(header_size), samples, header_size,
                               channels)
    except (OSError, ValueError) as exc:
        return AdxResult(False, f"the loop fields do not add up ({exc})")
    info = AdxInfo(
        path=p, size=size, header_size=header_size, encoding=encoding,
        block_size=block_size, bits_per_sample=bits, channels=channels,
        sample_rate=rate, samples=samples, version=version, flags=flags,
        expected_audio_bytes=expected, trailing_bytes=trailing, loop=loop,
    )
    looped = ("loops " + loop.describe(rate) if loop
              else "plays once, no loop points")
    return AdxResult(
        True,
        f"real ADX, {info.duration_seconds:.1f} seconds, 44100 Hz stereo, "
        f"unencrypted, size matches its header, {looped}",
        info,
    )


def is_listable_adx(path: str | Path, name: str | None = None) -> bool:
    """Encore's own listing gates, looser than Studio's strict profile.

    Only these files consume one of the 64 slots: an .adx suffix
    (case-insensitive, something before it), at most 95 bytes of name
    including .adx, a file that opens, at least 64 bytes, signature
    0x8000, encoding 3 or 4, version 3 or 4, 1 or 2 channels,
    8000 to 96000 Hz, and nonzero samples. A mono or 48 kHz file is
    listable here and still fails verify_adx; counting and health are
    separate questions. Read errors are not listable, matching a scan
    that skips what it cannot open.
    """
    p = Path(path)
    leaf = p.name if name is None else name
    if not is_adx_leaf(leaf):
        return False
    if len(leaf.encode("utf-8")) > MAX_NAME_BYTES:
        return False
    try:
        size = p.stat().st_size
        with open(p, "rb") as fh:
            head = fh.read(32)
    except OSError:
        return False
    if size < 64 or len(head) < 32 or head[:2] != b"\x80\x00":
        return False
    rate, samples = struct.unpack(">II", head[8:16])
    return (head[4] in (3, 4) and head[18] in (3, 4)
            and head[7] in (1, 2) and 8000 <= rate <= 96000
            and samples != 0)


# ------------------------------------------------------------------ loops
LOOP_FIELDS_END = 0x2C
COPYRIGHT = b"(c)CRI"
LOOP_BYTE_ALIGN = 0x800  # CRI's usual alignment for the loop start byte


@dataclass(frozen=True)
class LoopInfo:
    start_sample: int
    end_sample: int
    start_byte: int
    end_byte: int

    def describe(self, rate: int = RATE) -> str:
        if self.start_sample == 0:
            return "the whole track"
        return (f"from {self.start_sample / rate:.2f} s to "
                f"{self.end_sample / rate:.2f} s")


def _frame_bytes(channels: int) -> int:
    return BLOCK_SIZE * channels


def _parse_loop(head: bytes, samples: int, header_size: int,
                channels: int) -> LoopInfo | None:
    """The v3 loop fields, checked against the file's own shape."""
    if len(head) < LOOP_FIELDS_END or header_size < LOOP_FIELDS_END + len(COPYRIGHT):
        return None
    flag16 = struct.unpack(">H", head[0x16:0x18])[0]
    flag32 = struct.unpack(">I", head[0x18:0x1C])[0]
    if not flag16 and not flag32:
        return None
    s0, b0, s1, b1 = struct.unpack(">IIII", head[0x1C:0x2C])
    frame = _frame_bytes(channels)
    if not (0 <= s0 < s1 <= samples):
        raise ValueError("loop start and end samples are out of order or past the end")
    if s0 % SAMPLES_PER_BLOCK:
        raise ValueError("loop start is not on a 32-sample frame")
    if b0 != header_size + (s0 // SAMPLES_PER_BLOCK) * frame:
        raise ValueError("loop start byte does not match the loop start sample")
    if b1 != header_size + math.ceil(s1 / SAMPLES_PER_BLOCK) * frame:
        raise ValueError("loop end byte does not match the loop end sample")
    return LoopInfo(s0, s1, b0, b1)


def read_loop(path: str | Path) -> LoopInfo | None:
    result = verify_adx(path)
    if not result.ok:
        raise ValueError(result.reason)
    return result.info.loop


def with_loop(data: bytes, start_sample: int = 0,
              end_sample: int | None = None) -> bytes:
    """Return the same ADX audio with a version 3 loop header.

    The frames are copied byte for byte; only the header grows, so the
    loop start byte lands on a 2048-byte boundary as CRI's own tools
    lay it out. start_sample is rounded down to a 32-sample frame and
    end_sample defaults to the end of the track.
    """
    if len(data) < 32 or data[:2] != b"\x80\x00":
        raise ValueError("not an ADX file")
    old_header = struct.unpack(">H", data[2:4])[0] + 4
    channels = data[7]
    samples = struct.unpack(">I", data[12:16])[0]
    if data[4] != ENCODING_STANDARD or data[5] != BLOCK_SIZE or data[18] != VERSION:
        raise ValueError("only standard version 3 ADX can take a loop here")
    if data[19] & ENCRYPTION_FLAG:
        raise ValueError("an encrypted ADX cannot take a loop here")
    end = samples if end_sample is None else int(end_sample)
    start = (max(int(start_sample), 0) // SAMPLES_PER_BLOCK) * SAMPLES_PER_BLOCK
    if not 0 <= start < end <= samples:
        raise ValueError("the loop must start before it ends, inside the track")
    if end - start < SAMPLES_PER_BLOCK * 4:
        raise ValueError("the loop is too short to be useful")
    frame = _frame_bytes(channels)
    start_frames = start // SAMPLES_PER_BLOCK
    minimum = LOOP_FIELDS_END + len(COPYRIGHT)
    header = (-(start_frames * frame)) % LOOP_BYTE_ALIGN
    while header < minimum:
        header += LOOP_BYTE_ALIGN
    start_byte = header + start_frames * frame
    end_byte = header + math.ceil(end / SAMPLES_PER_BLOCK) * frame
    head = bytearray(header)
    head[0:0x14] = data[0:0x14]
    struct.pack_into(">H", head, 2, header - 4)
    struct.pack_into(">HHIIIII", head, 0x14, 0, 1, 1, start, start_byte,
                     end, end_byte)
    head[header - len(COPYRIGHT):header] = COPYRIGHT
    return bytes(head) + data[old_header:]
