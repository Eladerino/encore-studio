"""Shared small helpers for the Encore Studio core.

Standard library only. No network, no telemetry, no account.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path


class Refusal(Exception):
    """A plain-words refusal. The message is safe to show to a user."""

    def __init__(self, message: str, code: str = "refused"):
        super().__init__(message)
        self.code = code
        self.message = message


class DriftRefusal(Refusal):
    def __init__(self, message: str):
        super().__init__(message, code="drift")


class GatedRefusal(Refusal):
    def __init__(self, message: str):
        super().__init__(message, code="gated")


# Joined tracks, Dec 18, 2026: built. Studio renders the chosen songs
# into one crossfaded ADX (converter.render_joined_track), capped at 30
# minutes until a long one has been played on a Switch.
# Joined tracks stay switched off in the app until a console run proves
# how long a joined track can safely be (the accepted v1 cut). The join
# code stays in the core for that run; only the app's way in is closed.
JOINED_TRACKS_ENABLED = False
JOINED_TRACKS_GATED = (
    "Join songs is switched off for now. It crossfades several songs into "
    "one track, and it opens once a joined track has been played on a "
    "Switch and a safe length is known. Until then, add songs one by one.")
JOINED_TRACKS_NOTE = JOINED_TRACKS_GATED

# About text only. There is no updater in the core: no download, no
# player-supplied update file, and no write to app files.
MANUAL_UPDATE_ABOUT_TEXT = (
    "Studio does not update JSRF Encore. To update, follow the "
    "instructions that come with the Encore release and replace only "
    "the files those instructions name. Keep your game, saves and "
    "options, and do not extract a whole release over your Encore "
    "folder unless that release tells you to.")


def ascii_fold(name: str) -> str:
    """ASCII case fold, matching the folder scan sort described in records.

    Non-ASCII characters are left alone, as they are in the scan.
    """
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in name)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def find_child(parent: Path, wanted: str) -> Path | None:
    """Find a direct child by ASCII case-folded name, or None."""
    if not parent.is_dir():
        return None
    target = ascii_fold(wanted)
    try:
        entries = list(parent.iterdir())
    except OSError:
        return None
    # Prefer an exact spelling match when a case-sensitive filesystem
    # somehow holds both.
    for entry in entries:
        if entry.name == wanted:
            return entry
    for entry in entries:
        if ascii_fold(entry.name) == target:
            return entry
    return None


def is_within(path: Path, parent: Path) -> bool:
    """True when path is parent or under it, symlinks resolved where the
    filesystem allows, so a link cannot walk a target out of its root."""
    try:
        Path(path).resolve(strict=False).relative_to(
            Path(parent).resolve(strict=False))
        return True
    except (ValueError, OSError, RuntimeError):
        return False


def human_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} bytes"
    units = ["KB", "MB", "GB", "TB"]
    value = float(n)
    for unit in units:
        value /= 1024.0
        if value < 1024.0 or unit == units[-1]:
            return f"{value:.1f} {unit}"
    return f"{n} bytes"


# One shared name rule for every path Studio may create or import.
# NFC plus casefold is a portable approximation to Windows and card
# folding, not proof of either. It catches the Unicode collisions the
# old ASCII fold missed (for example capital and small A with diaeresis,
# and composed versus decomposed spellings) and refuses them rather
# than guessing which file a filesystem would pick.
RESERVED_NAMES = ({"con", "prn", "aux", "nul", "clock$"}
                  | {f"com{i}" for i in range(10)}
                  | {f"lpt{i}" for i in range(10)}
                  | {f"{base}{sup}" for base in ("com", "lpt")
                     for sup in ("¹", "²", "³")})
_INVALID_CHARS = set('<>:"|?*')
_SHORT_ALIAS = re.compile(r"^[^.]{1,6}~[0-9](\..*)?$")


def conflict_key(name: str) -> str:
    """Collision key for names and slash paths: NFC, then casefold."""
    return unicodedata.normalize("NFC", name).casefold()


def normalize_new_name(name: str) -> str:
    return unicodedata.normalize("NFC", name)


def name_problem(name: str, *, suffix: str | None = None,
                 max_bytes: int | None = None,
                 flat_reason: str = "names go in the folder flat, with no subfolders") -> str | None:
    """Plain reason one path component is unsafe to create, or None."""
    if not isinstance(name, str) or not name or name in (".", ".."):
        return "the file name is empty"
    if "/" in name or "\\" in name:
        return flat_reason
    if any(ord(c) < 32 or ord(c) == 127 or 0x80 <= ord(c) <= 0x9F
           or c in "\u2028\u2029" for c in name):
        return "control characters in the name"
    bad = sorted(set(name) & _INVALID_CHARS)
    if bad:
        return ("the name contains " + " ".join(bad) +
                ", which Windows and cards do not allow in a file name")
    if name != name.rstrip(". "):
        return "a name ending in a dot or space breaks on Windows and cards"
    stem = conflict_key(name).split(".", 1)[0]
    if stem in RESERVED_NAMES:
        return "reserved device name"
    if _SHORT_ALIAS.match(name):
        return ("the name looks like an old 8.3 short alias, which can "
                "address a different file on Windows")
    if suffix is not None:
        if len(name) <= len(suffix) or not name.casefold().endswith(suffix):
            return f"the name must end in {suffix}, with something before it"
    if max_bytes is not None:
        nbytes = len(name.encode("utf-8"))
        if nbytes > max_bytes:
            return (f"the file name is {nbytes} bytes; Encore only lists "
                    f"names of at most {max_bytes} bytes, including .adx")
    return None
