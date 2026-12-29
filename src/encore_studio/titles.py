"""The track titles table: jsrf-titles 1 (spec sections 2 and 3).

One plain-text table names the user-entered title for each custom
track, keyed by the track's full leaf name under the shared
NFC+casefold conflict key. The PC library holds the master,
jsrf-titles.txt in the library root; Studio regenerates the staged
copy, custom_tracks/titles.txt, whole from the master inside the same
journalled transaction as the track changes it describes
(transactions.py). Studio is the table's only writer.

Grammar follows mix.py's dialect and discipline: an exact version
first line (missing or different is refused, never guessed; a newer
version gets the newer-Studio refusal), [track] sections, key=value,
# comments, blank lines ignored, keys before the first section
refused by line, and unknown keys preserved on round-trip.

sha256= is advisory only: it is never a key, never blocks, and never
refuses on a mismatch; Studio may warn that a file changed since its
title was set, and the title stays attached.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
import os
import tempfile
from pathlib import Path

from .adx import track_name_problem
from .common import Refusal, conflict_key, sha256_file

VERSION_LINE = "jsrf-titles 1"
MASTER_NAME = "jsrf-titles.txt"
STAGED_NAME = "titles.txt"
MAX_TABLE_BYTES = 256 * 1024
MAX_ENTRIES = 64
MAX_TITLE_BYTES = 191
MAX_ARTIST_BYTES = 95

# Wording shown wherever a title is entered. The spec 3.4 honesty
# wording denied in-game display until an Encore update read the
# table; Brandon ruled Dec 28, 2026 that the condition is met:
# Encore reads the titles file and shows the name in game, artist
# included (his Android build does today). The wording now says
# what Encore does, and still says what a track with no entered
# name shows.
HONESTY_ENTRY = (
    "Studio shows this name. In game, Encore reads the titles file "
    "Studio writes and shows this name; a track with no entered "
    "name shows its file name.")

# The Tracks page line. Its earlier form said no released Encore
# reads the file yet; that removal condition is met on Brandon's
# Dec 28, 2026 ruling (see above), so the line now says Encore
# reads the file, and stays a plain statement of where titles live.
TRACKS_PAGE_LINE = (
    "Studio saves your track titles for Encore to show. Encore "
    "reads them from the titles file Studio writes and shows "
    "them in game.")

ARTIST_NOTE = (
    "Encore shows the artist with the title in game, as "
    "Artist - Title, from the same titles file.")

FALLBACK_FONT_NOTE = "shows in the standard font, not the graffiti lettering"


@dataclass
class TitleEntry:
    file: str
    title: str
    artist: str = ""
    sha256: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class TitlesTable:
    entries: list[TitleEntry] = field(default_factory=list)

    def get(self, leaf: str) -> TitleEntry | None:
        key = conflict_key(leaf)
        for entry in self.entries:
            if conflict_key(entry.file) == key:
                return entry
        return None

    def __len__(self) -> int:
        return len(self.entries)


# Characters that end a line for some readers but not others
# (str.splitlines() breaks on them, a C line reader does not), plus
# the remaining C0/C1 controls. None of them belong in a one-line
# title, and letting one in would make the table unreadable.
_LINE_BREAKERS = frozenset("\v\f\x1c\x1d\x1e\x85\u2028\u2029")


def _one_line_problem(text: str) -> bool:
    return any(c in _LINE_BREAKERS or ord(c) < 32 or ord(c) == 127
               or 0x80 <= ord(c) <= 0x9F for c in text)


def title_problem(title: str) -> str | None:
    """Plain reason an entered title cannot be stored, or None."""
    text = (title or "").strip()
    if not text:
        return "the title is empty"
    if _one_line_problem(text):
        return ("the title is one line, with no line breaks or "
                "control characters")
    nbytes = len(text.encode("utf-8"))
    if nbytes > MAX_TITLE_BYTES:
        return (f"the title is {nbytes} bytes; the game banner holds "
                f"at most {MAX_TITLE_BYTES} bytes of title")
    return None


def artist_problem(artist: str) -> str | None:
    """Plain reason an entered artist cannot be stored, or None."""
    text = (artist or "").strip()
    if _one_line_problem(text):
        return ("the artist is one line, with no line breaks or "
                "control characters")
    nbytes = len(text.encode("utf-8"))
    if nbytes > MAX_ARTIST_BYTES:
        return (f"the artist is {nbytes} bytes; at most "
                f"{MAX_ARTIST_BYTES} bytes are stored")
    return None


def set_entry(table: TitlesTable, leaf: str, title: str, artist: str = "",
              sha256: str = "") -> TitleEntry:
    """Enter or replace one title, enforcing every entry-time cap.

    Writing entry 65 is refused: Encore lists at most 64 custom
    tracks, so a 65th named track could never be shown anyway.
    """
    problem = track_name_problem(leaf)
    if problem:
        raise Refusal(f"{leaf}: {problem}.")
    problem = title_problem(title)
    if problem:
        raise Refusal(f"{leaf}: {problem}.")
    problem = artist_problem(artist)
    if problem:
        raise Refusal(f"{leaf}: {problem}.")
    existing = table.get(leaf)
    if existing is None and len(table.entries) >= MAX_ENTRIES:
        raise Refusal(
            f"That would be entry {MAX_ENTRIES + 1}. The titles table "
            f"holds at most {MAX_ENTRIES} tracks, the most Encore "
            "lists, so no title was entered.")
    if existing is not None:
        existing.file = leaf
        existing.title = title.strip()
        existing.artist = artist.strip()
        if sha256:
            existing.sha256 = sha256
        return existing
    entry = TitleEntry(leaf, title.strip(), artist.strip(), sha256)
    table.entries.append(entry)
    return entry


def remove_entry(table: TitlesTable, leaf: str) -> bool:
    key = conflict_key(leaf)
    before = len(table.entries)
    table.entries = [e for e in table.entries
                     if conflict_key(e.file) != key]
    return len(table.entries) != before


def render_titles(table: TitlesTable) -> bytes:
    lines = [VERSION_LINE,
             "# Made by Encore Studio. One [track] section per named track.",
             "# Tracks not listed here show their file name in game."]
    for entry in table.entries:
        lines += ["", "[track]", f"file={entry.file}",
                  f"title={entry.title}"]
        if entry.artist:
            lines.append(f"artist={entry.artist}")
        if entry.sha256:
            lines.append(f"sha256={entry.sha256}")
        for key, value in entry.extra.items():
            lines.append(f"{key}={value}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def parse_titles_bytes(raw: bytes, name: str = STAGED_NAME) -> TitlesTable:
    if len(raw) > MAX_TABLE_BYTES:
        raise Refusal(f"{name} is far too large to be a titles table.")
    try:
        # Split on LF only, dropping one CR per line, exactly as a C
        # line reader would; splitlines() also breaks on FF, NEL,
        # U+2028 and others. A BOM (an editor's doing) is tolerated.
        lines = raw.decode("utf-8-sig").split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        lines = [ln[:-1] if ln.endswith("\r") else ln for ln in lines]
    except UnicodeDecodeError:
        raise Refusal(f"{name} is not plain UTF-8 text.")
    if not lines or not lines[0].startswith("jsrf-titles"):
        raise Refusal(f"{name} does not start with a jsrf-titles version line.")
    if lines[0].strip() != VERSION_LINE:
        version = lines[0].strip()[len("jsrf-titles"):].strip()
        raise Refusal(
            f"This titles file is jsrf-titles {version}, which needs a "
            "newer Encore Studio. It was not guessed at.",
            code="titles_version")
    table = TitlesTable()
    current: TitleEntry | None = None
    current_line = 0
    file_line = 0
    seen: dict[str, int] = {}

    def finish():
        if current is None:
            return
        if not current.file:
            raise Refusal(
                f"{name}: line {current_line}: a [track] section has "
                "no file= line.")
        if not current.title:
            raise Refusal(
                f"{name}: line {current_line}: the section for "
                f"{current.file} has no title= line, or its title is "
                "empty.")

    for lineno, line in enumerate(lines[1:], start=2):
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if text == "[track]":
            finish()
            current = TitleEntry(file="", title="")
            current_line = lineno
            file_line = 0
            table.entries.append(current)
            if len(table.entries) > MAX_ENTRIES:
                raise Refusal(
                    f"{name}: line {lineno}: more than {MAX_ENTRIES} "
                    "entries; the titles table holds at most "
                    f"{MAX_ENTRIES}.")
            continue
        if "=" not in text:
            raise Refusal(
                f"{name}: line {lineno}: a line Studio cannot read: "
                f"{text!r}")
        key, value = (part.strip() for part in text.split("=", 1))
        if current is None:
            raise Refusal(
                f"{name}: line {lineno}: {key}= comes before the "
                "first [track] section.")
        if key == "file":
            current.file = value
            file_line = lineno
            problem = track_name_problem(value)
            if problem:
                raise Refusal(
                    f"{name}: line {lineno}: {value}: {problem}.")
            folded = conflict_key(value)
            if folded in seen:
                raise Refusal(
                    f"{name}: line {lineno}: {value} is the same name "
                    f"as the entry at line {seen[folded]} once case "
                    "and Unicode spelling are folded.")
            seen[folded] = lineno
        elif key == "title":
            current.title = value
            if not value:
                raise Refusal(
                    f"{name}: line {lineno}: the title is empty.")
            problem = title_problem(value)
            if problem:
                raise Refusal(f"{name}: line {lineno}: {problem}.")
        elif key == "artist":
            current.artist = value
            problem = artist_problem(value)
            if problem:
                raise Refusal(f"{name}: line {lineno}: {problem}.")
        elif key == "sha256":
            current.sha256 = value
        else:
            current.extra[key] = value  # unknown keys are kept, not fatal
    finish()
    return table


def parse_titles_file(path: str | Path) -> TitlesTable:
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise Refusal(f"Cannot read {p.name} ({exc.strerror or exc}).")
    return parse_titles_bytes(raw, p.name)


def write_titles_file(table: TitlesTable, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = render_titles(table)
    # Atomic: a crash or full disk mid-write must never leave a torn
    # master, which would refuse every later track change.
    fd, tmp = tempfile.mkstemp(prefix=".titles-", suffix=".tmp",
                               dir=str(p.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return p


def master_path(library_dir: str | Path) -> Path:
    return Path(library_dir) / MASTER_NAME


def load_master(library_dir: str | Path) -> TitlesTable:
    """The library master table, or an empty one when none exists."""
    p = master_path(library_dir)
    if not p.is_file():
        return TitlesTable()
    return parse_titles_file(p)


def save_master(library_dir: str | Path, table: TitlesTable) -> Path | None:
    """Write the master whole, or remove it when no titles remain.

    Used only where the change itself is not journalled (a finished
    conversion writes its track the same direct way). Journalled
    changes go through transactions.py, which carries the master
    write inside the transaction instead.
    """
    p = master_path(library_dir)
    if not table.entries:
        if p.is_file():
            p.unlink()
        return None
    return write_titles_file(table, p)


def guess_title_artist(leaf: str) -> tuple[str, str]:
    """The (title, artist) a file name suggests, for prefill only.

    A leaf in "Title - Artist" form splits at the FIRST " - ",
    both sides trimmed: "A - B - C" gives title "A", artist
    "B - C". Any other leaf gives its whole stem as the title and
    no artist. The split is a guess the user can edit; a stored
    table entry for the file always wins over it (the import
    dialog checks the master first). The extension never takes
    part: the stem is taken first, whatever its case.
    """
    stem = Path(leaf).stem
    left, sep, right = stem.partition(" - ")
    if sep and left.strip() and right.strip():
        return left.strip(), right.strip()
    return stem, ""


def banner_preview(leaf: str, title: str, artist: str = "") -> tuple[str, bool]:
    """The exact string the banner will show, and whether it takes
    the fallback-font path.

    The entered name if one exists, composed the way Encore
    publishes it: "Artist - Title" when an artist is entered, the
    title alone when none is. With no entered title, the full
    filename verbatim, including .adx and underscores (the spec
    section 5 rule); an artist with no title is not stored (the
    table requires a title), so it never reaches the banner
    either. A non-ASCII string shows in the standard font, not
    the graffiti lettering; the second return value says so.
    """
    title = (title or "").strip()
    artist = (artist or "").strip()
    if title and artist:
        text = f"{artist} - {title}"
    else:
        text = title or leaf
    return text, any(ord(c) > 127 for c in text)


def find_orphans(table: TitlesTable,
                 known_leaves) -> list[TitleEntry]:
    """Entries whose file= names no staged or library track."""
    known = {conflict_key(leaf) for leaf in known_leaves}
    return [e for e in table.entries if conflict_key(e.file) not in known]


def stale_sha_warnings(table: TitlesTable,
                       hashes: dict[str, str]) -> list[str]:
    """Advisory drift warnings for entries with a sha256=.

    hashes maps conflict keys to the current file hash. A mismatch
    warns, never refuses, and the title stays attached.
    """
    out = []
    for entry in table.entries:
        if not entry.sha256:
            continue
        current = hashes.get(conflict_key(entry.file))
        if current is not None and current.casefold() != entry.sha256.casefold():
            out.append(
                f"{entry.file} changed since its title was set. It "
                "may still be the same song; the title stays as "
                "entered.")
    return out


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_hash(path: str | Path) -> str:
    return sha256_file(Path(path))
