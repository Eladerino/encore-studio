"""Consumer for the generated JSRF Encore package manifest.

Contract, from the JSRF side record of Dec 17, 2026: the release staging
writes switch/jsrf-encore/package-manifest.json, build-side text with no
NRO change. Format "jsrf-encore-package-manifest", format_version 1, an
explicit version, a plain-words note, and entries sorted by zip path.
Each entry has path (as in the zip, switch/jsrf-encore/...), role, type,
size and sha256. Roles are nro, options, readme, license, notice,
licenses, game-dir and manifest. The manifest self-entry has null size
and hash, because a file cannot contain its own hash. The game/
directory entry has a trailing slash and null size and hash.

No entry count is hard-coded here, ever. The current drytest count is a
fact about one package, not a rule; a licence added or removed in the
tree flows through the generator and through this consumer.

Integrity, not authenticity. A manifest inside the same package can
only say the files match the package they came in. It does not prove
where the package came from, and nothing here says otherwise.

The player's game is never read or hashed. The game/ folder is checked
for existence only and never listed, own-game paths in a manifest are
refused before any file is opened, and extra files are reported by name
only and never hashed. The only hashing call in this module sits behind
that guard. Normal runtime extras, saves, custom tracks, logs and the
like, are informational extras, not corruption. options.txt is the
player's to change, so a changed or missing options file is an expected
change, not a failure.

Decisions where the record leaves room, stated plainly:
- Type literals are "file" and "directory". The record names a type
  field and a directory entry without spelling the literals, so this is
  the one line to confirm against the generator.
- Non-null size or hash on the self-entry or the game/ entry is refused.
  The generator writes nulls, so anything else is not this format.
- Unsorted entries are tolerated and flagged as a warning, not refused:
  order carries no integrity meaning, but a hand-edited manifest should
  be visible.
- Exact package approval and which freeze SHA ships are JSRF side
  matters. They do not block this consumer, which checks whatever
  manifest is in front of it.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .common import (Refusal, ascii_fold, conflict_key, find_child,
                     name_problem, sha256_file)

MANIFEST_NAME = "package-manifest.json"
MANIFEST_FORMAT = "jsrf-encore-package-manifest"
MANIFEST_FORMAT_VERSION = 1
PATH_PREFIX = "switch/jsrf-encore/"
ROLES = ("nro", "options", "readme", "license", "notice", "licenses",
         "game-dir", "manifest")
TYPES = ("file", "directory")
_TOP_KEYS = {"format", "format_version", "version", "note", "entries"}
_ENTRY_KEYS = {"path", "role", "type", "size", "sha256"}
_SHA = re.compile(r"^[0-9a-f]{64}$")
# Runtime areas reported as one informational extra each, never listed
# inside and never hashed. game/ is handled separately and stricter.
_RUNTIME_DIRS = {"save": "your saves", "custom_tracks": "your custom tracks"}


@dataclass(frozen=True)
class ManifestEntry:
    path: str          # as in the zip, switch/jsrf-encore/...
    role: str
    type: str          # "file" or "directory"
    size: int | None
    sha256: str | None

    @property
    def relative(self) -> str:
        """Path inside the game folder, trailing slash kept."""
        return self.path[len(PATH_PREFIX):]


@dataclass(frozen=True)
class PackageManifest:
    version: str
    note: str
    entries: tuple[ManifestEntry, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ManifestFinding:
    path: str
    detail: str
    role: str | None = None


@dataclass
class ManifestResult:
    version: str
    matched: tuple[ManifestFinding, ...] = ()
    missing: tuple[ManifestFinding, ...] = ()
    changed: tuple[ManifestFinding, ...] = ()
    expected_changes: tuple[ManifestFinding, ...] = ()
    extra: tuple[ManifestFinding, ...] = ()
    refused: tuple[ManifestFinding, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """Shipped files match. Extras and expected changes do not fail
        this: a played card is supposed to hold more than the package."""
        return not (self.missing or self.changed or self.refused)

    @property
    def message(self) -> str:
        if self.ok:
            text = (f"The shipped files match the package they came in "
                    f"(version {self.version} in the manifest).")
        else:
            parts = []
            for label, items in (("missing", self.missing),
                                 ("changed", self.changed),
                                 ("refused", self.refused)):
                if items:
                    parts.append(f"{len(items)} {label}")
            text = ("The shipped files do not all match the package they "
                    f"came in: {', '.join(parts)}.")
        text += (" This is an integrity check only. It does not prove "
                 "where the package came from. Your game was not read.")
        return text


# A manifest lists file paths and hashes; even a very large package
# stays far below this.
MAX_MANIFEST_BYTES = 8 * 1024 * 1024


def _path_problem(path) -> str | None:
    if not isinstance(path, str) or not path:
        return "path is not a non-empty string"
    if "\\" in path:
        return "backslashes are not zip paths"
    if path.startswith("/") or re.match(r"^[A-Za-z]:", path):
        return "absolute paths are never in a package manifest"
    if any(ord(c) < 32 for c in path):
        return "control characters in the path"
    if not path.startswith(PATH_PREFIX) or path == PATH_PREFIX:
        return f"path is outside {PATH_PREFIX}"
    body = path[:-1] if path.endswith("/") else path
    for part in body.split("/"):
        if part in ("", ".", ".."):
            return "empty, dot or traversal component in the path"
        problem = name_problem(part)
        if problem:
            return problem + " in the path"
    return None


def parse_package_manifest(text: str) -> PackageManifest:
    """Parse and structurally check one manifest. Raises Refusal naming
    every structural problem; reads no package file."""
    try:
        data = json.loads(text)
    except RecursionError:
        raise Refusal("The package manifest is nested far too deeply to be "
                      "a manifest. Nothing was checked against it.",
                      code="manifest_invalid")
    except ValueError as exc:
        raise Refusal(f"The package manifest is not readable JSON ({exc}). "
                      "Nothing was checked against it.", code="manifest_invalid")
    problems: list[str] = []
    if not isinstance(data, dict):
        raise Refusal("The package manifest is not a JSON object. Nothing "
                      "was checked against it.", code="manifest_invalid")
    if set(data) != _TOP_KEYS:
        problems.append(f"top-level keys are {sorted(data)}, not "
                        f"{sorted(_TOP_KEYS)}")
    if data.get("format") != MANIFEST_FORMAT:
        problems.append(f"format is {data.get('format')!r}, not "
                        f"{MANIFEST_FORMAT!r}, so this Studio does not "
                        "understand it")
    version = data.get("format_version")
    if (not isinstance(version, int) or isinstance(version, bool)
            or version != MANIFEST_FORMAT_VERSION):
        problems.append(f"format_version is {version!r}; this Studio "
                        f"understands version {MANIFEST_FORMAT_VERSION} only")
    if not isinstance(data.get("version"), str) or not data["version"].strip():
        problems.append("version is missing or empty")
    if not isinstance(data.get("note"), str) or not data["note"].strip():
        problems.append("note is missing or empty")
    raw_entries = data.get("entries")
    if not isinstance(raw_entries, list) or not raw_entries:
        problems.append("entries is missing or empty")
        raw_entries = []

    entries: list[ManifestEntry] = []
    seen: dict[str, str] = {}
    for i, raw in enumerate(raw_entries):
        label = raw.get("path") if isinstance(raw, dict) else f"entry {i}"
        if not isinstance(raw, dict) or set(raw) != _ENTRY_KEYS:
            problems.append(f"{label}: entry keys are not {sorted(_ENTRY_KEYS)}")
            continue
        path, role, kind = raw["path"], raw["role"], raw["type"]
        size, digest = raw["size"], raw["sha256"]
        problem = _path_problem(path)
        if problem:
            problems.append(f"{label}: {problem}")
            continue
        if role not in ROLES:
            problems.append(f"{path}: role {role!r} is not one of {', '.join(ROLES)}")
            continue
        if kind not in TYPES:
            problems.append(f"{path}: type {kind!r} is not file or directory")
            continue
        key = conflict_key(path)
        if key in seen:
            problems.append(f"{path}: duplicate of {seen[key]} once capital "
                            "letters are folded, which a card does not tell apart")
            continue
        seen[key] = path
        relative = path[len(PATH_PREFIX):]
        if role == "game-dir":
            if path != PATH_PREFIX + "game/" or kind != "directory":
                problems.append(f"{path}: the game-dir entry is the game/ "
                                "directory, trailing slash and all")
            if size is not None or digest is not None:
                problems.append(f"{path}: the game/ entry carries null size "
                                "and hash; your game is never hashed")
        elif role == "manifest":
            if path != PATH_PREFIX + MANIFEST_NAME or kind != "file":
                problems.append(f"{path}: the manifest entry is {MANIFEST_NAME} itself")
            if size is not None or digest is not None:
                problems.append(f"{path}: the manifest self-entry carries null "
                                "size and hash, because a file cannot contain "
                                "its own hash")
        else:
            if kind != "file" or path.endswith("/"):
                problems.append(f"{path}: role {role} is a file entry")
            if role == "licenses":
                if not relative.startswith("LICENSES/") or relative == "LICENSES/":
                    problems.append(f"{path}: licences entries live under LICENSES/")
            elif "/" in relative:
                problems.append(f"{path}: role {role} ships at the top of the "
                                "game folder")
            if not isinstance(size, int) or isinstance(size, bool) or size < 0:
                problems.append(f"{path}: size is not a non-negative whole number")
            if not isinstance(digest, str) or not _SHA.match(digest):
                problems.append(f"{path}: sha256 is not 64 lowercase hex characters")
        entries.append(ManifestEntry(path, role, kind, size, digest))

    roles = [e.role for e in entries]
    for required in ("manifest", "game-dir"):
        if roles.count(required) != 1:
            problems.append(f"there are {roles.count(required)} {required} "
                            "entries, not exactly one")
    if problems:
        raise Refusal("The package manifest does not match the format "
                      "Studio understands: " + "; ".join(problems) +
                      ". Nothing was checked against it.",
                      code="manifest_invalid")
    warnings = []
    paths = [e.path for e in entries]
    if paths != sorted(paths):
        warnings.append("entries are not sorted by zip path, as the "
                        "generator writes them, so this manifest may have "
                        "been edited by hand. The check still ran.")
    return PackageManifest(data["version"], data["note"], tuple(entries),
                           tuple(warnings))


def load_package_manifest(path: str | Path) -> PackageManifest:
    p = Path(path)
    try:
        with p.open("rb") as fh:
            raw = fh.read(MAX_MANIFEST_BYTES + 1)
    except OSError as exc:
        raise Refusal(f"Studio cannot read {p.name} ({exc.strerror or exc}).",
                      code="manifest_unreadable")
    if len(raw) > MAX_MANIFEST_BYTES:
        raise Refusal(f"{p.name} is far too large to be a package manifest. "
                      "Nothing was checked against it.",
                      code="manifest_invalid")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Refusal(f"{p.name} is not plain UTF-8 text. Nothing was "
                      "checked against it.", code="manifest_invalid")
    try:
        return parse_package_manifest(text)
    except OSError as exc:
        raise Refusal(f"Studio cannot read {p.name} ({exc.strerror or exc}).",
                      code="manifest_unreadable")


def _is_own_game(relative: str) -> bool:
    """Own-game paths, per the detection rules: the game/ folder,
    default.xbe, a disc image, or a Media folder anywhere."""
    parts = [ascii_fold(p) for p in relative.rstrip("/").split("/") if p]
    if not parts:
        return False
    leaf = parts[-1]
    return (parts[0] == "game" or "media" in parts or leaf == "default.xbe"
            or (len(leaf) > 4 and leaf.endswith(".iso")))


def _hash_shipped(relative: str, path: Path) -> str:
    """The only hashing call in this module, guarded."""
    if _is_own_game(relative):
        raise Refusal("Studio never reads or hashes your game.",
                      code="own_game")
    return sha256_file(path)


def _resolve(game_dir: Path, relative: str) -> Path | None:
    """Case-folded lookup, because a card does not tell capitals apart.
    A symlink anywhere on the way resolves to nothing checkable."""
    current = game_dir
    for part in relative.rstrip("/").split("/"):
        if current.is_symlink() or not current.is_dir():
            return None
        matches = [e for e in current.iterdir()
                   if ascii_fold(e.name) == ascii_fold(part)]
        if len(matches) != 1:
            exact = [e for e in matches if e.name == part]
            if len(exact) != 1:
                return None
            matches = exact
        current = matches[0]
    return current


def _extras(game_dir: Path, listed: set[str]) -> list[ManifestFinding]:
    """Unlisted names only. Nothing here is opened or hashed, game/ is
    never entered, and saves and custom tracks are one line each."""
    out: list[ManifestFinding] = []

    def walk(directory: Path, prefix: str) -> None:
        try:
            children = sorted(directory.iterdir(), key=lambda e: ascii_fold(e.name))
        except OSError:
            return
        for child in children:
            relative = f"{prefix}{child.name}"
            folded = ascii_fold(relative)
            if not prefix and ascii_fold(child.name) == "game":
                continue  # the player's game: existence was enough
            if not prefix and ascii_fold(child.name) in _RUNTIME_DIRS:
                out.append(ManifestFinding(
                    relative + "/",
                    _RUNTIME_DIRS[ascii_fold(child.name)] +
                    ", not part of the package and not a problem"))
                continue
            if _is_own_game(relative):
                out.append(ManifestFinding(
                    relative, "looks like game data, so Studio did not read it"))
                continue
            if child.is_dir() and not child.is_symlink():
                walk(child, relative + "/")
            elif folded not in listed:
                out.append(ManifestFinding(
                    relative, "not in the package manifest. Extra files on "
                    "a played card are normal; this is information, not "
                    "corruption"))

    if game_dir.is_dir():
        walk(game_dir, "")
    return out


def verify_manifest(manifest: PackageManifest,
                    game_dir: str | Path) -> ManifestResult:
    """Check a game folder against a parsed manifest. Reads shipped
    files only, and only after the own-game guard."""
    root = Path(game_dir)
    matched, missing, changed, expected, refused = [], [], [], [], []
    for entry in manifest.entries:
        relative = entry.relative
        finding = lambda detail: ManifestFinding(relative, detail, entry.role)
        if entry.role == "game-dir":
            game = find_child(root, "game")
            if game is not None and game.is_dir() and not game.is_symlink():
                matched.append(finding("the game folder is there. Its "
                                       "contents are yours and were not read"))
            else:
                missing.append(finding("the game folder is missing"))
            continue
        if _is_own_game(relative):
            refused.append(finding("this entry points at game data, and "
                                   "Studio never reads or hashes your game"))
            continue
        found = _resolve(root, relative)
        if found is None or not found.is_file() or found.is_symlink():
            bucket = expected if entry.role == "options" else missing
            bucket.append(finding(
                "not there" + ("; options are yours, and the game can "
                               "write them again" if entry.role == "options"
                               else "")))
            continue
        if entry.role == "manifest":
            matched.append(finding("the manifest itself, which cannot "
                                   "contain its own hash"))
            continue
        size = found.stat().st_size
        if size != entry.size:
            detail = f"{size} bytes here, {entry.size} in the package"
        elif _hash_shipped(relative, found) != entry.sha256:
            detail = "same size, different contents from the package"
        else:
            matched.append(finding("matches the package"))
            continue
        if entry.role == "options":
            expected.append(finding(detail + "; options are yours to "
                                    "change, so this is expected"))
        else:
            changed.append(finding(detail))
    listed = {ascii_fold(e.relative.rstrip("/")) for e in manifest.entries}
    return ManifestResult(
        manifest.version, tuple(matched), tuple(missing), tuple(changed),
        tuple(expected), tuple(_extras(root, listed)), tuple(refused),
        manifest.warnings)


def verify_package_manifest(game_dir: str | Path,
                            manifest_path: str | Path | None = None) -> ManifestResult:
    """Load switch/jsrf-encore/package-manifest.json and check the folder."""
    root = Path(game_dir)
    path = Path(manifest_path) if manifest_path is not None else root / MANIFEST_NAME
    if manifest_path is None:
        found = find_child(root, MANIFEST_NAME)
        if found is None:
            raise Refusal(
                f"There is no {MANIFEST_NAME} in the Encore folder, so "
                "Studio can only do the warning-level check: presence, "
                "size and hash for support, with no version claimed.",
                code="manifest_missing")
        path = found
    return verify_manifest(load_package_manifest(path), root)


@dataclass(frozen=True)
class ManifestSummary:
    """One UI-ready answer, including the states that are not a result.

    state: "matched", "differences", "missing" (no manifest, the
    warning-level fallback) or "invalid" (a manifest Studio cannot
    believe). Integrity only in every state; the game is never read.
    """
    state: str
    detail: str
    version: str | None = None
    result: ManifestResult | None = None

    @property
    def ok(self) -> bool:
        return self.state == "matched"

    @property
    def counts(self) -> dict:
        if self.result is None:
            return {k: 0 for k in ("matched", "missing", "changed",
                                   "expected_changes", "extra", "refused")}
        return {k: len(getattr(self.result, k))
                for k in ("matched", "missing", "changed",
                          "expected_changes", "extra", "refused")}

    def rows(self) -> tuple[tuple[str, str, str], ...]:
        """(bucket, path, detail) for every finding, problems first.
        Extra and expected changes are information, not corruption,
        and their detail says so."""
        if self.result is None:
            return ()
        out = []
        for bucket in ("missing", "changed", "refused", "expected_changes",
                       "extra", "matched"):
            out.extend((bucket, f.path, f.detail)
                       for f in getattr(self.result, bucket))
        return tuple(out)


def manifest_summary(game_dir: str | Path,
                     manifest_path: str | Path | None = None) -> ManifestSummary:
    """verify_package_manifest without raising for the ordinary states,
    so a checklist can show missing, invalid, changed and extra in one
    place. A missing manifest keeps the warning-level fallback wording
    and claims no version; an invalid one is named, never repaired."""
    try:
        result = verify_package_manifest(game_dir, manifest_path)
    except Refusal as exc:
        state = "missing" if exc.code == "manifest_missing" else "invalid"
        detail = exc.message
        if state == "invalid":
            detail += (" Studio will not repair or guess at a package "
                       "manifest, and your game was not read.")
        return ManifestSummary(state, detail)
    return ManifestSummary("matched" if result.ok else "differences",
                           result.message, result.version, result)
