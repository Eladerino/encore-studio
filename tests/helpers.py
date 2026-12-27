"""Synthetic fixtures only: generated tones and hand-built headers."""
from __future__ import annotations

import hashlib
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

_TONE_CACHE: dict = {}


def tone_adx_bytes(freq: int = 440, seconds: float = 1.0) -> bytes:
    key = (freq, seconds)
    if key not in _TONE_CACHE:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "tone.adx"
            subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "lavfi", "-i",
                 f"sine=frequency={freq}:sample_rate=44100:duration={seconds}",
                 "-ac", "2", "-c:a", "adpcm_adx", str(out)],
                check=True, capture_output=True)
            _TONE_CACHE[key] = out.read_bytes()
    return _TONE_CACHE[key]


def tone_wav(path: Path, freq: int = 440, seconds: float = 2.0) -> Path:
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
         "-i", f"sine=frequency={freq}:sample_rate=48000:duration={seconds}",
         "-ac", "1", str(path)], check=True, capture_output=True)
    return path


def has_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def make_card(root: Path, *, game: str = "extracted", nro: bool = True,
              custom: bool = True) -> Path:
    """A synthetic card shape. No game data: tiny placeholder files only."""
    encore = root / "switch" / "jsrf-encore"
    (encore / "game").mkdir(parents=True)
    if custom:
        (encore / "custom_tracks").mkdir()
    (encore / "save").mkdir()
    (encore / "save" / "save.bin").write_bytes(b"synthetic save bytes" * 10)
    (encore / "options.txt").write_text("synthetic=1\n", encoding="utf-8")
    if nro:
        (encore / "jsrf-encore.nro").write_bytes(b"synthetic nro placeholder" * 100)
    if game == "extracted":
        (encore / "game" / "default.xbe").write_bytes(b"x" * 64)
        (encore / "game" / "Media").mkdir()
        (encore / "game" / "Media" / "placeholder.txt").write_text("x")
    elif game == "one_image":
        (encore / "game" / "my copy.iso").write_bytes(b"i" * 2048)
    return encore


def make_install(root: Path, *, exe: bool = True,
                 game: str = "extracted") -> Path:
    """A synthetic off-Switch install shape: one folder holding game/,
    save/, options.txt and a settings file, with the Windows engine
    under engine/ when exe is set. No game data: tiny placeholders."""
    install = root / "JSRF Encore"
    (install / "game").mkdir(parents=True)
    (install / "custom_tracks").mkdir()
    (install / "save").mkdir()
    (install / "save" / "save.bin").write_bytes(b"synthetic save bytes" * 10)
    (install / "options.txt").write_text("synthetic=1\n", encoding="utf-8")
    (install / "settings").write_text("synthetic\n", encoding="utf-8")
    if exe:
        (install / "engine").mkdir()
        (install / "engine" / "jsrf_recomp.exe").write_bytes(
            b"synthetic exe placeholder" * 100)
    if game == "extracted":
        (install / "game" / "default.xbe").write_bytes(b"x" * 64)
        (install / "game" / "Media").mkdir()
        (install / "game" / "Media" / "placeholder.txt").write_text("x")
    elif game == "one_image":
        (install / "game" / "my copy.iso").write_bytes(b"i" * 2048)
    return install


def tree_snapshot(root: Path) -> dict:
    # Keys are forward-slash relative paths on every platform, so a
    # literal expectation like "switch/jsrf-encore/custom_tracks/"
    # means the same thing on Windows as on Linux.
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
        elif p.is_dir():
            out[p.relative_to(root).as_posix() + "/"] = "dir"
    return out


def png_bytes(width: int = 4, height: int = 3, color_type: int = 6,
              bit_depth: int = 8, interlace: int = 0) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
    rows = b"".join(b"\x00" + bytes([120] * width * channels) for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, bit_depth,
                                         color_type, 0, 0, interlace))
            + chunk(b"IDAT", zlib.compress(rows))
            + chunk(b"IEND", b""))
