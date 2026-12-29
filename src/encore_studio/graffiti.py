"""Graffiti shelves (prep).

Shelves alone put nothing in the game; mods.py turns a PNG into the
game's graffiti format for an Encore build with mod support. This module
checks PNG art and keeps the original file byte-identical in the PC
library under Documents so it is ready later. Graffiti prep writes
nothing to the card at all. It invents no canvas dimensions and no
editor format, never writes saves or design files, and in this pass
never stages graffiti into the game folder.

PNG check scope: signature, chunk order at the edges, every chunk CRC,
and the IHDR facts. Pixels are not decoded, so this does not prove the
art is opaque, transparent in the right places, or pretty. Alpha
channel and tRNS presence are reported as facts about the file.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

from .common import (Refusal, conflict_key, name_problem,
                     normalize_new_name, sha256_file)
from .detection import Layout
from .transactions import (Operation, Plan, _existing_by_fold, _finish_plan,
                           _source_problem)

PREP_LABEL = (
    "Your graffiti shelves check your art and keep it on this PC. Nothing "
    "on a shelf shows up in game by itself. To use a design in game, make "
    "it into graffiti for a stock slot on the Graffiti tab; that needs an "
    "Encore build with mod support, which has not been played on a Switch yet."
)
SLOTS = ("ss", "s", "m", "l", "xl")
SIGNATURE = b"\x89PNG\r\n\x1a\n"
# Studio's own safety cap (Dec 17 product call, recorded in the finish
# checkpoint): not a game fact and not a canvas size. Prep refuses files
# past it by name rather than reading or keeping something unbounded.
MAX_PNG_BYTES = 16 * 1024 * 1024
MAX_PNG_SIDE = 4096
_VALID = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}


@dataclass(frozen=True)
class PngInfo:
    path: Path
    size: int
    width: int
    height: int
    bit_depth: int
    color_type: int
    interlaced: bool
    has_alpha_channel: bool
    has_transparency_chunk: bool
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class PngResult:
    ok: bool
    reason: str
    info: PngInfo | None = None


def inspect_png(path: str | Path) -> PngResult:
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError as exc:
        return PngResult(False, f"cannot read the file ({exc.strerror or exc})")
    if size > MAX_PNG_BYTES:
        return PngResult(False, "the file is over Studio's own 16 MB safety "
                         "cap for graffiti prep, so Studio will not read or "
                         "keep it. That cap is Studio's, not a game limit")
    try:
        with open(p, "rb") as fh:
            # Bounded read: the stat above can race a growing file, so
            # never load more than the cap plus one byte, whatever the
            # file does between the two calls.
            data = fh.read(MAX_PNG_BYTES + 1)
    except OSError as exc:
        return PngResult(False, f"cannot read the file ({exc.strerror or exc})")
    if len(data) > MAX_PNG_BYTES:
        return PngResult(False, "the file is over Studio's own 16 MB safety "
                         "cap for graffiti prep, so Studio will not read or "
                         "keep it. That cap is Studio's, not a game limit")
    if len(data) < 8 or data[:8] != SIGNATURE:
        return PngResult(False, "not a PNG file")
    pos = 8
    ihdr = None
    seen_iend = False
    has_trns = False
    first = True
    while pos < len(data):
        if pos + 8 > len(data):
            return PngResult(False, "the PNG is cut off inside a chunk header")
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        end = pos + 8 + length
        if end + 4 > len(data):
            return PngResult(False, f"the PNG is cut off inside its {kind!r} chunk")
        body = data[pos + 8:end]
        crc = struct.unpack(">I", data[end:end + 4])[0]
        if zlib.crc32(kind + body) & 0xFFFFFFFF != crc:
            return PngResult(False, f"a PNG chunk ({kind.decode('latin-1')}) fails its CRC, so the file is corrupt")
        if first and kind != b"IHDR":
            return PngResult(False, "the PNG does not start with its header chunk")
        first = False
        if kind == b"IHDR":
            if ihdr is not None or length != 13:
                return PngResult(False, "the PNG header chunk is not believable")
            ihdr = struct.unpack(">IIBBBBB", body)
            # The side cap bites here, on the first chunk, before the
            # walk spends time CRC-checking the rest of the file.
            if ihdr[0] > MAX_PNG_SIDE or ihdr[1] > MAX_PNG_SIDE:
                return PngResult(False, "the PNG is over Studio's own 4096 "
                                 "pixel safety cap on a side, so Studio will "
                                 "not keep it. That cap is Studio's, not a "
                                 "game limit")
        elif kind == b"tRNS":
            has_trns = True
        elif kind == b"IEND":
            seen_iend = True
            pos = end + 4
            break
        pos = end + 4
    if ihdr is None:
        return PngResult(False, "the PNG has no header chunk")
    if not seen_iend:
        return PngResult(False, "the PNG has no end chunk, so it is cut off")
    width, height, depth, color, compression, filter_kind, interlace = ihdr
    if width == 0 or height == 0:
        return PngResult(False, "the PNG says it is zero pixels wide or tall")
    if width > MAX_PNG_SIDE or height > MAX_PNG_SIDE:
        return PngResult(False, "the PNG is over Studio's own 4096 pixel "
                         "safety cap on a side, so Studio will not keep it. "
                         "That cap is Studio's, not a game limit")
    if color not in _VALID or depth not in _VALID[color]:
        return PngResult(False, f"unusual PNG colour shape (type {color}, {depth} bits)")
    if compression != 0 or filter_kind != 0 or interlace not in (0, 1):
        return PngResult(False, "the PNG header asks for methods PNG does not define")
    warnings = []
    has_alpha = color in (4, 6)
    if not has_alpha and not has_trns:
        warnings.append("no transparency in this file, so art like this usually "
                        "looks like a pasted rectangle")
    if interlace:
        warnings.append("interlaced PNG; the original is kept as is, and a later "
                        "import step may need a converted copy")
    if depth == 16:
        warnings.append("16 bit PNG; the original is kept as is, and a later "
                        "import step may need a converted copy")
    warnings.append("file dimensions only. Make graffiti fits art to the "
                    "canvas the community graffiti tool documents for the "
                    "slot, which has not been checked on a Switch yet")
    info = PngInfo(p, len(data), width, height, depth, color, bool(interlace),
                   has_alpha, has_trns, tuple(warnings))
    return PngResult(True, f"PNG, {width} by {height} pixels in the file, CRCs check out", info)


def plan_graffiti_import(layout: Layout, sources: list[str | Path], slot: str,
                         library_free_bytes: int | None = None) -> Plan:
    """Dry run for keeping originals in the PC library. Never the card,
    never the game folder."""
    slot = slot.lower()
    if slot not in SLOTS:
        raise Refusal(f"Graffiti sizes are SS, S, M, L and XL, not {slot!r}.")
    dest = layout.library_dir / "graffiti" / slot
    plan = Plan(f"Keep graffiti originals in the PC library ({slot.upper()} shelf, prep only)",
                touches_card=False)
    plan.warnings.append(PREP_LABEL)
    existing = _existing_by_fold(dest)
    seen: dict[str, str] = {}
    for raw in sources:
        src = Path(raw)
        name = normalize_new_name(src.name)
        bad = name_problem(name, suffix=".png")
        if bad:
            plan.refusals.append(f"{src.name}: {bad}. Graffiti prep takes PNG files.")
            continue
        problem = _source_problem(layout, src)
        if problem:
            plan.refusals.append(f"{src.name}: {problem}.")
            continue
        result = inspect_png(src)
        if not result.ok:
            plan.refusals.append(f"{src.name}: {result.reason}.")
            continue
        key = conflict_key(name)
        if key in seen or key in existing:
            plan.conflicts.append(
                f"{src.name} is already on the {slot.upper()} shelf under that "
                "name, and originals are never overwritten.")
            continue
        seen[key] = name
        plan.operations.append(Operation(
            "add", dest / name, src, sha256_file(src), src.stat().st_size))
    return _finish_plan(layout, plan, library_free_bytes=library_free_bytes)


SHELF_LABELS = {"ss": "SS", "s": "S", "m": "M", "l": "L", "xl": "XL"}


@dataclass(frozen=True)
class GraffitiEntry:
    name: str
    path: Path
    size: int
    ok: bool
    reason: str
    info: PngInfo | None = None


@dataclass(frozen=True)
class GraffitiShelf:
    slot: str
    label: str
    path: Path
    entries: tuple[GraffitiEntry, ...]
    note: str


def _shelf_size(path: Path) -> int:
    """Size for a shelf entry, 0 when the file went away between the
    listing and the stat: a shelf read must never raise over a file
    another program removed mid-read."""
    try:
        return path.stat().st_size
    except OSError:
        return 0


def list_graffiti_shelves(layout: Layout) -> tuple[GraffitiShelf, ...]:
    """The PC-library shelves, SS to XL, for the prep screen.

    The user chooses a shelf; Studio invents no canvas dimensions and
    sorts nothing by size. File dimensions are labelled as file
    dimensions by inspect_png. Invalid PNGs and stray files are shown
    with their reason, never hidden, renamed or removed, and symlinks
    are named without being read through. Reads the PC library only.
    """
    shelves = []
    for slot in SLOTS:
        directory = layout.library_dir / "graffiti" / slot
        entries = []
        if directory.is_dir() and not directory.is_symlink():
            for path in sorted(directory.iterdir(),
                               key=lambda p: conflict_key(p.name)):
                if path.is_symlink():
                    entries.append(GraffitiEntry(
                        path.name, path, 0, False,
                        "a link, so Studio did not read through it"))
                elif not path.is_file():
                    entries.append(GraffitiEntry(
                        path.name, path, 0, False,
                        "not a plain file; shelves hold individual PNGs flat"))
                elif not path.name.casefold().endswith(".png"):
                    entries.append(GraffitiEntry(
                        path.name, path, _shelf_size(path), False,
                        "not a PNG; graffiti prep keeps individual PNGs"))
                else:
                    result = inspect_png(path)
                    try:
                        size = path.stat().st_size
                    except OSError:
                        # Deleted (or made unreadable) between the
                        # listing, the inspection and this stat: a
                        # shelf entry that says so, never a raise out
                        # of a page builder (Dec 28, 2026 review, S10).
                        entries.append(GraffitiEntry(
                            path.name, path, 0, False,
                            "the file went away while Studio was "
                            "reading the shelf; check again"))
                        continue
                    entries.append(GraffitiEntry(
                        path.name, path, size, result.ok,
                        result.reason, result.info))
        shelves.append(GraffitiShelf(
            slot, SHELF_LABELS[slot], directory, tuple(entries),
            "You choose the shelf. Make graffiti uses the canvas size "
            "the community graffiti tool documents for the stock slot, "
            "which has not been checked on a Switch yet; dimensions "
            "shown are the file's own."))
    return tuple(shelves)
