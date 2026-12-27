"""Save copies: JSRF Encore's saves, copied to the PC before every change.

Where the saves are, from JSRF Encore's own Switch code at the v0.6.0
freeze (port/switch/jsrf_switch.c and src/kernel/kernel_path.c): the
title folder switch/jsrf-encore holds settings and options.txt; the
game's own save drives map into the save/ folder, T: to save/TitleData
and U: to save/UserData; and game/UDATA in the game folder is kept too.
Those five are the save-bearing set, and Studio copies all of them. The
rest of save/ (Cache, SystemData and the partition images Encore empties
at every start) is engine scratch, so it is not copied.

Studio copies the save-bearing set whole to the PC library under
save-copies/, keeping the card's own relative paths, with a SHA-256
manifest, and reads every copy back before it calls the copy done. A
copy is made before every change Studio makes to the card, including
recovery, and on request. Studio never writes saves back to the card:
putting a copy back is a step the player does by hand, with the steps
shown in the app.
"""
from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .common import Refusal, sha256_file
from .detection import Layout

SAVE_COPIES = "save-copies"
UDATA = "UDATA"
SETTINGS = "settings"
OPTIONS = "options.txt"
SAVE_DIR = "save"
SAVE_DRIVES = ("TitleData", "UserData")
MAX_SAVE_BYTES = 512 * 1024 * 1024
MAX_SAVE_FILES = 20000
MANIFEST = "save-copy.json"
FORMAT = "encore-studio-save-copy"


@dataclass(frozen=True)
class SaveCopy:
    path: Path
    created_utc: str
    reason: str
    files: int
    size: int
    complete: bool


def _unreadable(what: str, exc: OSError) -> Refusal:
    return Refusal(f"Studio could not read {what} on the card ({exc}), "
                   "so no save copy was made and nothing was changed. "
                   "Check the card and try again.", code="save_unreadable")


def _child(folder: Path, name: str, strict: bool = False) -> Path | None:
    """The child named name, matched without case, as FAT does.

    With strict, a folder that cannot be listed refuses instead of
    reading as "not there": a save copy must never call itself
    complete over a folder it could not see."""
    try:
        for entry in folder.iterdir():
            if entry.name.lower() == name.lower():
                return entry
    except OSError as exc:
        if strict:
            raise _unreadable(folder.name or str(folder), exc)
        return None
    return None


def save_sources(layout: Layout, strict: bool = False) -> list[tuple[str, Path]]:
    """The save-bearing items present on the card, as (card-relative
    name, path) pairs in a fixed order. Folders: game/UDATA,
    save/TitleData, save/UserData. Files: settings, options.txt. An
    item that is missing, or is a link, is left out."""
    found: list[tuple[str, Path]] = []

    def folder(parent: Path | None, name: str, rel: str) -> None:
        if parent is None or not parent.is_dir() or parent.is_symlink():
            return
        p = _child(parent, name, strict)
        if p is not None and not p.is_symlink() and p.is_dir():
            found.append((rel, p))

    folder(layout.game_data_dir, UDATA, f"game/{UDATA}")
    save = _child(layout.game_dir, SAVE_DIR, strict)
    for drive in SAVE_DRIVES:
        folder(save, drive, f"{SAVE_DIR}/{drive}")
    for name in (SETTINGS, OPTIONS):
        p = _child(layout.game_dir, name, strict)
        if p is not None and not p.is_symlink() and p.is_file():
            found.append((name, p))
    return found


def _walk(udata: Path) -> list[Path]:
    files: list[Path] = []
    def onerror(exc: OSError) -> None:
        # os.walk skips a folder it cannot list unless told otherwise;
        # a skipped folder would leave saves out of a copy that then
        # reads back as complete.
        raise _unreadable(Path(exc.filename or udata).name, exc)

    for root, dirs, names in os.walk(udata, onerror=onerror,
                                     followlinks=False):
        base = Path(root)
        for d in list(dirs):
            if (base / d).is_symlink():
                raise Refusal(f"{d} in your saves is a link, so Studio will "
                              "not copy through it. Nothing was changed.",
                              code="save_link")
        for n in names:
            p = base / n
            if p.is_symlink():
                raise Refusal(f"{n} in your saves is a link, so Studio will "
                              "not copy through it. Nothing was changed.",
                              code="save_link")
            files.append(p)
            if len(files) > MAX_SAVE_FILES:
                raise Refusal("There are far more files in your saves than "
                              "saves need, so Studio stopped before copying. "
                              "Nothing was changed.", code="save_too_many")
    return sorted(files)


def copy_saves(layout: Layout, reason: str = "Copied on request") -> SaveCopy | None:
    """Copy the save-bearing set to the PC library and read it back.

    Returns None when the card has none of it yet, which is normal
    before the first start. Refuses, having removed its own partial
    copy, when anything cannot be copied or read back, so a change that
    needs a copy first does not go ahead."""
    sources = save_sources(layout, strict=True)
    if not sources:
        return None
    pairs: list[tuple[Path, Path]] = []
    empty_dirs: list[Path] = []
    for rel, src in sources:
        if src.is_dir():
            files = _walk(src)
            pairs += [(p, Path(rel) / p.relative_to(src)) for p in files]
            if not files:
                empty_dirs.append(Path(rel))
        else:
            pairs.append((src, Path(rel)))
        if len(pairs) > MAX_SAVE_FILES:
            raise Refusal("There are far more files in your saves than "
                          "saves need, so Studio stopped before copying. "
                          "Nothing was changed.", code="save_too_many")
    try:
        total = sum(p.stat().st_size for p, _ in pairs)
    except OSError as exc:
        raise _unreadable(Path(exc.filename or "a save file").name, exc)
    if total > MAX_SAVE_BYTES:
        raise Refusal("Your saves come to more than 512 MB, far more than "
                      "Encore's saves should be, so Studio stopped before "
                      "copying. Nothing was changed.", code="save_too_big")
    stamp = time.strftime("%Y-%m-%d_%H%M%S", time.gmtime())
    root = layout.library_dir / SAVE_COPIES
    dest = root / f"{stamp}_{uuid.uuid4().hex[:6]}"
    partial = root / f".partial-{dest.name}"
    entries = []
    try:
        partial.mkdir(parents=True)
        for src, rel in pairs:
            digest = sha256_file(src)
            out = partial / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, out)
            if sha256_file(out) != digest:
                raise Refusal(f"The copy of {rel.as_posix()} did not read back "
                              "the same, so no save copy was kept. Nothing "
                              "was changed.", code="save_readback")
            entries.append({"path": rel.as_posix(), "size": out.stat().st_size,
                            "sha256": digest})
        for rel in empty_dirs:
            (partial / rel).mkdir(parents=True, exist_ok=True)
        created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        manifest = {"format": FORMAT, "format_version": 2,
                    "created_utc": created, "reason": reason,
                    "found": [rel for rel, _ in sources],
                    "files": entries}
        (partial / MANIFEST).write_text(json.dumps(manifest, indent=1),
                                        encoding="utf-8")
        os.replace(partial, dest)
    except OSError as exc:
        shutil.rmtree(partial, ignore_errors=True)
        raise Refusal(f"Studio could not copy your saves ({exc.strerror or exc}), "
                      "so nothing was changed.", code="save_copy_failed")
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return SaveCopy(dest, created, reason, len(entries),
                    sum(e["size"] for e in entries), True)


def check_save_copy(path: Path) -> tuple[bool, str]:
    """Read a save copy back against its manifest."""
    try:
        data = json.loads((path / MANIFEST).read_text(encoding="utf-8"))
        if data.get("format") != FORMAT:
            return False, "not a Studio save copy"
        for e in data["files"]:
            f = path / e["path"]
            if not f.is_file() or f.stat().st_size != e["size"] or sha256_file(f) != e["sha256"]:
                return False, f"{e['path']} has changed or is missing"
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return False, f"its record cannot be read ({exc})"
    return True, "every file matches its record"


def list_save_copies(layout: Layout) -> list[SaveCopy]:
    root = layout.library_dir / SAVE_COPIES
    out: list[SaveCopy] = []
    if not root.is_dir():
        return out
    for d in sorted(root.iterdir(), reverse=True):
        if d.name.startswith(".") or not d.is_dir() or d.is_symlink():
            continue
        try:
            data = json.loads((d / MANIFEST).read_text(encoding="utf-8"))
            files = data["files"]
            out.append(SaveCopy(d, data["created_utc"], data.get("reason", ""),
                                len(files), sum(int(e["size"]) for e in files), True))
        except (OSError, ValueError, KeyError, TypeError):
            out.append(SaveCopy(d, "", "record unreadable", 0, 0, False))
    return out


PUT_BACK_STEPS = (
    "To put a save copy back by hand: turn the Switch off and put the SD "
    "card in your PC. The save copy's folder mirrors switch/jsrf-encore on "
    "the card. Copy each of these that the copy holds over the same place "
    "on the card: game/UDATA, save/TitleData and save/UserData (your "
    "saves), and settings and options.txt if you want your settings and "
    "options back too. Copy all of the save folders from one copy, never "
    "mix copies. Studio does not write saves to the card itself.")

PUT_BACK_STEPS_INSTALL = (
    "To put a save copy back by hand: close Encore first. The save "
    "copy's folder mirrors the install folder. Copy each of these "
    "that the copy holds over the same place in the install folder: "
    "game/UDATA, save/TitleData and save/UserData (your saves), and "
    "settings and options.txt if you want your settings and options "
    "back too. Copy all of the save folders from one copy, never "
    "mix copies. Studio does not write saves to the install itself.")


def put_back_steps(layout) -> str:
    """The put-back steps worded for the target layout."""
    if getattr(layout, "kind", "card") == "install":
        return PUT_BACK_STEPS_INSTALL
    return PUT_BACK_STEPS
