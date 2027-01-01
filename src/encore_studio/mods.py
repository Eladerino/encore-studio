"""Mod packs for JSRF Encore's mods folder.

Encore builds with mod support read a ``mods`` folder beside the game
folder (switch/jsrf-encore/mods). Each folder in it is one pack, laid out
like the game folder; when the game reads a file, a pack's copy is read
instead, and the game folder is never changed. Packs count from the next
launch. When two packs carry the same file, the later name wins.

Studio builds packs in its PC library (Documents/Encore Studio/mods) and
puts them on the card, or takes them off, through the same Review, backups
and undo as tracks. Two kinds of pack content are made here:

- Graffiti: a PNG becomes the game's graffiti pair for one stock slot, a
  DXT3 texture with no mipmaps and no header (.prs) and a TGA preview
  (.grf), at the slot's canvas size.
- Songs: an audio file becomes an ADX under the name of the stock song
  it replaces, looping the whole song or played once, as the player
  chooses.

The file layouts come from two community tools for the original game:
the JSRF Graffiti Tool by neodoso (GPL-3.0) and the JSRF Song Mod Tool by
chrisderwahre (MIT). No code from either is used here; this is Studio's
own implementation of the documented formats.

Neither kind reads the player's game. The stock slot and song names are listed
from the game folder by name only, the way the card check already lists
it, so no name list ships with Studio.

A third kind, character stats, starts from a file of the player's own game
(see gamefiles.py and stats.py).

Nothing here has been played on a Switch yet; the UI says so.
"""
from __future__ import annotations

import contextlib
import os
import re
import struct
import uuid
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from .common import (Refusal, conflict_key, find_child, human_bytes,
                     is_within, name_problem, normalize_new_name, sha256_file)
from .detection import Layout, target_words
from .graffiti import inspect_png
from .transactions import Plan, _finish_plan, _op, source_problem

UNTESTED_NOTE = (
    "Mod packs need an Encore build with mod support, and have not been "
    "played on a Switch yet. Packs count from the next time Encore starts.")

GRAFFITI_DIR = ("Media", "Mark", "TEX")
BGM_DIR = ("Media", "Z_ADX", "BGM")
# Canvas per graffiti size index, from the graffiti tool's documented table.
GRAFFITI_CANVAS = {0: (128, 128), 1: (128, 128), 2: (384, 256),
                   3: (512, 256), 4: (1024, 256)}
GRAFFITI_SIZE_LABELS = {0: "SS", 1: "S", 2: "M", 3: "L", 4: "XL"}
DEFAULT_GRAFFITI_PACK = "My graffiti"
DEFAULT_SONG_PACK = "My songs"
# Studio's own cap on what it will decode for graffiti; not a game limit.
MAX_DECODE_SIDE = 2048
MAX_DECODE_PIXELS = 2048 * 1024

_STOCK_GRAFFITI = re.compile(r"^(?:grf_([0-4])|(?:sai|rpolice)_0([0-4]))_\d+$",
                             re.IGNORECASE)


# ------------------------------------------------------------ locations

def library_mods(layout: Layout) -> Path:
    return layout.library_dir / "mods"


def _game_subdir(layout: Layout, parts: tuple[str, ...]) -> Path | None:
    here = layout.game_data_dir
    for part in parts:
        here = find_child(here, part)
        if here is None or not here.is_dir() or here.is_symlink():
            return None
    return here


@dataclass(frozen=True)
class StockGraffiti:
    stem: str
    size: int
    # Byte length of the game's own .prs for this slot, from the folder
    # listing (a stat, never a read). None when it could not be listed.
    stock_bytes: int | None = None

    @property
    def canvas(self) -> tuple[int, int]:
        return GRAFFITI_CANVAS[self.size]

    @property
    def texture_bytes(self) -> int:
        """What make_graffiti writes: DXT3 is one byte a pixel, with no
        header and no mipmaps."""
        w, h = self.canvas
        return w * h

    @property
    def size_matches(self) -> bool | None:
        """Whether the documented canvas agrees with the game's own file
        size for this slot. A mismatch means the community table, or
        Studio's reading of the format, is wrong for this slot, so a
        texture written from it would not be what Encore expects."""
        if self.stock_bytes is None:
            return None
        return self.stock_bytes == self.texture_bytes

    @property
    def label(self) -> str:
        w, h = self.canvas
        return f"{self.stem} ({GRAFFITI_SIZE_LABELS[self.size]}, {w} by {h})"


NO_GAME_NAMES = (
    "Studio lists the stock names from your own game folder, by name only. "
    "It found none: copy your game to the card, and if it is a single disc "
    "image, start Encore once so it unpacks it.")


def stock_graffiti(layout: Layout) -> tuple[StockGraffiti, ...]:
    """Stock graffiti slots, by file name and size only. The game's
    files are listed, never opened."""
    folder = _game_subdir(layout, GRAFFITI_DIR)
    if folder is None:
        return ()
    out = {}
    for entry in folder.iterdir():
        name = entry.name
        if not name.lower().endswith(".prs"):
            continue
        m = _STOCK_GRAFFITI.match(name[:-4])
        if m:
            try:
                stock_bytes = (entry.stat().st_size
                               if entry.is_file() and not entry.is_symlink()
                               else None)
            except OSError:
                stock_bytes = None
            out[conflict_key(name[:-4])] = StockGraffiti(
                name[:-4], int(m.group(1) or m.group(2)), stock_bytes)
    return tuple(sorted(out.values(), key=lambda g: (g.size, _natural(g.stem))))


def stock_songs(layout: Layout) -> tuple[str, ...]:
    """Stock song names (without .adx), by file name only."""
    folder = _game_subdir(layout, BGM_DIR)
    if folder is None:
        return ()
    names = {conflict_key(e.name[:-4]): e.name[:-4] for e in folder.iterdir()
             if len(e.name) > 4 and e.name.lower().endswith(".adx")
             and not e.name.startswith("._")}  # macOS AppleDouble
    return tuple(sorted(names.values(), key=_natural))


def _natural(text: str):
    return [int(t) if t.isdigit() else t.casefold()
            for t in re.split(r"(\d+)", text)]


# --------------------------------------------------------------- packs

@dataclass(frozen=True)
class PackFile:
    rel: str          # "Media/Mark/TEX/grf_0_1.prs", as spelt on disk
    path: Path
    size: int


@dataclass(frozen=True)
class Pack:
    name: str
    library: Path | None
    card: Path | None
    library_files: tuple[PackFile, ...]
    card_files: tuple[PackFile, ...]
    state: str        # "on", "off", "changed", "card_only"
    problems: tuple[str, ...] = ()
    kind: str = "card"  # the target kind this pack was listed against

    @property
    def size(self) -> int:
        files = self.library_files or self.card_files
        return sum(f.size for f in files)

    @property
    def state_text(self) -> str:
        w = target_words(self.kind)
        return {"on": w.on_cap, "off": "On this PC only",
                "changed": f"{w.on_cap}, but different from this PC",
                "card_only": f"{w.on_cap} only"}.get(
                    self.state, f"State: {self.state}")


def _walk(root: Path) -> tuple[list[PackFile], list[str]]:
    """Files in a pack, skipping dot-names as Encore does. Links are
    named as problems and never read through."""
    files, problems = [], []

    def go(folder: Path, rel: str, depth: int):
        if depth > 16:
            problems.append(f"{rel}: folders nest too deep")
            return
        for entry in sorted(folder.iterdir(), key=lambda e: conflict_key(e.name)):
            if entry.name.startswith("."):
                continue
            sub = f"{rel}/{entry.name}" if rel else entry.name
            if entry.is_symlink():
                problems.append(f"{sub} is a link, and Studio does not read through links")
            elif entry.is_dir():
                go(entry, sub, depth + 1)
            elif entry.is_file():
                files.append(PackFile(sub, entry, entry.stat().st_size))
    if root.is_dir() and not root.is_symlink():
        go(root, "", 0)
    return files, problems


def _packs_in(folder: Path) -> dict[str, Path]:
    out = {}
    if folder.is_dir() and not folder.is_symlink():
        for entry in folder.iterdir():
            if entry.name.startswith(".") or entry.is_symlink() or not entry.is_dir():
                continue
            out[conflict_key(entry.name)] = entry
    return out


def _same_files(a: list[PackFile], b: list[PackFile]) -> bool:
    # Both directions: a card copy with extra files is still a different
    # pack from Encore's side, since it reads those extras too.
    if {conflict_key(f.rel) for f in a} != {conflict_key(f.rel) for f in b}:
        return False
    by = {conflict_key(f.rel): f for f in b}
    for f in a:
        other = by[conflict_key(f.rel)]
        if f.size != other.size or sha256_file(f.path) != sha256_file(other.path):
            return False
    return True


def list_packs(layout: Layout) -> tuple[Pack, ...]:
    """Every pack in the PC library and on the card, in the order Encore
    applies them (name order, case ignored; a later name wins)."""
    lib = _packs_in(library_mods(layout))
    card = _packs_in(layout.mods_dir)
    out = []
    for key in sorted(set(lib) | set(card)):
        lp, cp = lib.get(key), card.get(key)
        lf, lprob = _walk(lp) if lp else ([], [])
        cf, cprob = _walk(cp) if cp else ([], [])
        if cp and not cf and not cprob:
            cp = None  # only empty folders left on the card
        if not lp and not cp:
            continue
        if lp and cp:
            state = "on" if _same_files(lf, cf) else "changed"
        elif lp:
            state = "off"
        else:
            state = "card_only"
        out.append(Pack((lp or cp).name, lp, cp, tuple(lf), tuple(cf), state,
                        tuple(lprob + cprob), layout.kind))
    return tuple(out)


def pack_overlaps(layout: Layout) -> dict[str, tuple[str, ...]]:
    """Files carried by more than one pack on the card, keyed by the
    file, with the packs in Encore's order: the last one wins."""
    seen: dict[str, list[str]] = {}
    spelt: dict[str, str] = {}
    for key, folder in sorted(_packs_in(layout.mods_dir).items()):
        files, _ = _walk(folder)
        for f in files:
            k = conflict_key(f.rel)
            seen.setdefault(k, []).append(folder.name)
            spelt.setdefault(k, f.rel)
    return {spelt[k]: tuple(v) for k, v in sorted(seen.items()) if len(v) > 1}


def _card_target(base: Path, rel: str) -> Path:
    """The card path for rel inside a pack, reusing an existing spelling
    of each folder and the file, so a differently cased copy is replaced
    rather than doubled."""
    here = base
    parts = rel.split("/")
    for i, part in enumerate(parts):
        found = find_child(here, part) if here.is_dir() else None
        here = found if found is not None else here / part
    return here


def _pack_by_name(layout: Layout, name: str) -> Pack:
    for pack in list_packs(layout):
        if conflict_key(pack.name) == conflict_key(name):
            return pack
    raise Refusal(f"There is no mod pack called {name}.")


def plan_pack_on_card(layout: Layout, name: str, card_free_bytes: int | None = None,
                      library_free_bytes: int | None = None) -> Plan:
    """Copy a library pack to the card's mods folder: new files are
    added, changed ones replaced (the card copy backed up on this PC
    first), identical ones left alone. Card files the library pack does
    not have are left alone and named."""
    pack = _pack_by_name(layout, name)
    w = target_words(layout.kind)
    plan = Plan(f"Put the mod pack {pack.name} {w.on_low}")
    plan.warnings.append(UNTESTED_NOTE)
    if pack.library is None:
        plan.refusals.append(f"{pack.name} is only {w.on_low}, so there is "
                             "nothing on this PC to put there.")
        return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)
    plan.refusals.extend(f"{pack.name}: {p}." for p in pack.problems)
    if not pack.library_files:
        plan.refusals.append(f"{pack.name} has no files yet.")
    base = pack.card if pack.card is not None else layout.mods_dir / pack.name
    card_keys = {conflict_key(f.rel) for f in pack.card_files}
    for f in pack.library_files:
        target = _card_target(base, f.rel)
        digest = sha256_file(f.path)
        if target.is_symlink():
            plan.refusals.append(f"{f.rel} {w.on_low} is a link, so Studio "
                                 "will not write through it.")
        elif target.is_file():
            if sha256_file(target) == digest and target.stat().st_size == f.size:
                continue
            plan.operations.append(_op(layout, "replace", target, f.path, digest,
                                       f.size, existing=target))
        elif target.exists():
            plan.refusals.append(f"{f.rel} {w.on_low} is a folder, not a file.")
        else:
            plan.operations.append(_op(layout, "add", target, f.path, digest, f.size))
    extra = card_keys - {conflict_key(f.rel) for f in pack.library_files}
    if extra:
        names = sorted(f.rel for f in pack.card_files if conflict_key(f.rel) in extra)
        plan.warnings.append(
            f"The {w.copy_noun} of {pack.name} also has {len(names)} file"
            f"{'' if len(names) == 1 else 's'} this PC's copy does not "
            f"({', '.join(names[:5])}{', and more' if len(names) > 5 else ''}). "
            "Studio leaves them as they are.")
    _overlap_warning(layout, plan, pack)
    if not plan.operations and not plan.refusals:
        plan.warnings.append(f"{pack.name} is already {w.on_low} exactly as it is on this PC.")
    return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)


def _overlap_warning(layout: Layout, plan: Plan, pack: Pack) -> None:
    mine = {conflict_key(f.rel) for f in pack.library_files}
    for key, folder in sorted(_packs_in(layout.mods_dir).items()):
        if key == conflict_key(pack.name):
            continue
        files, _ = _walk(folder)
        shared = [f.rel for f in files if conflict_key(f.rel) in mine]
        if shared:
            winner = folder.name if key > conflict_key(pack.name) else pack.name
            plan.warnings.append(
                f"{folder.name} {target_words(layout.kind).on_low} also changes {len(shared)} of "
                f"the same file{'' if len(shared) == 1 else 's'} "
                f"({', '.join(shared[:3])}{', and more' if len(shared) > 3 else ''}). "
                f"Encore uses {winner}'s, because its name comes later.")


def plan_pack_off_card(layout: Layout, name: str, card_free_bytes: int | None = None,
                       library_free_bytes: int | None = None) -> Plan:
    """Remove a pack's files from the card, each backed up on this PC
    first, so undo can put them back. Folders left empty stay; Encore
    ignores an empty pack."""
    pack = _pack_by_name(layout, name)
    w = target_words(layout.kind)
    plan = Plan(f"Take the mod pack {pack.name} {w.off}")
    if pack.card is None:
        plan.refusals.append(f"{pack.name} is not {w.on_low}.")
        return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)
    plan.refusals.extend(f"{pack.name}: {p}." for p in pack.problems)
    for f in pack.card_files:
        plan.operations.append(_op(layout, "remove", f.path, existing=f.path))
    if pack.library is None:
        plan.warnings.append(
            f"{pack.name} is not in Studio's library on this PC. Its files "
            "are backed up on this PC by this change, and undo puts them back.")
    plan.warnings.append("Encore goes back to the stock files from the next time it starts.")
    return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)


# ------------------------------------------------------ writing a pack

def _pack_path(layout: Layout, pack: str, parts: tuple[str, ...], leaf: str) -> Path:
    pack = normalize_new_name(pack.strip())
    bad = name_problem(pack)
    if bad:
        raise Refusal(f"That pack name will not work: {bad}.")
    if pack.startswith("."):
        raise Refusal("A pack name cannot start with a dot; Encore skips those.")
    root = library_mods(layout)
    existing = _packs_in(root).get(conflict_key(pack))
    folder = existing if existing is not None else root / pack
    for part in parts:
        found = find_child(folder, part) if folder.is_dir() else None
        folder = found if found is not None else folder / part
    target = folder / leaf
    if target.parent.is_symlink() or target.is_symlink():
        raise Refusal(f"{leaf}: a folder on the way is a link, so Studio will not write there.")
    if not is_within(target, root):
        raise Refusal("That pack path leaves Studio's mods library.")
    return target


def _case_twin(path: Path) -> Path:
    """The file already on disk under another case, if there is one."""
    for sibling in (path.parent.iterdir() if path.parent.is_dir() else ()):
        if conflict_key(sibling.name) == conflict_key(path.name) and sibling.name != path.name:
            return sibling
    return path


def _commit_one(scratch: Path, path: Path, overwrite: bool) -> None:
    """Put a checked scratch file in place: a no-clobber link for a new
    file, a replace when overwrite was chosen."""
    if overwrite:
        os.replace(scratch, path)
        return
    try:
        os.link(scratch, path)
    except FileExistsError:
        raise Refusal(f"{path.name} appeared while Studio was writing it.")
    except OSError:
        # No hard links here (FAT/exFAT, some shares): an exclusive
        # copy instead. If the copy fails part way, the partial file is
        # removed here, because the caller only rolls back targets that
        # were committed whole (Sudo's review of row 2038, d).
        out = open(path, "xb")
        try:
            with out, open(scratch, "rb") as src:
                out.write(src.read())
                out.flush()
                os.fsync(out.fileno())
        except BaseException:
            with contextlib.suppress(OSError):
                path.unlink()
            raise


def _write_files(items: list[tuple[Path, bytes]], overwrite: bool) -> None:
    """Write files that belong together, all of them or none.

    Every file is written to a scratch beside its target and read back
    before any target changes. Then the targets are committed one by
    one; a file being replaced is first moved aside, not deleted. If
    any commit fails, the ones already made are taken out and the moved
    files put back, so a pair (a graffiti .prs and its .grf) is never
    left half new."""
    items = [(_case_twin(path), data) for path, data in items]
    for path, _data in items:
        if path.exists() and not overwrite:
            raise Refusal(f"{path.name} is already in this pack. Choose to replace it, "
                          "or use another pack.", code="exists")
    scratches: list[Path] = []
    asides: list[tuple[Path, Path]] = []
    committed: list[Path] = []
    try:
        for path, data in items:
            path.parent.mkdir(parents=True, exist_ok=True)
            scratch = path.parent / f".encore-studio-{uuid.uuid4().hex}.tmp"
            scratches.append(scratch)
            with open(scratch, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            if scratch.read_bytes() != data:
                raise Refusal(f"{path.name} did not read back as written. Nothing was kept.")
        try:
            for (path, _data), scratch in zip(items, scratches):
                if overwrite and path.exists():
                    aside = path.parent / f".encore-studio-{uuid.uuid4().hex}.old"
                    os.replace(path, aside)
                    asides.append((aside, path))
                _commit_one(scratch, path, overwrite)
                committed.append(path)
        except BaseException:
            for path in committed:
                with contextlib.suppress(OSError):
                    path.unlink()
            for aside, path in asides:
                with contextlib.suppress(OSError):
                    os.replace(aside, path)
            raise
        for aside, _path in asides:
            with contextlib.suppress(OSError):
                aside.unlink()
    finally:
        for scratch in scratches:
            if scratch.exists():
                scratch.unlink()


def _write_new(path: Path, data: bytes, overwrite: bool) -> None:
    """Scratch beside the target, read back, then a no-clobber commit
    unless overwrite was chosen."""
    _write_files([(path, data)], overwrite)


@dataclass(frozen=True)
class GraffitiResult:
    pack: str
    texture: Path
    preview: Path
    canvas: tuple[int, int]
    fitted: bool
    notes: tuple[str, ...] = field(default_factory=tuple)


def make_graffiti(layout: Layout, png: str | Path, slot: StockGraffiti,
                  pack: str = DEFAULT_GRAFFITI_PACK,
                  overwrite: bool = False) -> GraffitiResult:
    """Turn one PNG into the graffiti pair for a stock slot, in a pack in
    the PC library. Art that is not the slot's size is scaled to fit
    inside it, keeping its shape, on a clear background. The PNG itself
    is never changed."""
    src = Path(png)
    problem = source_problem(layout, src)
    if problem:
        raise Refusal(f"Studio will not read {src.name}: {problem}.")
    if slot.size_matches is False:
        raise Refusal(
            f"Your game's {slot.stem}.prs is {slot.stock_bytes:,} bytes, but "
            f"the documented {slot.canvas[0]} by {slot.canvas[1]} canvas "
            f"makes {slot.texture_bytes:,}. Studio will not write graffiti "
            "for a slot it would get the wrong size for.",
            code="canvas_mismatch")
    w, h, rgba = decode_png(src)
    cw, ch = slot.canvas
    notes = []
    fitted = (w, h) != (cw, ch)
    if fitted:
        rgba = fit_to_canvas(w, h, rgba, cw, ch)
        notes.append(f"Your art is {w} by {h}; Studio scaled it to fit the "
                     f"{cw} by {ch} canvas, keeping its shape, on a clear background.")
    if not any(rgba[i] != 255 for i in range(3, len(rgba), 4)):
        notes.append("The art has no transparent pixels, so it will show as a "
                     "solid rectangle on walls.")
    texture = _pack_path(layout, pack, GRAFFITI_DIR, slot.stem + ".prs")
    preview = _pack_path(layout, pack, GRAFFITI_DIR, slot.stem + ".grf")
    if not overwrite and (texture.exists() or preview.exists()):
        raise Refusal(f"{slot.stem} is already in {pack}. Choose to replace it, "
                      "or use another pack.", code="exists")
    # The two files are one graffiti: written together or not at all.
    _write_files([(texture, encode_dxt3(cw, ch, rgba)),
                  (preview, encode_tga(cw, ch, rgba))], overwrite)
    return GraffitiResult(texture.parents[3].name, texture, preview, (cw, ch),
                          fitted, tuple(notes))


def graffiti_target(layout: Layout, stem: str,
                    pack: str = DEFAULT_GRAFFITI_PACK) -> Path:
    """Where make_graffiti puts the texture for a slot."""
    return _pack_path(layout, pack, GRAFFITI_DIR, stem + ".prs")


def song_target(layout: Layout, stem: str, pack: str = DEFAULT_SONG_PACK) -> Path:
    """Where a replacement for a stock song goes in a library pack."""
    if not stem or "/" in stem or "\\" in stem or stem.startswith("."):
        raise Refusal("Choose one of the stock songs Studio listed.")
    return _pack_path(layout, pack, BGM_DIR, stem + ".adx")


# Encore reads a song's name into fixed buffers: 160 bytes for the title
# and 96 for the artist, each with its terminator. The caps leave room, and
# count UTF-8 bytes, not characters, because an accented or non-Latin name
# takes two to four bytes a character.
TITLE_MAX_BYTES = 150
ARTIST_MAX_BYTES = 90

# What the Deck HUD's tape can draw: its lettering has capitals, digits and
# this punctuation, and Encore folds accented Latin letters (e with an acute
# and the like) to plain ones. Anything else on the tape is a gap.
_TAPE_PUNCT = set(" -.,:!'()&?/")


def default_song_title(source: str | Path) -> str:
    """The name a song gets on the tape when the player gives none: its
    file name, the way Encore names a custom track."""
    return clean_song_name(Path(source).stem.replace("_", " "))


def clean_song_name(text: str | None, max_bytes: int = TITLE_MAX_BYTES) -> str:
    """One line, no control characters, cut to max_bytes of UTF-8 on a
    character boundary, so the name file stays the two plain lines Encore
    reads and nothing is cut mid-character."""
    text = "".join(" " if (c < " " or c == "\x7f") else c for c in (text or ""))
    text = " ".join(text.split())
    raw = text.encode("utf-8")
    if len(raw) > max_bytes:
        text = raw[:max_bytes].decode("utf-8", errors="ignore").rstrip()
    return text


def tape_unshown(text: str) -> str:
    """The characters in a name that the Deck tape cannot draw, in order of
    first use, for a warning. Letters with an accent that Encore folds to a
    plain letter (Latin-1) count as shown."""
    out = []
    for c in text or "":
        if c.isascii():
            ok = c.isalnum() or c in _TAPE_PUNCT
        else:
            ok = 0xC0 <= ord(c) <= 0xFF and c not in "\u00d7\u00f7"
        if not ok and c not in out:
            out.append(c)
    return "".join(out)


def _name_file(adx: Path) -> Path:
    """The song's name file, under the case already on disk if there is one,
    so a rewrite or a clear never leaves two."""
    target = adx.with_suffix(".txt")
    for sibling in (adx.parent.iterdir() if adx.parent.is_dir() else ()):
        if conflict_key(sibling.name) == conflict_key(target.name):
            return sibling
    return target


def write_song_name(adx: Path, title: str, artist: str = "") -> Path | None:
    """Write the name file Encore reads beside a song: <song>.txt, title on
    the first line, artist on the second. Without it Encore shows the pack's
    name, so a replaced song never shows the stock song's name. Written to a
    scratch name first and moved into place, so a half-written file never
    stands beside the song. An empty title clears the name: an old name file
    is removed, so the song is not left wearing a name the player took off.
    Returns the file written, or None when there is none now."""
    title = clean_song_name(title, TITLE_MAX_BYTES)
    artist = clean_song_name(artist, ARTIST_MAX_BYTES)
    target = _name_file(adx)
    if not title:
        if target.is_file():
            target.unlink()
        return None
    scratch = target.with_name(f".{target.name}.{uuid.uuid4().hex}.part")
    # Bytes, so the lines end in LF on Windows too (text mode would
    # write CRLF, and a CR would reach the tape as part of the name).
    data = (title + "\n" + (artist + "\n" if artist else "")).encode("utf-8")
    try:
        scratch.write_bytes(data)
        os.replace(scratch, target)
    except BaseException:
        try:
            scratch.unlink()
        except OSError:
            pass
        raise
    return target


def make_song(layout: Layout, source: str | Path, stem: str,
              pack: str = DEFAULT_SONG_PACK, overwrite: bool = False,
              progress_callback=None, cancel_event=None,
              play_once: bool = True, title: str | None = None,
              artist: str = ""):
    """Convert a song into an ADX that stands in for a stock song, in a
    pack in the PC library. Uses the same converter as the Tracks page:
    plays once by default, the row 91 gate's default; the caller can
    choose a whole-song loop instead with play_once=False. The choice is
    explicit, so play_once doubles as the converter's play-once
    acknowledgement. The song's name for the tape goes in a name file
    beside it: title None means its file name; an empty title clears the
    name, removing an old name file."""
    from .converter import ConvertOptions, LoopRequest, convert_track
    src = Path(source)
    problem = source_problem(layout, src)
    if problem:
        raise Refusal(f"Studio will not read {src.name}: {problem}.")
    dest = song_target(layout, stem, pack)
    for sibling in (dest.parent.iterdir() if dest.parent.is_dir() else ()):
        if conflict_key(sibling.name) == conflict_key(dest.name):
            dest = sibling
    result = convert_track(src, dest, ConvertOptions(overwrite=overwrite),
                           None if play_once else LoopRequest(),
                           acknowledge_no_loop=play_once,
                           progress_callback=progress_callback,
                           cancel_event=cancel_event)
    write_song_name(Path(result.path), title if title is not None
                    else default_song_title(src), artist)
    return result


# ------------------------------------------------------------- PNG decode

def decode_png(path: str | Path) -> tuple[int, int, bytes]:
    """Decode a PNG to 8-bit RGBA rows, top row first. Standard library
    only. Interlaced PNGs are refused by name; everything else PNG
    allows is handled, with 16-bit samples cut to 8."""
    checked = inspect_png(path)
    if not checked.ok:
        raise Refusal(f"{Path(path).name}: {checked.reason}.")
    info = checked.info
    w, h, depth, ctype = info.width, info.height, info.bit_depth, info.color_type
    if info.interlaced:
        raise Refusal(f"{Path(path).name} is an interlaced PNG. Save it again "
                      "without interlacing and try again.")
    if w > MAX_DECODE_SIDE or h > MAX_DECODE_SIDE or w * h > MAX_DECODE_PIXELS:
        raise Refusal(f"{Path(path).name} is {w} by {h}. Studio makes graffiti "
                      f"from art up to {MAX_DECODE_SIDE} pixels a side and "
                      f"{MAX_DECODE_PIXELS:,} pixels in all; the biggest "
                      "canvas is 1024 by 256.")
    data = Path(path).read_bytes()
    pos, idat, plte, trns = 8, [], b"", None
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if kind == b"IDAT":
            idat.append(body)
        elif kind == b"PLTE":
            plte = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IEND":
            break
        pos += 12 + length
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    bits = channels * depth
    bpp = max(1, bits // 8)
    stride = (w * bits + 7) // 8
    try:
        raw = zlib.decompressobj().decompress(b"".join(idat), (stride + 1) * h + 1)
    except zlib.error:
        raise Refusal(f"{Path(path).name}: its picture data does not unpack.")
    if len(raw) < (stride + 1) * h:
        raise Refusal(f"{Path(path).name}: its picture data is cut short.")
    rows = _unfilter(raw, stride, h, bpp)
    if ctype == 3 and not plte:
        raise Refusal(f"{Path(path).name}: a palette PNG with no palette.")
    out = bytearray(w * h * 4)
    o = 0
    for row in rows:
        samples = _samples(row, w * channels, depth)
        if ctype == 6:
            for i in range(0, len(samples), 4):
                out[o:o + 4] = bytes(samples[i:i + 4]); o += 4
        elif ctype == 2:
            key = (struct.unpack(">HHH", trns) if trns and len(trns) == 6 else None)
            raw16 = _samples(row, w * 3, depth, scale=False) if key else None
            for i in range(0, len(samples), 3):
                a = 0 if key and tuple(raw16[i:i + 3]) == key else 255
                out[o:o + 4] = bytes((samples[i], samples[i + 1], samples[i + 2], a)); o += 4
        elif ctype == 4:
            for i in range(0, len(samples), 2):
                g = samples[i]
                out[o:o + 4] = bytes((g, g, g, samples[i + 1])); o += 4
        elif ctype == 0:
            key = struct.unpack(">H", trns)[0] if trns and len(trns) == 2 else None
            raw16 = _samples(row, w, depth, scale=False) if key is not None else None
            for i, g in enumerate(samples):
                a = 0 if key is not None and raw16[i] == key else 255
                out[o:o + 4] = bytes((g, g, g, a)); o += 4
        else:  # palette
            idx = _samples(row, w, depth, scale=False)
            for i in idx:
                if 3 * i + 2 >= len(plte):
                    raise Refusal(f"{Path(path).name}: a pixel names a colour its palette does not have.")
                a = trns[i] if trns is not None and i < len(trns) else 255
                out[o:o + 4] = bytes((plte[3 * i], plte[3 * i + 1], plte[3 * i + 2], a)); o += 4
    return w, h, bytes(out)


def _unfilter(raw: bytes, stride: int, h: int, bpp: int) -> list[bytearray]:
    rows, prev = [], bytearray(stride)
    pos = 0
    for _ in range(h):
        kind = raw[pos]
        line = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += stride + 1
        if kind == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif kind == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif kind == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif kind == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                line[i] = (line[i] + pred) & 255
        elif kind != 0:
            raise Refusal("The PNG uses a row filter PNG does not define.")
        rows.append(line)
        prev = line
    return rows


def _samples(row: bytes, count: int, depth: int, scale: bool = True) -> list[int]:
    if depth == 8:
        return list(row[:count])
    if depth == 16:
        vals = struct.unpack(f">{count}H", bytes(row[:count * 2]))
        return [v >> 8 for v in vals] if scale else list(vals)
    per = 8 // depth
    mask = (1 << depth) - 1
    out = []
    for byte in row:
        for k in range(per):
            out.append((byte >> (8 - depth * (k + 1))) & mask)
            if len(out) == count:
                break
        if len(out) == count:
            break
    if scale:
        factor = 255 // mask
        out = [v * factor for v in out]
    return out


# ---------------------------------------------------------- fit and encode

def fit_to_canvas(w: int, h: int, rgba: bytes, cw: int, ch: int) -> bytes:
    """Scale art to fit inside the canvas, keeping its shape, centred on a
    clear background. Shrinking averages each covered area (with alpha
    weighting, so clear pixels do not darken edges); growing repeats the
    nearest pixel."""
    scale = min(cw / w, ch / h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    ox, oy = (cw - nw) // 2, (ch - nh) // 2
    out = bytearray(cw * ch * 4)
    for y in range(nh):
        sy0, sy1 = y * h / nh, (y + 1) * h / nh
        ys = range(int(sy0), max(int(sy0) + 1, min(h, int(-(-sy1 // 1)))))
        for x in range(nw):
            sx0, sx1 = x * w / nw, (x + 1) * w / nw
            xs = range(int(sx0), max(int(sx0) + 1, min(w, int(-(-sx1 // 1)))))
            r = g = b = a = n = 0
            for yy in ys:
                base = yy * w
                for xx in xs:
                    i = (base + xx) * 4
                    pa = rgba[i + 3]
                    r += rgba[i] * pa; g += rgba[i + 1] * pa; b += rgba[i + 2] * pa
                    a += pa; n += 1
            o = ((oy + y) * cw + ox + x) * 4
            if a:
                out[o] = round(r / a); out[o + 1] = round(g / a); out[o + 2] = round(b / a)
            out[o + 3] = round(a / n)
    return bytes(out)


def _565(r: float, g: float, b: float) -> int:
    return ((min(31, max(0, round(r * 31 / 255))) << 11)
            | (min(63, max(0, round(g * 63 / 255))) << 5)
            | min(31, max(0, round(b * 31 / 255))))


def _rgb(c: int) -> tuple[int, int, int]:
    r, g, b = (c >> 11) & 31, (c >> 5) & 63, c & 31
    return (r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)


def _palette(c0: int, c1: int) -> list[tuple[int, int, int]]:
    a, b = _rgb(c0), _rgb(c1)
    return [a, b, tuple((2 * a[k] + b[k]) // 3 for k in range(3)),
            tuple((a[k] + 2 * b[k]) // 3 for k in range(3))]


def _colour_block(px: list[tuple[int, int, int, int]]) -> bytes:
    pts = [p[:3] for p in px if p[3] > 0] or [p[:3] for p in px]
    n = len(pts)
    mean = [sum(p[k] for p in pts) / n for k in range(3)]
    cov = [[sum((p[i] - mean[i]) * (p[j] - mean[j]) for p in pts) for j in range(3)]
           for i in range(3)]
    axis = [1.0, 1.0, 1.0]
    for _ in range(6):
        nxt = [sum(cov[i][j] * axis[j] for j in range(3)) for i in range(3)]
        norm = max(abs(v) for v in nxt)
        if norm < 1e-9:
            break
        axis = [v / norm for v in nxt]
    proj = [sum((p[k] - mean[k]) * axis[k] for k in range(3)) for p in pts]
    hi, lo = pts[proj.index(max(proj))], pts[proj.index(min(proj))]
    c0, c1 = _565(*hi), _565(*lo)
    if c0 < c1:
        c0, c1 = c1, c0
    if c0 == c1:
        # One colour: four-colour mode needs c0 above c1; nudge c1 down
        # when it can, and every pixel uses c0.
        if c1 > 0:
            c1 -= 1
        indices = 0
        if c0 == c1:  # both zero: black, all index 0
            return struct.pack("<HHI", c0, c1, 0)
        return struct.pack("<HHI", c0, c1, indices)
    pal = _palette(c0, c1)
    indices = 0
    for i, p in enumerate(px):
        best = min(range(4), key=lambda k: (p[0] - pal[k][0]) ** 2
                   + (p[1] - pal[k][1]) ** 2 + (p[2] - pal[k][2]) ** 2)
        indices |= best << (2 * i)
    return struct.pack("<HHI", c0, c1, indices)


def encode_dxt3(w: int, h: int, rgba: bytes) -> bytes:
    """DXT3 (BC2), no mipmaps, no header: what the game's .prs graffiti
    texture holds. Top row first, blocks left to right."""
    if w % 4 or h % 4:
        raise Refusal("Graffiti canvases are a multiple of 4 pixels; this one is not.")
    out = bytearray()
    for by in range(0, h, 4):
        for bx in range(0, w, 4):
            px = []
            for y in range(4):
                i = ((by + y) * w + bx) * 4
                for x in range(4):
                    j = i + x * 4
                    px.append((rgba[j], rgba[j + 1], rgba[j + 2], rgba[j + 3]))
            alpha = 0
            for i, p in enumerate(px):
                alpha |= ((p[3] * 15 + 127) // 255) << (4 * i)
            out += struct.pack("<Q", alpha)
            out += _colour_block(px)
    return bytes(out)


def decode_dxt3(w: int, h: int, data: bytes) -> bytes:
    """The reverse, for checks and previews."""
    out = bytearray(w * h * 4)
    pos = 0
    for by in range(0, h, 4):
        for bx in range(0, w, 4):
            alpha = struct.unpack("<Q", data[pos:pos + 8])[0]
            c0, c1, idx = struct.unpack("<HHI", data[pos + 8:pos + 16])
            pos += 16
            pal = _palette(c0, c1)
            for i in range(16):
                x, y = bx + i % 4, by + i // 4
                o = (y * w + x) * 4
                r, g, b = pal[(idx >> (2 * i)) & 3]
                a = ((alpha >> (4 * i)) & 15) * 17
                out[o:o + 4] = bytes((r, g, b, a))
    return bytes(out)


def encode_tga(w: int, h: int, rgba: bytes) -> bytes:
    """Uncompressed 32-bit TGA, 8 alpha bits, rows bottom first: the
    plain TGA the game's .grf preview is."""
    header = struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, w, h, 32, 8)
    body = bytearray()
    for y in range(h - 1, -1, -1):
        row = rgba[y * w * 4:(y + 1) * w * 4]
        for i in range(0, len(row), 4):
            body += bytes((row[i + 2], row[i + 1], row[i], row[i + 3]))
    return header + bytes(body)


def pack_summary(pack: Pack) -> str:
    files = pack.library_files or pack.card_files
    n = len(files)
    return f"{n} file{'' if n == 1 else 's'} · {human_bytes(pack.size)}"
