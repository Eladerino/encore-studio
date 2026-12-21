"""Zip safety for individual track imports.

Studio stages data. It never installs code, so executables, scripts and
NROs are refused outright, along with nested archives and anything v1
does not understand. Every refusal names the entry and the reason.
A zip is transport only; Encore does not read zips. Zip has no hardlink
entry type, so hardlinks cannot arrive this way; symbolic links and
non-plain file types are refused by mode.
"""
from __future__ import annotations

import re
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .common import (JOINED_TRACKS_GATED, RESERVED_NAMES, Refusal,
                     conflict_key, is_within, name_problem)

MAX_ENTRIES = 512
MAX_TOTAL_BYTES = 1024 * 1024 * 1024
MAX_ENTRY_BYTES = 512 * 1024 * 1024
MAX_RATIO = 200
RATIO_FLOOR_BYTES = 1024 * 1024
MAX_DEPTH = 4

CODE_EXTENSIONS = {
    ".exe", ".dll", ".com", ".scr", ".msi", ".bat", ".cmd", ".ps1", ".vbs",
    ".js", ".jse", ".wsf", ".sh", ".bash", ".zsh", ".py", ".pl", ".rb",
    ".php", ".jar", ".class", ".so", ".dylib", ".elf", ".bin", ".nro",
    ".nsp", ".xci", ".kip", ".sys", ".drv", ".ocx", ".cpl", ".hta", ".lnk",
    ".reg", ".app", ".deb", ".rpm", ".apk",
}
ARCHIVE_EXTENSIONS = {
    ".zip", ".7z", ".rar", ".tar", ".gz", ".bz2", ".xz", ".zst", ".cab",
    ".iso", ".img", ".dmg",
}
RESERVED = RESERVED_NAMES  # shared rule, kept name for importers


@dataclass(frozen=True)
class ArchiveRefusal:
    entry: str
    reason: str

    def __str__(self) -> str:
        return f"{self.entry}: {self.reason}"


@dataclass(frozen=True)
class ArchiveReport:
    path: Path
    entries: tuple[str, ...]
    total_bytes: int
    refusals: tuple[ArchiveRefusal, ...]

    @property
    def ok(self) -> bool:
        return not self.refusals


def _understood(name: str) -> bool:
    # V1 zips carry individual ADX tracks only. Graffiti pack import is
    # cut (PNG art is added individually) and joined tracks are gated,
    # so PNG and mix recipes get their own refusals below.
    return name.lower().endswith(".adx")


def inspect_zip(path: str | Path, max_total_bytes: int = MAX_TOTAL_BYTES,
                max_entry_bytes: int = MAX_ENTRY_BYTES) -> ArchiveReport:
    p = Path(path)
    refusals: list[ArchiveRefusal] = []
    names: list[str] = []
    total = 0
    try:
        zf = zipfile.ZipFile(p)
    except (OSError, zipfile.BadZipFile) as exc:
        return ArchiveReport(p, (), 0, (ArchiveRefusal(p.name, f"not a readable zip ({exc})"),))
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            refusals.append(ArchiveRefusal(
                p.name, f"{len(infos)} entries is more than Studio will import at once"))
        seen: dict[str, str] = {}
        file_keys: dict[str, str] = {}
        folder_keys: dict[str, str] = {}
        for info in infos:
            name = info.filename
            # zipfile rewrites backslashes to forward slashes on Windows
            # (and truncates at a null byte everywhere) when it builds
            # filename, so checking filename alone means the backslash
            # rule below can never fire on the platform it exists for:
            # a stored "folder\song.adx" would arrive as the clean
            # "folder/song.adx" and be accepted. orig_filename keeps
            # the central-directory name as stored, so judge that name
            # whenever it carries a backslash or a null byte.
            stored = getattr(info, "orig_filename", "") or name
            if "\\" in stored or "\x00" in stored:
                name = stored
            names.append(name)
            total += info.file_size

            def refuse(reason: str) -> None:
                refusals.append(ArchiveRefusal(name or "(empty name)", reason))

            if not name:
                refuse("empty entry name")
                continue
            if "\\" in name:
                refuse("backslashes in a zip path are ambiguous on Windows")
                continue
            if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                refuse("absolute paths are never imported")
                continue
            if any(ord(c) < 32 for c in name):
                refuse("control characters in the name")
                continue
            parts = [x for x in name.split("/") if x != ""]
            if ".." in parts:
                refuse("path traversal (..) would write outside the target folder")
                continue
            if "." in parts:
                refuse("dot path components are not imported")
                continue
            if len(parts) > MAX_DEPTH:
                refuse(f"nested deeper than {MAX_DEPTH} folders")
            mode = (info.external_attr >> 16) & 0xFFFF
            if mode and stat.S_ISLNK(mode):
                refuse("symbolic links are never imported")
                continue
            # Many zip writers store permissions with no file type bits.
            if stat.S_IFMT(mode) and not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                refuse("not a plain file or folder (links and devices are refused)")
                continue
            if info.flag_bits & 0x1:
                refuse("encrypted entries cannot be checked, so they are not imported")
                continue
            problem = next((name_problem(part) for part in parts
                            if name_problem(part)), None)
            if problem:
                refuse(problem)
                continue
            key = conflict_key(name.rstrip("/"))
            if key in seen:
                refuse(f"same path as {seen[key]} once capital letters are ignored "
                       "or Unicode spelling is ignored, which is how a card may see it")
                continue
            seen[key] = name
            for depth in range(1, len(parts)):
                folder_keys.setdefault(conflict_key("/".join(parts[:depth])),
                                       name)
            if info.is_dir():
                folder_keys.setdefault(key, name)
                continue
            file_keys[key] = name
            low = name.lower()
            suffix = "." + low.rsplit(".", 1)[-1] if "." in low.rsplit("/", 1)[-1] else ""
            if suffix in CODE_EXTENSIONS:
                refuse("Studio stages data, never code, so executables, scripts "
                       "and NROs are refused")
                continue
            if suffix in ARCHIVE_EXTENSIONS:
                refuse("archives inside archives are not imported")
                continue
            leaf = low.rsplit("/", 1)[-1]
            if leaf == "mix.txt" or leaf.endswith(".mix.txt"):
                refuse("a mix recipe is not imported from a zip; join "
                       "songs in Studio with Join songs instead")
                continue
            if low.endswith(".png"):
                refuse("graffiti pack import is not in this version; "
                       "add PNG art individually in graffiti prep")
                continue
            if not _understood(name):
                refuse("not a file type Studio v1 understands "
                       "(individual ADX tracks only)")
                continue
            if info.file_size > max_entry_bytes:
                refuse(f"{info.file_size} bytes is absurd for one staged file")
            if (info.file_size > RATIO_FLOOR_BYTES and info.compress_size > 0
                    and info.file_size / info.compress_size > MAX_RATIO):
                refuse("decompression ratio looks like a zip bomb, not audio or art")
        # A name used as both a file and a folder ("a.adx" beside
        # "a.adx/b.adx") cannot be extracted: one would block the other.
        for key in sorted(set(file_keys) & set(folder_keys)):
            refusals.append(ArchiveRefusal(
                file_keys[key], f"the same name is also a folder in this zip "
                f"({folder_keys[key]}), so it cannot be unpacked"))
    if total > max_total_bytes:
        refusals.append(ArchiveRefusal(
            p.name, f"{total} bytes unpacked is more than Studio will import at once"))
    return ArchiveReport(p, tuple(names), total, tuple(refusals))


def extract_zip_safely(path: str | Path, destination: str | Path) -> list[Path]:
    """Extract only a fully clean zip, into a new or empty folder."""
    report = inspect_zip(path)
    if not report.ok:
        raise Refusal("This zip was not imported. " +
                      "; ".join(str(r) for r in report.refusals),
                      code="unsafe_archive")
    dest = Path(destination)
    if dest.exists() and any(dest.iterdir()):
        raise Refusal("The import folder is not empty, so nothing was extracted.",
                      code="destination_not_empty")
    dest.mkdir(parents=True, exist_ok=True)
    written = []
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            target = dest / Path(info.filename)
            if not is_within(target, dest):
                raise Refusal(f"{info.filename}: would write outside the import folder.",
                              code="unsafe_archive")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
            written.append(target)
    return written
