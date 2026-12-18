"""Save copies: JSRF Encore's saves, copied to the PC before every change.

Where the saves are, from JSRF Encore's own Switch code
(port/switch/jsrf_switch.c and its README, Dec 18, 2026): the game keeps
its save files in the game folder, under UDATA, as an Xbox does, so on
the card that is switch/jsrf-encore/game/UDATA. Encore's settings are
the one file switch/jsrf-encore/settings. The save/ folder beside them
holds only engine scratch (disk images Encore empties at every start,
and a shader cache), so it is not copied.

Studio reads only UDATA and the settings file here. It copies them whole
to the PC library under save-copies/, with a SHA-256 manifest, and reads
every copy back before it calls the copy done. A copy is made before
every change Studio makes to the card, and on request. Studio never
writes saves back to the card: putting a copy back is a step the player
does by hand, with the steps shown in the app.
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


def _child(folder: Path, name: str) -> Path | None:
    """The child named name, matched without case, as FAT does."""
    try:
        for entry in folder.iterdir():
            if entry.name.lower() == name.lower():
                return entry
    except OSError:
        return None
    return None


def save_sources(layout: Layout) -> tuple[Path | None, Path | None]:
    """(UDATA folder, settings file), each None when it is not there."""
    game = layout.game_data_dir
    udata = _child(game, UDATA) if game.is_dir() else None
    if udata is not None and (udata.is_symlink() or not udata.is_dir()):
        udata = None
    settings = _child(layout.game_dir, SETTINGS)
    if settings is not None and (settings.is_symlink() or not settings.is_file()):
        settings = None
    return udata, settings


def _walk(udata: Path) -> list[Path]:
    files: list[Path] = []
    for root, dirs, names in os.walk(udata, followlinks=False):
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
                raise Refusal("There are far more files in UDATA than saves "
                              "need, so Studio stopped before copying. "
                              "Nothing was changed.", code="save_too_many")
    return sorted(files)


def copy_saves(layout: Layout, reason: str = "Copied on request") -> SaveCopy | None:
    """Copy UDATA and settings to the PC library and read them back.

    Returns None when the card has no saves yet (no UDATA and no
    settings), which is normal before the first play. Refuses, having
    removed its own partial copy, when anything cannot be copied or read
    back, so a change that needs a copy first does not go ahead."""
    udata, settings = save_sources(layout)
    if udata is None and settings is None:
        return None
    files = _walk(udata) if udata is not None else []
    total = sum(p.stat().st_size for p in files) + (
        settings.stat().st_size if settings is not None else 0)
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
        pairs = [(p, Path(UDATA) / p.relative_to(udata)) for p in files]
        if settings is not None:
            pairs.append((settings, Path(SETTINGS)))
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
        if udata is not None and not files:
            (partial / UDATA).mkdir(exist_ok=True)
        created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        manifest = {"format": FORMAT, "format_version": 1,
                    "created_utc": created, "reason": reason,
                    "udata_found": udata is not None,
                    "settings_found": settings is not None,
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
    "card in your PC. In the save copy's folder, copy the UDATA folder over "
    "switch/jsrf-encore/game/UDATA on the card, and the settings file over "
    "switch/jsrf-encore/settings if you want your settings back too. Studio "
    "does not write saves to the card itself.")
