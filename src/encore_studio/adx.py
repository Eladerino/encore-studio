"""Strict ADX verification for custom tracks.

What this proves: the file has a real ADX header in the converter profile
(44100 Hz, stereo, standard encoding 3, version 3, unencrypted, nonzero
samples, 18 byte blocks of 4 bit samples), the header fits inside the
file, and the file is at least as large as the declared sample count
needs, without a large unexplained tail.

What this does not prove: that the audio sounds right, that loop points
(if any) are musical or even well formed, that the game will accept a
very long file, or that the sample data was encoded well. Loop fields
are deliberately not interpreted here; the records do not establish a
verified loop header layout for this tool, and guessing one would be
worse than saying so. A looping file made by a proper encoder should
still pass the profile and size checks, because the size tolerance
allows an end block and alignment padding.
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
    info = AdxInfo(
        path=p, size=size, header_size=header_size, encoding=encoding,
        block_size=block_size, bits_per_sample=bits, channels=channels,
        sample_rate=rate, samples=samples, version=version, flags=flags,
        expected_audio_bytes=expected, trailing_bytes=trailing,
    )
    return AdxResult(
        True,
        f"real ADX, {info.duration_seconds:.1f} seconds, 44100 Hz stereo, "
        "unencrypted, size matches its header",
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
