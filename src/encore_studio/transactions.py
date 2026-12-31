"""Dry-run plans, journalled transactions, undo and drift detection.

The PC library keeps the master; the card holds an active copy.

- The library is on the PC under Documents by default (library.py). The
  card holds only active tracks in custom_tracks/. Disabled tracks take
  no card space, and a second computer simply sees the card tracks it has
  no master for as unmanaged. Unmanaged tracks are not targets unless
  the user names one, and add races refuse rather than clobber.
- Enable copies the master to the card and reads it back by hash
  (which may be through a cache, not proof of the flash). The master is
  never removed, so a pulled card or a failed copy cannot lose the track.
- Disable removes only the card copy, after a backup on
  the PC, and only when the library master matches the card copy. An
  explicitly named unmanaged track is first copied into the library in
  the same journalled change, read back by hash, and only then removed from the
  card. A card copy that differs from its master is drift: Studio
  refuses and overwrites neither side.
- A plan writes nothing. Applying a plan that is not ok writes nothing.
  Space is checked per volume at preview and again at apply, before
  target writes: staged copies on the volume they land on, backups and
  the journal on the PC. The arithmetic is file bytes plus a journal
  allowance; clusters, quotas, placeholders and other programs can
  still make a write fail, so it is a refusal when a change plainly
  will not fit, not a promise that it will. When the
  card folder and the library turn out to be on one volume, the total is
  checked as well, because one free-space number cannot be spent twice.
- The journal and backups live in the PC library, so a pulled card alone does not
  take them; a missing or synced-away library still can. The journal is append-only, written before the change and
  closed with the outcome; an unclosed or damaged journal is reported on startup and blocks
  writes; recovery assessment writes nothing and never guesses.
  Journal paths are tagged by root (card or library) and relative, so no
  personal absolute path is recorded and a changed drive letter does not
  break undo.
- Staged copies sit beside their target under a temporary name that is
  not an .adx file, so the final replace stays on one volume and a
  leftover staged file is never listed as a track.
- Targets are restricted to custom_tracks/ and mods/ on the card and
  tracks/, graffiti/ and mods/ in the PC library. Saves, options.txt, the game and
  everything else are refused as targets, so undo can never roll back
  saves or settings. Sources inside the game or save folders are refused
  before they are read.
- Undo refuses on drift instead of overwriting blindly, and keeps a
  read-back-hashed safety copy of anything it removes or replaces.
- FAT and exFAT give weak atomicity, and copying across volumes is not
  atomic at all. The journal, hash checks and master retention are the
  mitigation, and nothing here claims more than that.
"""
from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .adx import (MAX_ACTIVE_TRACKS, is_adx_leaf, is_listable_adx,
                  track_name_problem, verify_adx)
from .common import (JOINED_TRACKS_GATED, DriftRefusal, Refusal, ascii_fold,
                     conflict_key, find_child, human_bytes, is_within,
                     normalize_new_name, sha256_file)
from .archive import (ArchiveRefusal, ArchiveReport, extract_zip_safely,
                      inspect_zip)
from .detection import (NRO_NAME, Layout, _looks_like_install,
                        active_track_files, target_words)
from .titles import (MASTER_NAME, STAGED_NAME, TitlesTable, TitleEntry,
                     artist_problem, find_orphans, load_master,
                     render_titles, title_problem)
from .library import nearest_existing

JOURNAL_ALLOWANCE = 64 * 1024


def library_tracks(layout: Layout) -> Path:
    return layout.library_dir / "tracks"


def _allowed_roots(layout: Layout) -> tuple[Path, ...]:
    return (layout.custom_tracks, layout.mods_dir,
            layout.library_dir / "tracks", layout.library_dir / "graffiti",
            layout.library_dir / "mods",
            layout.library_dir / MASTER_NAME)


def _in_tracks(layout: Layout, path: Path) -> bool:
    """A target in custom_tracks: the folder the 64-track cap and the
    custom_tracks folder checks are about. Mod packs are not tracks."""
    return is_within(path, layout.custom_tracks)


def _in_mods(layout: Layout, path: Path) -> bool:
    return is_within(path, layout.mods_dir)


MODS_FOLDER_MISSING = (
    "Encore's mods folder is not there as a plain folder. Encore builds "
    "with mod support make it at their first launch: put that build on "
    "the card and start it once, then try again. Studio will not create "
    "it behind a file change.")


def mods_folder_missing(layout: Layout) -> str:
    """MODS_FOLDER_MISSING, worded for the target: on an install
    folder there is no card to put a build on."""
    if layout.kind == "install":
        return ("Encore's mods folder is not there as a plain folder. "
                "Encore builds with mod support make it at their first "
                "launch: start Encore once from this install, then try "
                "again. Studio will not create it behind a file change.")
    return MODS_FOLDER_MISSING


def _check_target(layout: Layout, path: Path) -> None:
    if not any(is_within(path, root) for root in _allowed_roots(layout)):
        raise Refusal(
            f"Studio only changes custom_tracks and mods {target_words(layout.kind).on_low} and "
            f"its own PC library, so it will not touch {path.name} there. Saves and "
            "settings are not written by staging or undo.",
            code="forbidden_target")


def _source_problem(layout: Layout, path: Path) -> str | None:
    """Reason a source must not even be read, or None."""
    if is_within(path, layout.game_data_dir):
        return "that is inside your game folder, and Studio never reads your game"
    if is_within(path, layout.game_dir / "save"):
        return "that is inside the save folder, and saves are never staged"
    if is_within(path, layout.switch_dir) and not is_within(path, layout.custom_tracks):
        return f"that is {target_words(layout.kind).on_low} outside custom_tracks"
    if (is_within(path, layout.library_dir)
            and not is_within(path, layout.library_dir / "tracks")
            and not is_within(path, layout.library_dir / "graffiti")
            and not is_within(path, layout.library_dir / "mods")):
        return "that is Studio bookkeeping in the PC library, not a track or art"
    return None


def source_problem(layout: Layout, path: Path) -> str | None:
    """Why a user-picked source must not even be read, or None. The UI
    uses this before probing a song, so a file inside the game, the
    saves or Studio bookkeeping is refused before FFmpeg opens it."""
    return _source_problem(layout, path)


def _has_joined_sidecar(path: Path) -> bool:
    """Joined tracks are ordinary ADX tracks now: Studio renders them
    with Join songs and stages them like any other track, so no recipe
    beside a file blocks it. Kept so older call sites stay simple."""
    return False


def _volume_of(layout: Layout, path: Path) -> str:
    return "card" if is_within(path, layout.switch_dir) else "library"


# ---------------------------------------------------------------- listing

@dataclass(frozen=True)
class TrackEntry:
    """One track by name, across both volumes.

    state: "active" (master and a matching card copy), "disabled"
    (master only), "unmanaged" (card only, hand-placed or from another
    computer), or "drift" (both exist under one name and differ, so
    Studio will not overwrite either side).
    """
    name: str
    state: str
    active_path: Path | None
    library_path: Path | None
    active_size: int | None
    library_size: int | None
    ok: bool
    reason: str

    @property
    def managed(self) -> bool:
        return self.state in ("active", "disabled")

    @property
    def where(self) -> str:
        return "active" if self.active_path is not None else "library"

    @property
    def path(self) -> Path:
        return self.active_path or self.library_path

    @property
    def size(self) -> int:
        return self.active_size if self.active_size is not None else self.library_size


def _existing_by_fold(directory: Path) -> dict[str, Path]:
    if not directory.is_dir():
        return {}
    return {conflict_key(e.name): e for e in directory.iterdir() if e.is_file()}


def _tracks_by_fold(directory: Path) -> dict[str, Path]:
    if not directory.is_dir():
        return {}
    return {conflict_key(e.name): e for e in directory.iterdir()
            if e.is_file() and is_adx_leaf(e.name)}


def list_tracks(layout: Layout) -> list[TrackEntry]:
    """Every track by name. Listing never moves anything, and unmanaged
    card tracks stay visible and untouched."""
    card = {conflict_key(p.name): p for p in active_track_files(layout)}
    library = _tracks_by_fold(library_tracks(layout))
    out = []
    for key in sorted(set(card) | set(library)):
        c, m = card.get(key), library.get(key)
        if c is not None and m is not None:
            same = sha256_file(c) == sha256_file(m)
            state = "active" if same else "drift"
        elif m is not None:
            state = "disabled"
        else:
            state = "unmanaged"
        checked = c or m
        result = verify_adx(checked)
        reason = result.reason
        _w = target_words(layout.kind)
        if state == "drift":
            reason = (f"the {_w.copy_noun} and the PC library copy have the same "
                      "name and different contents, so Studio will not "
                      "overwrite either one. " + reason)
        elif state == "unmanaged":
            reason = (f"{_w.on_low} only, with no copy in this PC library. "
                      "Studio leaves it alone unless you name it. " + reason)
        out.append(TrackEntry(
            (c or m).name, state, c, m,
            c.stat().st_size if c else None,
            m.stat().st_size if m else None,
            result.ok and state != "drift", reason))
    return out


# ---------------------------------------------------------------- plan

@dataclass
class Operation:
    kind: str  # "add", "replace" or "remove"
    target: Path
    source: Path | None = None
    source_sha256: str | None = None
    source_size: int = 0
    existing_sha256: str | None = None
    existing_size: int = 0
    volume: str = "library"  # where the target lands: "card" or "library"
    # Generated contents (the titles tables) ride on the operation
    # itself instead of a source file: a plan is a dry run and writes
    # nothing, so there is no honest source file to point at. The
    # source_sha256/source_size fields carry the content's hash and
    # length, and undo never needs the source (it works from the PC
    # backups), exactly as for an outside source.
    content: bytes | None = None

    def describe(self, layout: Layout) -> str:
        rel = _display(layout, self.target)
        if self.kind == "add":
            return f"add {rel} ({human_bytes(self.source_size)})"
        if self.kind == "replace":
            return (f"replace {rel} ({human_bytes(self.existing_size)} backed up "
                    f"on the PC first, {human_bytes(self.source_size)} new)")
        return f"remove {rel} ({human_bytes(self.existing_size)} backed up on the PC first)"


def _display(layout: Layout, path: Path | None) -> str:
    if path is None:
        return ""
    if is_within(path, layout.switch_dir):
        rel = Path(path).resolve(strict=False).relative_to(
            layout.switch_dir.resolve(strict=False))
        if layout.kind == "install":
            return "Install " + rel.as_posix()
        return "SD card switch/" + rel.as_posix()
    if is_within(path, layout.library_dir):
        rel = Path(path).resolve(strict=False).relative_to(
            layout.library_dir.resolve(strict=False))
        return "PC library " + rel.as_posix()
    return path.name


def display_path(layout: Layout, path: Path | None) -> str:
    """Root-tagged display path, exact leaf name kept whole."""
    return _display(layout, path)


@dataclass
class Plan:
    description: str
    operations: list[Operation] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    card_free_bytes: int = 0
    library_free_bytes: int = 0
    same_volume: bool = False
    touches_card: bool = True
    card_fingerprint: dict | None = None
    # Set only by plan_undo_last. An undo preview reuses this exact
    # Review shape, but it is applied by apply_undo_plan, never by
    # apply_plan: the journal kind, the backup sources and the
    # single truth about what was undone are different.
    undoes: str | None = None
    # Set by the planner when the plan is finished: a hash of what it
    # will do and of everything that refused it. apply_plan and
    # apply_undo_plan refuse a plan whose lists or operations changed
    # after that, so emptying refusals or swapping an operation cannot
    # arm a plan that was never reviewed as it stands.
    sealed: str | None = field(default=None, repr=False, compare=False)
    # The save copy a card change writes into the PC library before
    # its first card write, measured when the plan is finished, so
    # Review's space check and its numbers match the one at apply.
    save_copy_bytes: int = 0

    @property
    def new_bytes(self) -> int:
        return sum(o.source_size for o in self.operations if o.kind in ("add", "replace"))

    @property
    def backup_bytes(self) -> int:
        return sum(o.existing_size for o in self.operations
                   if o.kind in ("replace", "remove"))

    @property
    def card_byte_cost(self) -> int:
        """Peak new card space: staged copies beside card targets. A
        replaced card file is still there while its replacement is
        staged, so the full staged size counts. Backups are on the PC."""
        return sum(o.source_size for o in self.operations
                   if o.volume == "card" and o.kind in ("add", "replace"))

    @property
    def library_byte_cost(self) -> int:
        """Peak new PC space: staged library copies, every backup, and
        the journal allowance."""
        if not self.operations:
            return 0
        staged = sum(o.source_size for o in self.operations
                     if o.volume == "library" and o.kind in ("add", "replace"))
        return staged + self.backup_bytes + JOURNAL_ALLOWANCE

    @property
    def library_peak_bytes(self) -> int:
        """Everything this change needs on the PC at once: the library
        cost above plus the save copy taken before a card change."""
        return self.library_byte_cost + self.save_copy_bytes

    @property
    def byte_cost(self) -> int:
        return self.card_byte_cost + self.library_peak_bytes

    @property
    def ok(self) -> bool:
        return not self.refusals and not self.conflicts

    def summary(self, layout: Layout) -> str:
        counts = {}
        for o in self.operations:
            counts[o.kind] = counts.get(o.kind, 0) + 1
        parts = [f"{k} {v} file{'s' if v != 1 else ''}"
                 for k, v in sorted(counts.items())]
        text = self.description + ". "
        text += ("This will " + ", ".join(parts) + ". ") if parts else "This changes nothing. "
        if self.touches_card:
            text += (f"It needs {human_bytes(self.card_byte_cost)} {target_words(layout.kind).on_low} "
                     f"({human_bytes(self.card_free_bytes)} free) and "
                     f"{human_bytes(self.library_peak_bytes)} on this PC "
                     f"({human_bytes(self.library_free_bytes)} free, including "
                     f"{human_bytes(self.backup_bytes)} of backups"
                     + (f" and {human_bytes(self.save_copy_bytes)} for the "
                        "copy of your saves taken first"
                        if self.save_copy_bytes else "") + "). ")
        else:
            text += (f"It needs {human_bytes(self.library_byte_cost)} on this PC "
                     f"({human_bytes(self.library_free_bytes)} free, including "
                     f"{human_bytes(self.backup_bytes)} of backups), and writes "
                     f"nothing {target_words(layout.kind).to}. ")
        _w = target_words(layout.kind)
        text += ("Studio does not write your saves, settings, game or NRO "
                 "in this change; a failing "
                 + ("card" if layout.kind == "card" else "drive")
                 + " or filesystem is outside "
                 "what any tool can promise. Backups are per change, for "
                 "the files this change touches, not a full restore point. "
                 "Written files are read back and hashed, which may be "
                 "through an operating system cache, not proof of what is "
                 "on the flash. Undo can refuse if files, backups or "
                 f"{_w.the} no longer match the journal.")
        for c in self.conflicts:
            text += f" Conflict: {c}"
        for r in self.refusals:
            text += f" Refused: {r}"
        for w in self.warnings:
            text += f" Note: {w}"
        return text

    def exact_files(self, layout: Layout) -> list[str]:
        return [o.describe(layout) for o in self.operations]


def _same_volume(a: Path, b: Path) -> bool:
    a, b = nearest_existing(a), nearest_existing(b)
    if a.drive or b.drive:  # Windows drive letter or UNC share
        return ascii_fold(a.drive) == ascii_fold(b.drive)
    try:
        return a.stat().st_dev == b.stat().st_dev
    except OSError:
        return False


def _free(path: Path) -> int:
    return shutil.disk_usage(nearest_existing(path)).free


def _space_refusals(card_cost: int, library_cost: int, card_free: int,
                    library_free: int, same_volume: bool,
                    kind: str = "card") -> list[str]:
    out = []
    if card_cost > card_free:
        out.append(
            f"not enough free space {target_words(kind).on_low}: this change needs "
            f"{human_bytes(card_cost)} there, and {human_bytes(card_free)} "
            "is free. Nothing has been written.")
    if library_cost > library_free:
        out.append(
            f"not enough free space on this PC: this change needs "
            f"{human_bytes(library_cost)} in the Studio library, including "
            f"backups, and {human_bytes(library_free)} is free. Nothing "
            "has been written.")
    if (same_volume and not out
            and card_cost + library_cost > min(card_free, library_free)):
        out.append(
            f"not enough free space: the {target_words(kind).space_name.lower()} folder and the PC library are "
            f"on the same volume, so this change needs "
            f"{human_bytes(card_cost + library_cost)} there in total, and "
            f"{human_bytes(min(card_free, library_free))} is free. Nothing "
            "has been written.")
    return out


def _plan_digest(plan: Plan) -> str:
    """What a plan will do and what refused it, as one hash."""
    # The volume is left out: apply derives it from the target and
    # never trusts the plan's (_check_plan_drift).
    def op(o: Operation) -> list:
        return [o.kind, str(o.target),
                None if o.source is None else str(o.source),
                o.source_sha256, o.source_size, o.existing_sha256,
                o.existing_size,
                None if o.content is None
                else hashlib.sha256(o.content).hexdigest()]
    body = json.dumps(
        [plan.description, plan.undoes, plan.touches_card,
         list(plan.refusals), list(plan.conflicts),
         [op(o) for o in plan.operations], plan.card_fingerprint],
        sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _seal_plan(plan: Plan) -> Plan:
    plan.sealed = _plan_digest(plan)
    return plan


def _check_seal(plan: Plan) -> None:
    if plan.sealed is None or plan.sealed != _plan_digest(plan):
        raise Refusal("This change was altered after Studio checked it, "
                      "so it was not applied. Review it again from the "
                      "start. Nothing was written.", code="plan_edited")


def _finish_plan(layout: Layout, plan: Plan, card_free_bytes: int | None = None,
                 library_free_bytes: int | None = None,
                 same_volume: bool | None = None) -> Plan:
    if plan.touches_card and layout.staging_refusal:
        plan.refusals.insert(0, layout.staging_refusal)
    if any(_in_tracks(layout, o.target) for o in plan.operations) and (
            layout.custom_tracks.is_symlink()
            or not layout.custom_tracks.is_dir()):
        plan.refusals.append(
            "custom_tracks is not there as a plain folder. Use the folder "
            "repair on the Folder tab first; Studio will not create it "
            "behind a file change.")
    if any(_in_mods(layout, o.target) for o in plan.operations) and (
            layout.mods_dir.is_symlink() or not layout.mods_dir.is_dir()):
        plan.refusals.append(mods_folder_missing(layout))
    plan.card_free_bytes = (_free(layout.switch_dir) if card_free_bytes is None
                            else card_free_bytes)
    plan.library_free_bytes = (_free(layout.library_dir)
                               if library_free_bytes is None else library_free_bytes)
    plan.same_volume = (_same_volume(layout.switch_dir, layout.library_dir)
                        if same_volume is None else same_volume)
    if plan.touches_card:
        try:
            plan.card_fingerprint = card_fingerprint(layout)
        except OSError:
            plan.card_fingerprint = None
    # A card change copies the saves into the library before it writes
    # to the card, and apply counts that copy (_apply_space). Review
    # counts it too, or Review could say a change fits that apply then
    # refuses for space (row 1879 e).
    plan.save_copy_bytes = 0
    if any(o.volume == "card" for o in plan.operations):
        try:
            plan.save_copy_bytes = _save_copy_bytes(layout)
        except Refusal as exc:
            plan.refusals.append(exc.message)
    plan.refusals.extend(_space_refusals(
        plan.card_byte_cost, plan.library_peak_bytes, plan.card_free_bytes,
        plan.library_free_bytes, plan.same_volume, layout.kind))
    return _seal_plan(plan)


def _op(layout: Layout, kind: str, target: Path, source: Path | None = None,
        source_sha256: str | None = None, source_size: int = 0,
        existing: Path | None = None) -> Operation:
    return Operation(
        kind, target, source, source_sha256, source_size,
        sha256_file(existing) if existing is not None else None,
        existing.stat().st_size if existing is not None else 0,
        _volume_of(layout, target))


def _cap_check(layout: Layout, plan: Plan, card_adds: int = 0) -> None:
    """64 counts valid listable ADX only, by Encore's gates.

    Invalid .adx and non-.adx files take no slot. Studio-strict health
    is separate: a mono track can be listable and still fail the strict
    check. The resulting set is worked out from the plan operations, so
    replacing an invalid file with a valid one counts too.
    """
    valid = {conflict_key(p.name) for p in active_track_files(layout)
             if is_listable_adx(p)}
    touched = False
    for op in plan.operations:
        if (op.volume != "card" or not is_adx_leaf(op.target.name)
                or not _in_tracks(layout, op.target)):
            continue
        touched = True
        key = conflict_key(op.target.name)
        if op.kind == "remove":
            valid.discard(key)
        elif op.source is not None and is_listable_adx(op.source, op.target.name):
            valid.add(key)
        else:
            valid.discard(key)
    resulting = len(valid)
    if resulting > MAX_ACTIVE_TRACKS:
        plan.refusals.append(
            f"custom_tracks would hold {resulting} valid tracks, but Encore "
            f"lists at most {MAX_ACTIVE_TRACKS}. The cap is applied in "
            "arbitrary FAT directory order before sorting, so which tracks "
            "vanished would not be alphabetical or predictable. Invalid "
            ".adx files and sidecars take no slot. Disable some tracks first.")
    elif resulting == MAX_ACTIVE_TRACKS and touched:
        plan.warnings.append(
            f"custom_tracks will be full at {MAX_ACTIVE_TRACKS} valid tracks.")


# ------------------------------------------------------------- titles
# The titles table (titles.py, spec sections 2-3): the library master
# jsrf-titles.txt is the single source of entered titles, and the
# staged copy custom_tracks/titles.txt is regenerated whole from it
# inside the same journalled transaction as the track changes it
# describes. Undo therefore restores the prior table with the prior
# names, and the table never touches saves, options or the NRO.

def _titles_sync(layout: Layout, plan: Plan, entered=None,
                 rename_map=None, cleared=None) -> Plan:
    """Fold the titles tables into a track plan, in place.

    entered maps a conflict key to (leaf, title, artist) for titles
    entered with this change. rename_map maps an old conflict key to
    the new leaf, so a rename moves its entry in the same transaction.
    Entries naming no resulting library or card track are orphans:
    they are pruned from the master here, at apply time, with the
    prune named in the plan warnings where Review shows it, never
    silently mid-scan.
    """
    try:
        master = load_master(layout.library_dir)
    except Refusal as exc:
        plan.refusals.append(exc.message)
        return plan
    # The resulting track sets, worked out from the plan operations.
    library = {conflict_key(p.name): p.name
               for p in _tracks_by_fold(library_tracks(layout)).values()}
    card = {conflict_key(p.name): p.name for p in active_track_files(layout)}
    touches_card = plan.touches_card
    for op in plan.operations:
        if op.volume == "card":
            touches_card = True
        if not is_adx_leaf(op.target.name):
            continue
        if _in_tracks(layout, op.target):
            result = card
        elif is_within(op.target, library_tracks(layout)):
            result = library
        else:
            continue
        if op.kind == "remove":
            result.pop(conflict_key(op.target.name), None)
        else:
            result[conflict_key(op.target.name)] = op.target.name
    known = dict(library)
    known.update(card)
    # Hash of each resulting card track, for the advisory sha256=
    # refresh at restage: a plan source hash where the change writes
    # the card copy, the file's own hash where it is already there.
    card_hashes: dict[str, str] = {}
    for op in plan.operations:
        if (op.volume == "card" and _in_tracks(layout, op.target)
                and is_adx_leaf(op.target.name)
                and op.kind in ("add", "replace")
                and op.source_sha256 is not None):
            card_hashes[conflict_key(op.target.name)] = op.source_sha256
    for key, leaf in card.items():
        if key not in card_hashes:
            path = layout.custom_tracks / leaf
            if path.is_file():
                card_hashes[key] = sha256_file(path)
    entries: list[TitleEntry] = []
    renamed = rename_map or {}
    entered = entered or {}
    for entry in master.entries:
        key = conflict_key(entry.file)
        if key in renamed:
            entry = TitleEntry(renamed[key], entry.title, entry.artist,
                               entry.sha256, dict(entry.extra))
            key = conflict_key(entry.file)
        if key in entered:
            leaf, title, artist = entered[key]
            entry = TitleEntry(leaf, title, artist, entry.sha256,
                               dict(entry.extra))
            key = conflict_key(entry.file)
        if key in (cleared or set()):
            continue  # the entered title was cleared with this change
        if key not in known:
            continue  # orphan: pruned below, with the prune in Review
        if key in card_hashes:
            entry.sha256 = card_hashes[key]
        entry.file = known[key]
        entries.append(entry)
    for key, (leaf, title, artist) in entered.items():
        if not any(conflict_key(e.file) == key for e in entries):
            if key in known:
                entries.append(TitleEntry(
                    known[key], title, artist, card_hashes.get(key, "")))
    # The prune list is simply the master entries that did not survive.
    surviving = {conflict_key(e.file) for e in entries}
    pruned = [e for e in master.entries
              if conflict_key(e.file) not in surviving
              and conflict_key(e.file) not in renamed]
    if pruned:
        plan.warnings.append(
            "Title entries for tracks that are not in the library or "
            f"{target_words(layout.kind).on_low} go away in this change: "
            + ", ".join(e.file for e in pruned) + ".")
    new_master = TitlesTable(entries)
    new_bytes = render_titles(new_master) if entries else None
    master_file = layout.library_dir / MASTER_NAME
    current = master_file.read_bytes() if master_file.is_file() else None
    if new_bytes is None:
        if current is not None:
            plan.operations.append(_content_op(
                layout, "remove", master_file, None, existing=master_file))
    elif current != new_bytes:
        kind = "replace" if current is not None else "add"
        plan.operations.append(_content_op(
            layout, kind, master_file, new_bytes,
            existing=master_file if current is not None else None))
    if touches_card:
        staged_entries = [e for e in entries
                          if conflict_key(e.file) in card]
        staged_file = layout.custom_tracks / STAGED_NAME
        staged_current = (staged_file.read_bytes()
                          if staged_file.is_file() else None)
        if not staged_entries:
            if staged_current is not None:
                plan.operations.append(_content_op(
                    layout, "remove", staged_file, None,
                    existing=staged_file))
        else:
            staged_bytes = render_titles(TitlesTable(staged_entries))
            if staged_current != staged_bytes:
                if staged_current is not None:
                    # A staged copy the master would not have written
                    # is a hand edit: drift, flagged here; this apply
                    # overwrites it, as the spec settles.
                    before = TitlesTable(
                        [e for e in master.entries
                         if conflict_key(e.file) in
                         {conflict_key(p.name)
                          for p in active_track_files(layout)}])
                    for e in before.entries:
                        live = layout.custom_tracks / e.file
                        if live.is_file():
                            e.sha256 = sha256_file(live)
                    if staged_current != render_titles(before):
                        plan.warnings.append(
                            f"The titles.txt {target_words(layout.kind).on_low} was edited by "
                            "hand or by another tool. Studio's library "
                            "copy is the source, and this change writes "
                            "that copy over it.")
                kind = "replace" if staged_current is not None else "add"
                plan.operations.append(_content_op(
                    layout, kind, staged_file, staged_bytes,
                    existing=staged_file if staged_current is not None
                    else None))
    return plan


def _content_op(layout: Layout, kind: str, target: Path,
                content: bytes | None,
                existing: Path | None = None) -> Operation:
    import hashlib as _hashlib
    return Operation(
        kind, target, None,
        _hashlib.sha256(content).hexdigest() if content is not None else None,
        len(content) if content is not None else 0,
        sha256_file(existing) if existing is not None else None,
        existing.stat().st_size if existing is not None else 0,
        _volume_of(layout, target), content)


def titles_scan(layout: Layout) -> dict:
    """Read-only titles state for the Tracks page: the master entries,
    the orphans (listed on scan, pruned only at the next apply), the
    stale-sha advisory warnings, and whether the staged card copy has
    drifted from what the master would write. Writes nothing."""
    out = {"entries": [], "orphans": [], "warnings": [], "drift": False,
           "problem": None}
    try:
        master = load_master(layout.library_dir)
    except Refusal as exc:
        out["problem"] = exc.message
        return out
    out["entries"] = list(master.entries)
    library = _tracks_by_fold(library_tracks(layout))
    card = {conflict_key(p.name): p for p in active_track_files(layout)}
    known = set(library) | set(card)
    out["orphans"] = find_orphans(master, known)
    hashes = {}
    for key, path in card.items():
        if path.is_file():
            hashes[key] = sha256_file(path)
    for key, path in library.items():
        if key not in hashes and path.is_file():
            hashes[key] = sha256_file(path)
    from .titles import stale_sha_warnings
    out["warnings"] = stale_sha_warnings(master, hashes)
    staged_file = layout.custom_tracks / STAGED_NAME
    if staged_file.is_file():
        staged_entries = []
        for entry in master.entries:
            if conflict_key(entry.file) in card:
                refreshed = TitleEntry(entry.file, entry.title,
                                       entry.artist, entry.sha256,
                                       dict(entry.extra))
                live = card[conflict_key(entry.file)]
                if live.is_file():
                    refreshed.sha256 = sha256_file(live)
                staged_entries.append(refreshed)
        expected = (render_titles(TitlesTable(staged_entries))
                    if staged_entries else None)
        out["drift"] = staged_file.read_bytes() != expected
    elif any(conflict_key(e.file) in card for e in master.entries):
        out["drift"] = True
    return out



def plan_install_tracks(layout: Layout, sources: list[str | Path],
                        destination: str = "active", on_conflict: str = "refuse",
                        target_names: dict[str, str] | None = None,
                        titles: dict[str, tuple[str, str]] | None = None,
                        card_free_bytes: int | None = None,
                        library_free_bytes: int | None = None) -> Plan:
    """Dry run for installing finished ADX tracks. Writes nothing.

    The PC library always ends up with the master. Installing to the card
    also puts an active copy in custom_tracks/. Installing to the library
    alone writes nothing to the card, and refuses to change a master
    under a card copy that would then no longer match it.
    """
    if destination not in ("active", "library"):
        raise Refusal(f"Unknown destination: {destination}")
    if on_conflict not in ("refuse", "replace"):
        raise Refusal(f"Unknown conflict choice: {on_conflict}")
    _w = target_words(layout.kind)
    _onto = "onto the card" if layout.kind == "card" else _w.to
    plan = Plan(f"Install {len(sources)} track{'s' if len(sources) != 1 else ''}"
                + (f" {_onto}, with the master kept in the PC library"
                   if destination == "active" else " into the PC library"),
                touches_card=destination == "active")
    masters = _tracks_by_fold(library_tracks(layout))
    card = {conflict_key(p.name): p for p in active_track_files(layout)}
    seen: dict[str, str] = {}
    entered: dict[str, tuple[str, str, str]] = {}
    card_adds = 0
    for raw in sources:
        src = Path(raw)
        name = normalize_new_name((target_names or {}).get(str(raw), (target_names or {}).get(src.name, src.name)))
        problem = track_name_problem(name) or _source_problem(layout, src)
        if problem:
            plan.refusals.append(f"{src.name}: {problem}.")
            continue
        if not src.is_file():
            plan.refusals.append(f"{src.name}: that file is not there.")
            continue
        if _has_joined_sidecar(src):
            plan.refusals.append(f"{src.name}: {JOINED_TRACKS_GATED}")
            continue
        result = verify_adx(src)
        if not result.ok:
            plan.refusals.append(f"{src.name}: {result.reason}.")
            continue
        key = conflict_key(name)
        if key in seen:
            plan.conflicts.append(
                f"{name} and {seen[key]} are the same file name {_w.on_low}, "
                "which does not tell capital letters apart.")
            continue
        seen[key] = name
        digest, size = sha256_file(src), src.stat().st_size
        master, active = masters.get(key), card.get(key)
        master_same = master is not None and sha256_file(master) == digest
        active_same = active is not None and sha256_file(active) == digest
        differing = [where for where, p, same in
                     (("the PC library", master, master_same),
                      (_w.the, active, active_same))
                     if p is not None and not same]
        if destination == "library" and active is not None and not active_same:
            plan.conflicts.append(
                f"{active.name} is {_w.on_low} with different contents, so "
                "changing only the PC library copy would leave the two out "
                f"of step. Disable it first, or install {_w.to}.")
            continue
        if differing and on_conflict == "refuse":
            plan.conflicts.append(
                f"{name} is already there in {' and '.join(differing)}, with "
                "different contents. Keep what is already there, use the "
                "new one, or rename the new track.")
            continue
        ops = []
        spelling = (master or active).name if (master or active) else name
        if master is None:
            ops.append(_op(layout, "add", library_tracks(layout) / spelling,
                           src, digest, size))
        elif not master_same:
            ops.append(_op(layout, "replace", master, src, digest, size,
                           existing=master))
        if destination == "active":
            if active is None:
                ops.append(_op(layout, "add", layout.custom_tracks / spelling,
                               src, digest, size))
                card_adds += 1
            elif not active_same:
                ops.append(_op(layout, "replace", active, src, digest, size,
                               existing=active))
        if not ops:
            plan.conflicts.append(
                f"{spelling} is already there, identical, so there is "
                "nothing to install under that name.")
            continue
        plan.operations.extend(ops)
        wanted_title = (titles or {}).get(spelling)
        if wanted_title is None and titles:
            wanted_title = next(
                (v for k, v in titles.items()
                 if conflict_key(k) == key), None)
        if wanted_title is not None:
            title_text, artist_text = wanted_title
            problem = title_problem(title_text) or artist_problem(artist_text)
            if problem:
                plan.refusals.append(f"{spelling}: {problem}.")
            else:
                entered[key] = (spelling, title_text.strip(),
                                artist_text.strip())
    if destination == "active":
        _cap_check(layout, plan, card_adds)
    _titles_sync(layout, plan, entered=entered)
    return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)


def _named(plan: Plan, names: list[str]):
    seen = set()
    for name in names:
        key = conflict_key(name)
        if key in seen:
            plan.conflicts.append(f"{name} was listed twice.")
            continue
        seen.add(key)
        yield name, key


def plan_enable_tracks(layout: Layout, names: list[str],
                       card_free_bytes: int | None = None,
                       library_free_bytes: int | None = None,
                       _check_cap: bool = True, _sync: bool = True) -> Plan:
    """Copy masters to the card. The PC library master always stays."""
    plan = Plan("Enable tracks from the PC library")
    masters = _tracks_by_fold(library_tracks(layout))
    card = {conflict_key(p.name): p for p in active_track_files(layout)}
    adds = 0
    for name, key in _named(plan, names):
        master = masters.get(key)
        if master is None:
            plan.refusals.append(f"{name}: not in the PC library.")
            continue
        if _has_joined_sidecar(master):
            plan.refusals.append(f"{master.name}: {JOINED_TRACKS_GATED}")
            continue
        active = card.get(key)
        if active is not None:
            _w = target_words(layout.kind)
            if sha256_file(active) == sha256_file(master):
                plan.conflicts.append(
                    f"{active.name} is already {_w.on_low}, identical to "
                    "the PC library copy.")
            else:
                plan.conflicts.append(
                    f"{active.name} is {_w.on_low} with different contents "
                    "from the PC library copy, so Studio will not overwrite "
                    "either one. Check which track you meant, or rename one.")
            continue
        plan.operations.append(_op(
            layout, "add", layout.custom_tracks / master.name, master,
            sha256_file(master), master.stat().st_size))
        adds += 1
    if _check_cap:
        _cap_check(layout, plan, adds)
    if _sync:
        _titles_sync(layout, plan)
    return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)


def plan_disable_tracks(layout: Layout, names: list[str],
                        card_free_bytes: int | None = None,
                        library_free_bytes: int | None = None,
                        _sync: bool = True) -> Plan:
    """Remove card copies, keeping the master on the PC.

    A matching master must already exist, or the named card track is
    copied into the library first in this same change. Drift refuses.
    """
    plan = Plan("Disable tracks, keeping them in the PC library")
    _w = target_words(layout.kind)
    masters = _tracks_by_fold(library_tracks(layout))
    card = {conflict_key(p.name): p for p in active_track_files(layout)}
    for name, key in _named(plan, names):
        active = card.get(key)
        if active is None:
            plan.refusals.append(f"{name}: not {_w.on_low}.")
            continue
        digest, size = sha256_file(active), active.stat().st_size
        master = masters.get(key)
        if master is not None and sha256_file(master) != digest:
            plan.conflicts.append(
                f"{active.name} {_w.on_low} differs from the PC library "
                "copy with the same name, so disabling would lose one of "
                "them. Studio changed neither. Check which track you "
                "meant, or rename one.")
            continue
        if master is None:
            plan.operations.append(_op(
                layout, "add", library_tracks(layout) / active.name,
                active, digest, size))
            plan.warnings.append(
                f"{active.name} was {_w.on_low} only, so it is copied into "
                f"this PC library and read back by hash before the {_w.copy_noun} goes.")
        plan.operations.append(_op(layout, "remove", active, existing=active))
    if _sync:
        _titles_sync(layout, plan)
    return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)


def plan_adopt_unmanaged(layout: Layout, names: list[str] | None = None,
                         card_free_bytes: int | None = None,
                         library_free_bytes: int | None = None) -> Plan:
    """Copy card-only tracks into the PC library, card copies untouched.

    With no names, every unmanaged track is offered and drift is a note,
    not a blocker for the rest. A named drifted track is a conflict.
    """
    _w = target_words(layout.kind)
    plan = Plan(f"Copy {_w.only_adj} tracks into the PC library")
    entries = {conflict_key(e.name): e for e in list_tracks(layout)}
    if names is None:
        chosen = [(e.name, conflict_key(e.name)) for e in entries.values()
                  if e.state == "unmanaged"]
        for e in entries.values():
            if e.state == "drift":
                plan.warnings.append(
                    f"{e.name} differs between {_w.the} and the PC library "
                    "and was left alone.")
        if not chosen:
            plan.warnings.append(f"There are no {_w.only_adj} tracks to copy in.")
    else:
        chosen = list(_named(plan, names))
    for name, key in chosen:
        entry = entries.get(key)
        if entry is None or entry.active_path is None:
            plan.refusals.append(f"{name}: not {_w.on_low}.")
            continue
        if entry.state == "drift":
            plan.conflicts.append(
                f"{entry.name} differs between {_w.the} and the PC library, "
                "so Studio will not overwrite either one.")
            continue
        if entry.state == "active":
            plan.conflicts.append(
                f"{entry.name} already has a matching PC library copy.")
            continue
        active = entry.active_path
        plan.operations.append(_op(
            layout, "add", library_tracks(layout) / active.name, active,
            sha256_file(active), active.stat().st_size))
    return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)


def plan_remove_library_tracks(layout: Layout, names: list[str],
                               card_free_bytes: int | None = None,
                               library_free_bytes: int | None = None) -> Plan:
    """Remove PC library masters, with backup. A master with a card copy
    is refused: disable it first, so nothing is orphaned by surprise."""
    plan = Plan("Remove tracks from the PC library", touches_card=False)
    masters = _tracks_by_fold(library_tracks(layout))
    card = {conflict_key(p.name): p for p in active_track_files(layout)}
    for name, key in _named(plan, names):
        master = masters.get(key)
        if master is None:
            plan.refusals.append(f"{name}: not in the PC library.")
            continue
        if key in card:
            plan.conflicts.append(
                f"{master.name} is still {target_words(layout.kind).on_low}. Disable it first, "
                "then remove the PC library copy if you still want to.")
            continue
        plan.operations.append(_op(layout, "remove", master, existing=master))
    plan.warnings.append(
        f"A disabled track stays in the PC library and takes no {target_words(layout.kind).space_name.lower()} space. "
        "Removing keeps a per-change PC backup, so it may free little "
        "PC space until backups are dealt with separately.")
    _titles_sync(layout, plan)
    return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)


def plan_rename_track(layout: Layout, name: str, new_name: str,
                      title: str | None = None, artist: str | None = None,
                      card_free_bytes: int | None = None,
                      library_free_bytes: int | None = None) -> Plan:
    """Dry run for renaming one track everywhere it exists.

    A rename is journalled as copies under the new name plus backed-up
    removals of the old name, new copies first, so no step loses the
    only copy and undo restores the old shape. Card and PC library move
    together when both exist; a card-only track stays card-only and a
    library-only track writes nothing to the card. Drift, a joined
    sidecar, a case-or-Unicode-only change, any folded collision with
    a file already in either folder (track or not), and every shared
    track-name rule refuse. Content health is not a rename gate: an
    invalid or overlong hand-placed name can be renamed, and the 64
    cap is checked on the resulting listable set.
    """
    wanted = normalize_new_name(new_name)
    entries = {conflict_key(e.name): e for e in list_tracks(layout)}
    entry = entries.get(conflict_key(name))
    touches = bool(entry and entry.active_path is not None)
    plan = Plan(f"Rename {entry.name if entry else name} to {wanted}",
                touches_card=touches)
    problem = track_name_problem(wanted)
    if problem:
        plan.refusals.append(f"{new_name}: {problem}.")
    _w = target_words(layout.kind)
    if entry is None:
        plan.refusals.append(f"{name}: not {_w.on_low} or in the PC library.")
        return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)
    if conflict_key(wanted) == conflict_key(entry.name):
        plan.refusals.append(
            "That is the same name once capital letters and Unicode "
            f"spelling are folded, which is how {_w.the} may see it, so "
            "Studio will not rename a track onto itself.")
    if entry.state == "drift":
        plan.conflicts.append(
            f"{entry.name} differs between {_w.the} and the PC library, "
            "so Studio will not rename either copy until that is sorted "
            "out by hand.")
    for path in (entry.library_path, entry.active_path):
        if path is not None and _has_joined_sidecar(path):
            plan.refusals.append(f"{entry.name}: {JOINED_TRACKS_GATED}")
            break
    for where, directory in (("the PC library", library_tracks(layout)),
                             (_w.the, layout.custom_tracks)):
        if directory.is_dir():
            clash = [e.name for e in directory.iterdir()
                     if conflict_key(e.name) == conflict_key(wanted)]
            if clash and conflict_key(wanted) != conflict_key(entry.name):
                plan.conflicts.append(
                    f"{clash[0]} is already in {where} under that name "
                    "once case and Unicode spelling are folded.")
    if plan.refusals or plan.conflicts:
        return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)
    source = entry.library_path or entry.active_path
    digest, size = sha256_file(source), source.stat().st_size
    if entry.library_path is not None:
        plan.operations.append(_op(layout, "add",
                                   library_tracks(layout) / wanted,
                                   source, digest, size))
    if entry.active_path is not None:
        plan.operations.append(_op(layout, "add",
                                   layout.custom_tracks / wanted,
                                   source, digest, size))
        plan.operations.append(_op(layout, "remove", entry.active_path,
                                   existing=entry.active_path))
    if entry.library_path is not None:
        plan.operations.append(_op(layout, "remove", entry.library_path,
                                   existing=entry.library_path))
    if entry.active_path is not None:
        _cap_check(layout, plan)
    # The title entry moves with the file in this same transaction:
    # the entry's file= becomes the new leaf, and an entered title or
    # artist replaces the stored one. title=None keeps the entered
    # title; a blank title clears it.
    entered = {}
    cleared = set()
    if title is not None:
        if title.strip():
            problem = title_problem(title) or artist_problem(artist or "")
            if problem:
                plan.refusals.append(f"{wanted}: {problem}.")
            else:
                entered[conflict_key(wanted)] = (
                    wanted, title.strip(), (artist or "").strip())
        else:
            cleared.add(conflict_key(wanted))
    elif artist is not None:
        try:
            existing = load_master(layout.library_dir).get(entry.name)
        except Refusal:
            existing = None
        if existing is not None:
            problem = artist_problem(artist)
            if problem:
                plan.refusals.append(f"{wanted}: {problem}.")
            else:
                entered[conflict_key(wanted)] = (
                    wanted, existing.title, artist.strip())
    _titles_sync(layout, plan, entered=entered,
                 rename_map={conflict_key(entry.name): wanted},
                 cleared=cleared)
    return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)


# ---------------------------------------------------------------- journal

def card_fingerprint(layout: Layout) -> dict | None:
    """Portable card identity from non-game metadata only.

    Directory inode or file index (not device or drive letter, which
    can change on remount) for the card root, switch
    and Encore folders, plus volume size. The player's game is never
    read, hashed, listed or even stat-ed, and no NRO or save contents
    are used, so an update does not change the fingerprint. Honest
    limits: unproven on real Windows, FAT32, exFAT, built-in readers
    and cloned cards; some filesystems report weak inodes, a reformat
    or a folder copy is a different card here, and a clone that
    preserves every value would still look the same. It catches the
    ordinary wrong-card case on the systems tested, no more.

    A degenerate inode set is no fingerprint at all: when the
    filesystem reports inode 0 for all three folders (a documented
    FAT/exFAT behaviour, on the very filesystems cards use), the
    fingerprint would collapse to the volume size alone and two
    different cards of the same size would compare identical, so
    the wrong-card guard would fail OPEN (Dec 28, 2026 full review,
    S5). Returning None here fails closed, exactly like a card that
    cannot be stat-ed: no change is planned or applied against an
    identity Studio cannot tell apart from any other same-size card.
    """
    def ident(path: Path) -> list:
        st = path.stat()
        return st.st_ino
    root = ident(layout.sd_root)
    switch = ident(layout.switch_dir)
    encore = ident(layout.game_dir)
    if root == switch == encore == 0:
        return None
    return {"version": 1,
            "root": root,
            "switch": switch,
            "encore": encore,
            "volume_bytes": shutil.disk_usage(layout.switch_dir).total}


@contextlib.contextmanager
def _writer_lock(layout: Layout):
    """One writer, exclusive create, stale locks fail closed.

    A lock left by a crash is never stolen or aged out here: guessing
    that its owner is gone is how two writers happen. The refusal names
    the file so a person can check no Studio is running and remove it.
    Portable standard library only; network and synced folders may not
    honour exclusive create, which is unproven and not claimed.
    """
    layout.library_dir.mkdir(parents=True, exist_ok=True)
    path = layout.library_dir / ".encore-studio.lock"
    token = uuid.uuid4().hex
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise Refusal(
            "Another Encore Studio change may be running, or one stopped "
            f"without cleaning up ({path.name} in the PC library). Studio "
            "will not guess that the lock is stale. Close any other Studio, "
            "check the journal, and only then remove that lock file by hand. "
            "Nothing was written.", code="locked")
    try:
        os.write(fd, f"{token} pid={os.getpid()}\n".encode())
        os.fsync(fd)
    except BaseException:
        # A lock Studio could not finish writing is removed at once;
        # left behind empty, it would refuse every later change as
        # "locked" until someone deleted it by hand.
        os.close(fd)
        try:
            path.unlink()
        except OSError:
            pass
        raise
    os.close(fd)
    try:
        yield
    finally:
        try:
            if path.read_text(encoding="utf-8").split()[0] == token:
                path.unlink()
        except (OSError, IndexError):
            pass


def _error_text(exc: BaseException) -> str:
    """What a journal's error record says: the kind of failure and the
    OS reason, never str(exc), whose OSError form carries the full
    personal path (the journal promises no absolute paths)."""
    if isinstance(exc, OSError):
        parts = [type(exc).__name__]
        if exc.errno is not None:
            parts.append(f"errno {exc.errno}")
        if exc.strerror:
            parts.append(exc.strerror)
        if exc.filename:
            leaf = str(exc.filename).replace("\\", "/").rstrip("/")
            parts.append(f"on {leaf.rsplit('/', 1)[-1]}")
        return ": ".join(parts[:1]) + (" (" + ", ".join(parts[1:]) + ")"
                                       if parts[1:] else "")
    return str(exc)


def _journal_dir(layout: Layout) -> Path:
    return layout.library_dir / "journal"


def _new_txid() -> str:
    return time.strftime("%Y%m%dT%H%M%S", time.gmtime()) + "-" + uuid.uuid4().hex[:8]


def _checksum(record: dict) -> str:
    body = {k: v for k, v in record.items() if k != "checksum"}
    return hashlib.sha256(json.dumps(
        body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _sealed(record: dict, seq: int) -> dict:
    out = dict(record, seq=seq)
    out["checksum"] = _checksum(out)
    return out


def _create_journal(path: Path, record: dict) -> None:
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(_sealed(record, 0), sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _append_journal(path: Path, record: dict) -> None:
    seq = len(path.read_text(encoding="utf-8").splitlines())
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(_sealed(record, seq), sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _index_path(layout: Layout) -> Path:
    return layout.library_dir / "journal-index.json"


def _register_journal(layout: Layout, txid: str) -> None:
    """Record the id in the index. The journal file is created
    first (Dec 28, 2026 full review, S3): a crash between the two
    steps leaves one of two orphan shapes — an index entry whose
    journal was never created (older Studio order), or a journal
    holding only its begin record that the index never learned —
    and both fail closed in _journal_states until a person sets
    the orphan aside with set_aside_orphaned_journal, which is
    the in-app remedy. Neither shape is ever silently cleaned up."""
    path = _index_path(layout)
    ids = []
    if path.is_file():
        ids = json.loads(path.read_text(encoding="utf-8"))["ids"]
    data = {"format": 1, "ids": ids + [txid]}
    data["checksum"] = _checksum(data)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(data, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _unregister_journal(layout: Layout, txid: str) -> None:
    """Remove one id from the index, with the same checksummed
    atomic rewrite _register_journal uses. Only the set-aside calls
    this, after proving the id names a change that never started."""
    path = _index_path(layout)
    data = json.loads(path.read_text(encoding="utf-8"))
    if (data.get("format") != 1 or not isinstance(data.get("ids"), list)
            or data.get("checksum") != _checksum(data)):
        raise Refusal("The journal index is damaged, so Studio will "
                      "not rewrite it. Nothing was changed.",
                      code="damaged_journal")
    out = {"format": 1, "ids": [i for i in data["ids"] if i != txid]}
    out["checksum"] = _checksum(out)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(out, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _set_aside_problem(layout: Layout, txid: str) -> str | None:
    """Why the orphaned-record set-aside is not offered for txid, or
    None when it is (Dec 28, 2026 full review, S3).

    The set-aside exists for exactly the two shapes a crash at
    journal creation can leave, and only when the change they name
    provably never started — nothing staged, nothing backed up:

    A. the id is in the index but its journal file was never
       created (the pre-fix register-before-create window), or
    B. the journal file exists holding only its begin record, but
       the id never reached the index (the create-before-register
       window).

    Anything else — a journal with records beyond begin, backup
    copies on disk, a damaged index — is a change that may have
    started, and stays a person's hand work, not a button."""
    if (not txid or "/" in txid or chr(92) in txid or txid in (".", "..")
            or any(ord(c) < 32 for c in txid)):
        return "That is not a journal id."
    index = _index_path(layout)
    ids = None
    if index.is_file():
        try:
            data = json.loads(index.read_text(encoding="utf-8"))
            if (data.get("format") != 1
                    or not isinstance(data.get("ids"), list)
                    or data.get("checksum") != _checksum(data)):
                return ("The journal index is damaged, so Studio "
                        "will not rewrite it.")
            ids = data["ids"]
        except (OSError, ValueError, AttributeError):
            return "The journal index cannot be read."
    journal = _journal_dir(layout) / f"{txid}.jsonl"
    if journal.is_symlink():
        return "That journal is a link, so Studio will not move it."
    backups = layout.library_dir / "backups" / txid
    staged_anything = (backups.is_dir()
                       and any(p.is_file() for p in backups.rglob("*")))
    if ids is not None and txid in ids:
        if journal.is_file():
            return ("That change has its journal, so it is not an "
                    "orphaned record. Finish it, put it back, or "
                    "copy it as evidence instead.")
        if staged_anything:
            return ("Copies from that change are still in the PC "
                    "backups, so it may have started; Studio will "
                    "not set it aside.")
        return None
    if journal.is_file():
        if staged_anything:
            return ("Copies from that change are still in the PC "
                    "backups, so it may have started; Studio will "
                    "not set it aside.")
        try:
            records = _read_journal(journal)
        except _Damaged:
            return ("That journal cannot be read, so Studio will "
                    "not move it.")
        if len(records) != 1 or records[0].get("event") != "begin":
            return ("That journal holds more than its first record, "
                    "so the change it names may have started; Studio "
                    "will not set it aside.")
        return None
    return "There is no orphaned record with that id."


def set_aside_orphaned_journal(layout: Layout, txid: str) -> Path:
    """Set aside one orphaned journal record, at the user's choice,
    so a crash at journal creation can never again write-lock the
    app with only a hand-edit of journal-index.json as the exit
    (Dec 28, 2026 full review, S3).

    For shape A the id leaves the index; for shape B the begin-only
    journal file moves into the set-aside folder. Either way a note
    in the set-aside folder says what was set aside and why, the
    checks are repeated under the writer lock, and nothing else —
    no target, no save, no other journal — is touched. The record
    is quarantined, never silently dropped: the folder stays in
    the PC library under journal-set-asides."""
    problem = _set_aside_problem(layout, txid)
    if problem:
        raise Refusal(problem + " Nothing was changed.",
                      code="not_orphaned")
    with _writer_lock(layout):
        problem = _set_aside_problem(layout, txid)
        if problem:
            raise Refusal(problem + " Nothing was changed.",
                          code="not_orphaned")
        journal = _journal_dir(layout) / f"{txid}.jsonl"
        stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
        dest = (layout.library_dir / "journal-set-asides" /
                f"{txid}-{stamp}-{uuid.uuid4().hex[:8]}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.mkdir()  # exclusive: a race refuses, never clobbers
        moved = journal.is_file()
        note = {"id": txid, "set_aside_utc": stamp,
                "shape": ("journal_without_index" if moved
                          else "index_without_journal"),
                "journal_moved": journal.name if moved else None,
                "note": ("Set aside by the user's choice from the "
                         "Backups tab. Studio proved this record "
                         "names a change that never started (nothing "
                         "staged, nothing backed up) before moving "
                         "its bookkeeping here. No target file, save "
                         "or other journal was changed.")}
        with open(dest / "note.json", "x", encoding="utf-8") as fh:
            fh.write(json.dumps(note, indent=2, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        if moved:
            os.replace(journal, dest / journal.name)
        else:
            _unregister_journal(layout, txid)
        return dest


class _Damaged(Exception):
    pass


def _valid_ref(ref, *, required=True):
    if ref is None:
        if required:
            raise _Damaged("a path is missing")
        return
    if (not isinstance(ref, dict) or set(ref) != {"root", "path"}
            or ref["root"] not in ("card", "library")
            or not isinstance(ref["path"], str) or not ref["path"]
            or chr(92) in ref["path"] or ":" in ref["path"]
            or any(ord(c) < 32 for c in ref["path"])
            or any(p in ("", ".", "..") for p in ref["path"].split("/"))):
        raise _Damaged("a journal path is not a safe root-tagged path")


def _read_journal(path: Path) -> list[dict]:
    """Strict reader. Empty, torn, blank, reordered, duplicated,
    checksum-bad, schema-bad or legacy journals raise _Damaged; nothing
    is silently ignored and a closed record counts only valid and last.
    The checksum catches accidents, not a person editing both fields.
    """
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise _Damaged(f"cannot read it ({exc.strerror or exc})")
    if not raw:
        raise _Damaged("it is empty")
    if not raw.endswith(b"\n"):
        raise _Damaged("its last line is torn")
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        raise _Damaged("it is not UTF-8")
    if not lines or any(not line.strip() for line in lines):
        raise _Damaged("it has blank lines")
    records = []
    for i, line in enumerate(lines):
        try:
            r = json.loads(line)
        except ValueError:
            raise _Damaged(f"line {i + 1} is not readable JSON")
        if not isinstance(r, dict):
            raise _Damaged(f"line {i + 1} is not a record")
        if type(r.get("seq")) is not int or r.get("seq") != i or r.get("id") != path.stem:
            raise _Damaged("records are missing, reordered or from another change")
        if r.get("checksum") != _checksum(r):
            raise _Damaged(f"line {i + 1} fails its checksum")
        records.append(r)
    begin = records[0]
    if (begin.get("event") != "begin" or begin.get("kind") not in ("change", "undo")
            or not isinstance(begin.get("description"), str)
            or not isinstance(begin.get("operations"), list)
            or not begin["operations"]
            or not (begin.get("card_fingerprint") is None
                    or isinstance(begin.get("card_fingerprint"), dict))):
        raise _Damaged("the begin record does not match the schema")
    if begin["kind"] == "undo" and not isinstance(begin.get("undoes"), str):
        raise _Damaged("an undo does not name what it undoes")
    if begin.get("created_utc") is not None and not isinstance(begin.get("created_utc"), str):
        raise _Damaged("the begin record time is not believable")
    indexes = set()
    for op in begin["operations"]:
        if (not isinstance(op, dict) or op.get("kind") not in ("add", "replace", "remove")
                or type(op.get("index")) is not int or op["index"] < 0
                or op["index"] in indexes
                or op.get("volume") not in ("card", "library")):
            raise _Damaged("an operation does not match the schema")
        indexes.add(op["index"])
        _valid_ref(op.get("target"))
        for key in ("source", "backup", "staged"):
            _valid_ref(op.get(key), required=False)
        for key in ("source_sha256", "existing_sha256"):
            v = op.get(key)
            if v is not None and not (isinstance(v, str) and len(v) == 64
                                      and all(c in "0123456789abcdef" for c in v)):
                raise _Damaged("an operation hash is not believable")
        # Sizes and the hashes each kind needs are schema, not optional:
        # a checksum-valid journal missing them used to crash history,
        # undo and recovery with a KeyError instead of failing closed.
        if any(type(op.get(k)) is not int or op[k] < 0
               for k in ("source_size", "existing_size")):
            raise _Damaged("an operation size is not believable")
        if (op["kind"] != "remove" and not op.get("source_sha256")) or \
                (op["kind"] != "add" and not op.get("existing_sha256")):
            raise _Damaged("an operation is missing a hash it needs")
        if op.get("source_name") is not None and not isinstance(op.get("source_name"), str):
            raise _Damaged("an operation source name is not believable")
    seen_steps, staged, error = set(), False, False
    recovery, recovery_steps = None, set()
    for i, r in enumerate(records[1:], 1):
        event = r.get("event")
        # A user-chosen recovery is the only thing that may follow an
        # error record, and only in this exact shape: one
        # recovery_started naming finish or rollback, its own step
        # records, then a close whose outcome matches the action.
        if event == "recovery_started" and recovery is None \
                and r.get("action") in ("finish", "rollback"):
            recovery = r["action"]
        elif event == "recovery_step_done" and recovery is not None \
                and r.get("index") in indexes \
                and r["index"] not in recovery_steps:
            recovery_steps.add(r["index"])
        elif error and recovery is None and not (
                event == "closed" and r.get("outcome") == "aborted_clean"):
            raise _Damaged("records follow an error record")
        elif recovery is not None and event != "closed":
            raise _Damaged(f"event {event!r} inside a recovery")
        elif event == "staged_and_backed_up" and not staged and not seen_steps:
            staged = True
        elif event == "step_done" and r.get("index") in indexes \
                and r["index"] not in seen_steps:
            seen_steps.add(r["index"])
        elif event == "error":
            error = True
        elif event == "closed" and i == len(records) - 1 and (
                r.get("outcome") == "committed" and recovery in (None, "finish")
                or r.get("outcome") == "rolled_back" and recovery == "rollback"
                # A two-phase undo that failed before any mutation
                # closes itself aborted_clean after its error record:
                # closed, but nothing was undone, so the original
                # change stays undoable.
                or r.get("outcome") == "aborted_clean" and recovery is None
                and error):
            pass
        else:
            raise _Damaged(f"event {event!r} is out of order or unknown")
    return records


def _journal_states(layout: Layout):
    """(valid journals, (journal id or "", damaged message) pairs).

    The id travels with the problem: a damaged, listed-but-missing or
    unlisted journal is still a named record, so the UI can offer the
    evidence copy the core supports instead of parsing display text.
    Only a problem naming no single journal (a missing or damaged
    index or folder) carries an empty id.

    A genuinely absent journal on a first run is clean: no index, no
    journal folder, no backups. Once any evidence of a prior transaction
    exists, a missing folder, index or listed journal, or an unlisted
    journal file, fails closed. That is the line between first run and
    missing-where-expected.
    """
    d, index = _journal_dir(layout), _index_path(layout)
    backups = layout.library_dir / "backups"
    backup_evidence = backups.is_dir() and any(backups.iterdir())
    files = sorted(d.glob("*.jsonl")) if d.is_dir() else []
    if not index.exists() and not files and not backup_evidence:
        return [], []
    problems = []
    if not d.is_dir():
        problems.append(("", "the journal folder is missing where a prior change left evidence"))
    ids = None
    if not index.is_file():
        problems.append(("", "the journal index is missing where a prior change left evidence"))
    else:
        try:
            data = json.loads(index.read_text(encoding="utf-8"))
            if (data.get("format") != 1 or not isinstance(data.get("ids"), list)
                    or any(not isinstance(i, str) or not i or "/" in i
                           or chr(92) in i or any(ord(c) < 32 for c in i)
                           for i in data["ids"])
                    or len(set(data["ids"])) != len(data["ids"])
                    or data.get("checksum") != _checksum(data)):
                raise ValueError
            ids = data["ids"]
        except (OSError, ValueError, AttributeError):
            problems.append(("", "the journal index is damaged"))
    if ids is not None:
        present = {p.stem for p in files}
        for txid in ids:
            if txid not in present:
                problems.append((txid, f"journal {txid} is listed but missing"))
        for p in files:
            if p.stem not in ids:
                problems.append((p.stem, f"journal file {p.name} is not in the index"))
    valid = []
    for p in files:
        try:
            valid.append((p, _read_journal(p)))
        except _Damaged as exc:
            problems.append((p.stem, f"journal {p.name}: {exc}"))
    return valid, problems


def _journals(layout: Layout) -> list[tuple[Path, list[dict]]]:
    return _journal_states(layout)[0]


def find_unclosed_journals(layout: Layout) -> list[dict]:
    """Unclosed or damaged journals. The journal is on the PC, which
    helps after a pulled card, but a missing, synced away or damaged
    library can still hide or break it, so presence is never promised."""
    valid, problems = _journal_states(layout)
    out = [{"id": txid,
            "path": str(_journal_dir(layout) / f"{txid}.jsonl" if txid
                        else _journal_dir(layout)), "description": "",
            "code": "damaged_journal",
            "message": ("Studio's change journal cannot be trusted: " + p +
                        ". Nothing will be written until a person looks at "
                        "the PC library and "
                        + target_words(layout.kind).the
                        + ". Studio will not guess "
                        "that a damaged or missing journal means clean.")}
           for txid, p in problems]
    for path, records in valid:
        if records[-1].get("event") != "closed":
            begin = records[0]
            out.append({"id": begin["id"], "path": str(path),
                        "description": begin["description"],
                        "code": "unclosed_journal",
                        "message": ("A change did not finish (" +
                                    begin["description"] +
                                    "). " + ("The card may have been pulled, or Studio "
                                    if layout.kind == "card" else
                                    "The folder may have been moved, or Studio ")
                                    + "may have stopped part way. Check "
                                    + target_words(layout.kind).the + " "
                                    "and the PC library before another change; "
                                    "recovery does not guess or write on its own.")})
    return out


def startup_status(layout: Layout) -> dict:
    unclosed = find_unclosed_journals(layout)
    return {"unclosed": unclosed, "needs_attention": bool(unclosed)}


def _ref(layout: Layout, path: Path) -> dict | None:
    """A root-tagged relative path, or None outside both roots."""
    for root, base in (("card", layout.switch_dir),
                       ("library", layout.library_dir)):
        if is_within(path, base):
            rel = Path(path).resolve(strict=False).relative_to(
                base.resolve(strict=False))
            return {"root": root, "path": rel.as_posix()}
    return None


def _from_ref(layout: Layout, ref: dict) -> Path:
    base = layout.switch_dir if ref["root"] == "card" else layout.library_dir
    return base / Path(ref["path"])


def _serialize_op(layout: Layout, op: Operation, index: int, txid: str) -> dict:
    staged = None
    if op.kind in ("add", "replace"):
        staged = _ref(layout, op.target.parent /
                      f".encore-studio-{txid}-{index:03d}.tmp")
    return {
        "index": index, "kind": op.kind, "volume": op.volume,
        "target": _ref(layout, op.target),
        # An outside source is recorded by leaf name only. Undo never
        # needs it, and the journal carries no personal absolute path.
        "source": _ref(layout, op.source) if op.source is not None else None,
        "source_name": op.source.name if op.source else None,
        "source_sha256": op.source_sha256, "source_size": op.source_size,
        "existing_sha256": op.existing_sha256, "existing_size": op.existing_size,
        "backup": ({"root": "library",
                    "path": f"backups/{txid}/{index:03d}-{op.target.name}"}
                   if op.kind in ("replace", "remove") else None),
        "staged": staged,
    }


# ---------------------------------------------------------------- apply

@dataclass(frozen=True)
class TransactionResult:
    id: str
    description: str
    journal: Path
    files: tuple[str, ...]


def _copy_verified(source: Path, destination: Path, digest: str, what: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    with open(destination, "r+b") as fh:
        fh.flush()
        os.fsync(fh.fileno())
    if sha256_file(destination) != digest:
        raise Refusal(f"{what} did not read back with the expected hash, so the change stopped. "
                      "The journal on this PC says how far it got.")


def _folded_siblings(target: Path) -> list[Path]:
    if not target.parent.is_dir():
        return []
    key = conflict_key(target.name)
    return [e for e in target.parent.iterdir() if conflict_key(e.name) == key]


def _verify_containment_now(layout: Layout, target: Path) -> None:
    """Re-prove containment at the last moment, on the mutation path
    itself (Dec 28, 2026 full review, Blocker 1).

    Every symlink and allowed-root check used to run in
    _check_plan_drift, before staging; staging (copying and hashing
    every staged file and backup, plus the save copy) is a long
    window in which another program can replace a target's parent
    folder with a link into the save folder, and the mutation then
    wrote through it into a path the dry run never named. So the
    proof is repeated here, immediately before each mutation, for
    every caller (apply, undo, recovery): the target must still sit
    under one of the allowed roots by its plain path, no folder on
    the way down from that root may be a link, and the target itself
    may not be a link. Refusals are drift: the world no longer
    matches what was previewed and checked."""
    root, rel = None, None
    for candidate in _allowed_roots(layout):
        try:
            rel = Path(target).relative_to(candidate)
        except ValueError:
            continue
        root = candidate
        break
    if root is None:
        raise DriftRefusal(
            f"{target.name} is no longer inside a folder Studio is "
            "allowed to change, so Studio stopped rather than write "
            "outside the folders the preview named.")
    node = root
    if node.is_symlink():
        raise DriftRefusal(
            f"The folder holding {target.name} was replaced by a "
            "link while the change was being staged, so Studio "
            "stopped rather than write through it.")
    for part in rel.parts[:-1]:
        node = node / part
        if node.is_symlink():
            raise DriftRefusal(
                f"The folder holding {target.name} was replaced by "
                "a link while the change was being staged, so Studio "
                "stopped rather than write through it.")
    if target.is_symlink():
        raise DriftRefusal(
            f"{target.name} became a link while the change was "
            "being staged, so Studio stopped rather than write "
            "through it.")


def _just_before_mutation(layout: Layout, target: Path,
                          expected: str | None) -> None:
    """Last-moment recheck. It narrows the race to the mutation itself;
    no portable check can make it zero against another program."""
    _verify_containment_now(layout, target)
    siblings = _folded_siblings(target)
    if expected is None:
        if siblings:
            raise DriftRefusal(
                f"{siblings[0].name} appeared while the change was being "
                "staged, under the same name once case and Unicode spelling "
                "are folded. Studio will not clobber it.")
        return
    if [e.name for e in siblings] != [target.name] or not target.is_file() \
            or sha256_file(target) != expected:
        raise DriftRefusal(
            f"{target.name} changed after its backup was made, so Studio "
            "stopped rather than destroy the newer contents.")


def _commit_add(layout: Layout, staged: Path, target: Path) -> None:
    """No-replace commit. Windows rename refuses an existing target;
    POSIX hard link does the same atomically. Where links are refused
    (some card filesystems), an exclusive-create copy is the portable
    fallback: it cannot clobber, but a crash can leave a partial file,
    which recovery must treat as contradictory, not as done."""
    _just_before_mutation(layout, target, None)
    try:
        if sys.platform.startswith("win"):
            os.rename(staged, target)
            return
        os.link(staged, target)
    except FileExistsError:
        raise DriftRefusal(f"{target.name} appeared at the last moment; "
                           "Studio will not clobber it.")
    except OSError as exc:
        if exc.errno not in (errno.EPERM, errno.EOPNOTSUPP, errno.EXDEV,
                             errno.EINVAL, errno.EMLINK):
            raise
        with open(staged, "rb") as src, open(target, "xb") as out:
            shutil.copyfileobj(src, out)
            out.flush()
            os.fsync(out.fileno())
    staged.unlink()


def _check_fingerprint(layout: Layout, expected: dict | None) -> None:
    _w = target_words(layout.kind)
    _fp = ("card fingerprint" if layout.kind == "card"
           else "folder fingerprint")
    if expected is None:
        raise Refusal(f"This change has no {_fp}, so Studio cannot "
                      f"tell it is {_w.the} that was previewed. Preview it "
                      "again. Nothing was written.", code="wrong_card")
    try:
        current = card_fingerprint(layout)
    except OSError as exc:
        raise Refusal(f"{_w.the_cap} cannot be identified ({exc}). Nothing "
                      "was written.", code="wrong_card")
    if current != expected:
        raise Refusal(f"This does not look like {_w.the} this change was made "
                      "for, so Studio will not write to it. Put the right "
                      + ("card " if layout.kind == "card" else "folder ")
                      + "back, or preview the change again for this one. "
                      "Nothing was written.", code="wrong_card")


# ------------------------------------------------------- folder repair
# V1, Dec 17, 2026: an existing Encore folder only, missing-folder
# repair, no fresh install. The records say repair creates missing
# folders only, with a preview, and does not pre-create runtime
# folders, overwrite options or delete stray files. custom_tracks is
# the only subfolder Studio itself targets and the only one whose
# creation is established; the game folder, runtime folders, the
# Encore folder itself and every file are never created here.
REPAIRABLE_FOLDERS = ("custom_tracks",)


@dataclass(frozen=True)
class FolderRepairPlan:
    folders: tuple[str, ...] = ()
    refusals: tuple[str, ...] = ()
    card_fingerprint: dict | None = None

    @property
    def ok(self) -> bool:
        return not self.refusals

    def summary(self) -> str:
        if self.refusals:
            return " ".join(self.refusals)
        if not self.folders:
            return ("Nothing to repair: the folder Studio may create "
                    "inside your existing Encore folder is already there.")
        return ("Create " + ", ".join(self.folders) + " inside your "
                "existing Encore folder. Nothing else is created, "
                "changed or deleted: no install, no game, no NRO, no "
                "runtime folders, no options.")


def plan_missing_folder_repair(layout: Layout) -> FolderRepairPlan:
    """Preview only; writes nothing.

    Requires the Encore folder to already exist, in place, proven the
    way its kind is proven: on a card, the jsrf-encore folder inside
    its switch folder, with its NRO; in an install folder, the
    game/save/settings signature detection admitted it on. So an
    empty or invented folder cannot become an install by the back
    door. A file or a case/Unicode variant where the folder belongs
    is a refusal, never something to remove or rename.
    """
    def refuse(text: str) -> FolderRepairPlan:
        return FolderRepairPlan(refusals=(text,))
    if layout.staging_refusal:
        return refuse(layout.staging_refusal)
    game = layout.game_dir
    if layout.kind == "install":
        # An install folder has no switch folder around it and no
        # NRO in it: the folder IS the Encore folder, under whatever
        # name the player gave it. Its existence proof is the same
        # signature detect_layout admitted it on, re-proved here so
        # a folder that stopped looking like an install (or never
        # was one) is refused in install words, not card words.
        if game.is_symlink() or not game.is_dir():
            return refuse("The JSRF Encore install folder is not "
                          "there. Studio does not do a fresh install "
                          "in this version; install JSRF Encore first, "
                          "then come back. Nothing was created.")
        if not _looks_like_install(game):
            return refuse("That is not a JSRF Encore install folder "
                          "(game, save and settings in one folder), so "
                          "Studio will not create anything in it.")
    else:
        if (conflict_key(game.name) != conflict_key("jsrf-encore")
                or game.resolve(strict=False).parent
                != layout.switch_dir.resolve(strict=False)):
            return refuse("That is not the JSRF Encore folder in a switch "
                          "folder, so Studio will not create anything in it.")
        if game.is_symlink() or not game.is_dir():
            return refuse("The JSRF Encore folder is not there. Studio does "
                          "not do a fresh install in this version; install "
                          "JSRF Encore first, then come back. Nothing was "
                          "created.")
        nro = find_child(game, NRO_NAME)
        if nro is None or not nro.is_file():
            return refuse(f"{NRO_NAME} was not found in the Encore folder, "
                          "so this does not look like an existing install. "
                          "Studio does not do a fresh install in this "
                          "version and will not create folders here.")
    folders = []
    for name in REPAIRABLE_FOLDERS:
        siblings = [e for e in game.iterdir()
                    if conflict_key(e.name) == conflict_key(name)]
        if not siblings:
            folders.append(name)
        elif not (len(siblings) == 1 and siblings[0].name == name
                  and siblings[0].is_dir() and not siblings[0].is_symlink()):
            return refuse(
                f"Something else is where {name} belongs "
                f"({', '.join(e.name for e in siblings)}). Studio will "
                "not remove, rename or write through it. Look at the "
                "Encore folder yourself, then come back.")
    try:
        fingerprint = card_fingerprint(layout)
    except OSError:
        fingerprint = None
    return FolderRepairPlan(tuple(folders), (), fingerprint)


def apply_missing_folder_repair(layout: Layout,
                                plan: FolderRepairPlan) -> tuple[str, ...]:
    """Create exactly the previewed missing folder, or nothing.

    Safety shape: preview first, then under the single-writer lock the
    unclosed-journal check, the card fingerprint and the whole repair
    preview are repeated, and the folder is made with a plain mkdir
    (no parents, no exist-ok), so a race refuses instead of clobbering.
    No file is written, so there is nothing to back up, hash or undo,
    and the file journal schema is deliberately not stretched to
    pretend otherwise: a stop part way leaves either no folder or the
    empty folder that was previewed. That is the honest limit; undo
    of a created empty folder is not offered.
    """
    if plan.refusals:
        raise Refusal(" ".join(plan.refusals) + " Nothing was created.",
                      code="plan_not_ok")
    if not plan.folders:
        raise Refusal(plan.summary() + " Nothing was created.",
                      code="empty_plan")
    if tuple(plan.folders) != REPAIRABLE_FOLDERS:
        raise Refusal("That repair preview names folders Studio does "
                      "not create. Nothing was created.",
                      code="forbidden_target")
    unclosed = find_unclosed_journals(layout)
    if unclosed:
        raise Refusal(unclosed[0]["message"], code=unclosed[0]["code"])
    _check_fingerprint(layout, plan.card_fingerprint)
    with _writer_lock(layout):
        unclosed = find_unclosed_journals(layout)
        if unclosed:
            raise Refusal(unclosed[0]["message"], code=unclosed[0]["code"])
        _check_fingerprint(layout, plan.card_fingerprint)
        current = plan_missing_folder_repair(layout)
        if current.refusals or current.folders != plan.folders:
            raise DriftRefusal(
                "The Encore folder no longer matches the repair "
                f"preview. Nothing was created. Look at "
                f"{target_words(layout.kind).the}, then "
                "preview the repair again.")
        if _free(layout.switch_dir) <= 0:
            raise Refusal(f"There is no free space {target_words(layout.kind).on_low} that "
                          "Studio can see. Nothing was created.",
                          code="no_space")
        for name in plan.folders:
            try:
                (layout.game_dir / name).mkdir()
            except FileExistsError:
                raise DriftRefusal(
                    f"{name} appeared at the last moment, so Studio "
                    "left it exactly as it found it.")
            made = layout.game_dir / name
            if made.is_symlink() or not made.is_dir():
                raise Refusal(f"{name} did not come back as a plain "
                              f"folder, so check {target_words(layout.kind).the} before staging "
                              "anything.")
    return plan.folders


def _save_copy_bytes(layout: Layout) -> int:
    """A cheap estimate of the save copy a card change writes into
    the PC library after its space check: the summed file sizes
    under save_sources, capped at MAX_SAVE_BYTES, the cap copy_saves
    itself enforces. The walk is the saves module's own, so a walk
    refusal (a link in the saves, an unreadable folder, too many
    files) stays a refusal here, before any space number is
    believed. Sizes only; nothing is hashed or copied."""
    from .saves import MAX_SAVE_BYTES, _walk, save_sources
    total = 0
    for _rel, path in save_sources(layout):
        try:
            files = _walk(path) if path.is_dir() else [path]
            for f in files:
                total += f.stat().st_size
                if total >= MAX_SAVE_BYTES:
                    return MAX_SAVE_BYTES
        except OSError as exc:
            raise Refusal(
                f"Studio could not read {path.name} {target_words(layout.kind).on_low} "
                f"({exc.strerror or exc}), so it cannot tell what the "
                "save copy before this change would need. Nothing was "
                "written.", code="save_unreadable")
    return total


def _apply_space(layout, plan, card_free_bytes, library_free_bytes):
    library_cost = plan.library_byte_cost
    if any(o.volume == "card" for o in plan.operations):
        # The save copy is written into the library after this check
        # (_copy_saves_first), so what it needs counts here, or a
        # change could pass the check and then fail on the copy, or
        # squeeze the library it was measured against (row 578).
        library_cost += _save_copy_bytes(layout)
    refusals = _space_refusals(
        plan.card_byte_cost, library_cost,
        _free(layout.switch_dir) if card_free_bytes is None else card_free_bytes,
        _free(layout.library_dir) if library_free_bytes is None else library_free_bytes,
        _same_volume(layout.switch_dir, layout.library_dir), layout.kind)
    if refusals:
        raise Refusal(" ".join(refusals), code="no_space")



def _check_plan_drift(layout: Layout, plan: Plan) -> None:
    problems = []
    seen = set()
    for op in plan.operations:
        _check_target(layout, op.target)
        # The volume is derived from the target, never trusted from the
        # plan object: a stored or hand-made plan claiming a card target
        # is on the PC would otherwise skip the card fingerprint, the
        # old-folder pause, the joined check and the card space cost.
        op.volume = _volume_of(layout, op.target)
        if op.target.is_symlink():
            raise Refusal(f"{op.target.name} is a link, so Studio will "
                          "not read or write through it. Nothing was "
                          "written.", code="symlink_target")
        ref = _ref(layout, op.target)
        key = (ref["root"], conflict_key(ref["path"]))
        if key in seen:
            raise Refusal(f"This change touches {op.target.name} twice in "
                          "one place, so nothing was written.",
                          code="duplicate_target")
        seen.add(key)
        if op.source is not None:
            problem = _source_problem(layout, op.source)
            if problem:
                raise Refusal(f"Studio will not read {op.source.name}: "
                              f"{problem}. Nothing was written.",
                              code="forbidden_source")
        if op.kind not in ("add", "replace", "remove"):
            raise Refusal(f"Unknown change kind: {op.kind}. Nothing was written.")
        if (op.volume == "card" and op.kind in ("add", "replace")
                and op.source is not None and _has_joined_sidecar(op.source)):
            raise Refusal(JOINED_TRACKS_GATED + " Nothing was written.",
                          code="gated")
        if op.content is not None and op.kind in ("add", "replace"):
            import hashlib as _hashlib
            if (_hashlib.sha256(op.content).hexdigest() != op.source_sha256
                    or len(op.content) != op.source_size):
                problems.append(f"{op.target.name} changed since the preview")
        if op.source is not None and op.kind in ("add", "replace"):
            if (not op.source.is_file() or sha256_file(op.source) != op.source_sha256
                    or op.source.stat().st_size != op.source_size):
                problems.append(f"{op.source.name} changed since the preview")
        if op.kind == "add" and _folded_siblings(op.target):
            problems.append(f"{op.target.name} appeared since the preview")
        if op.kind in ("replace", "remove"):
            # The same exact-spelling test the last-moment check applies,
            # made here before anything is written: otherwise a case-only
            # rename (song.adx on disk, Song.adx in the plan) passes this
            # check and stops the change part way through.
            if [e.name for e in _folded_siblings(op.target)] != [op.target.name]:
                problems.append(f"{op.target.name} is spelled differently on "
                                "disk now, or has a same-name twin")
            elif (not op.target.is_file() or sha256_file(op.target) != op.existing_sha256
                    or op.target.stat().st_size != op.existing_size):
                problems.append(f"{op.target.name} changed since the preview")
    if problems:
        raise DriftRefusal("Things no longer match the preview: " +
                           "; ".join(problems) + ". Nothing was written. "
                           f"Look at {target_words(layout.kind).the} and "
                           "the library, then preview "
                           "the change again.")
    if any(_in_tracks(layout, o.target) for o in plan.operations) and (
            layout.custom_tracks.is_symlink()
            or not layout.custom_tracks.is_dir()):
        raise Refusal("custom_tracks is not there as a plain folder, so "
                      "Studio will not create it behind a file change. "
                      "Use the folder repair on the Folder tab first. "
                      "Nothing was written.", code="missing_folder")
    if any(_in_mods(layout, o.target) for o in plan.operations) and (
            layout.mods_dir.is_symlink() or not layout.mods_dir.is_dir()):
        raise Refusal(mods_folder_missing(layout) + " Nothing was written.",
                      code="missing_folder")
    if any(o.volume == "card" for o in plan.operations) and layout.staging_refusal:
        raise Refusal(layout.staging_refusal + " Nothing was written.",
                      code="old_folder")
    # The 64 cap again, on the card as it is now: tracks copied on by
    # hand between Review and the yellow button are not drift on any
    # named file, so without this an approved queue could land a 65th
    # valid track. Only a change that adds or replaces a card track is
    # gated, so disabling out of an over-64 card is never blocked.
    if any(o.volume == "card" and o.kind in ("add", "replace")
           and is_adx_leaf(o.target.name) and _in_tracks(layout, o.target)
           for o in plan.operations):
        probe = Plan(plan.description, list(plan.operations))
        _cap_check(layout, probe)
        if probe.refusals:
            raise Refusal(" ".join(probe.refusals) + " Nothing was written.",
                          code="cap")


def _notify(progress_callback, phase: str, done: int, total: int) -> None:
    """Progress is a courtesy, never a transaction input: a callback
    that raises cannot stop a journalled change part way."""
    if progress_callback is not None:
        try:
            progress_callback(phase, done, total)
        except Exception:
            pass


def apply_plan(layout: Layout, plan: Plan, card_free_bytes: int | None = None,
               library_free_bytes: int | None = None,
               progress_callback=None) -> TransactionResult:
    """progress_callback(phase, done, total), phases "staged_and_backed_up",
    "step_done" and "closed". Counts of recorded steps only, never a
    time estimate, and there is no cancel: a journalled change is not
    stopped part way by a button."""
    if plan.undoes is not None:
        raise Refusal("That is an undo preview. Apply it as an undo, so "
                      "the journal records what it undoes. Nothing was "
                      "written.", code="undo_plan")
    _check_seal(plan)
    if not plan.ok:
        raise Refusal("This change was not applied. " +
                      " ".join(plan.refusals + plan.conflicts) +
                      " Nothing was written.", code="plan_not_ok")
    if not plan.operations:
        raise Refusal("This change has nothing in it, so nothing was written.",
                      code="empty_plan")
    unclosed = find_unclosed_journals(layout)
    if unclosed:
        raise Refusal(unclosed[0]["message"], code=unclosed[0]["code"])
    _check_plan_drift(layout, plan)
    if any(o.volume == "card" for o in plan.operations):
        _check_fingerprint(layout, plan.card_fingerprint)
    _apply_space(layout, plan, card_free_bytes, library_free_bytes)
    with _writer_lock(layout):
        return _apply_plan_locked(layout, plan, card_free_bytes, library_free_bytes,
                                  progress_callback)


def _apply_plan_locked(layout, plan, card_free_bytes=None, library_free_bytes=None,
                       progress_callback=None):
    _check_seal(plan)
    if not plan.ok:
        raise Refusal("This change was not applied. " +
                      " ".join(plan.refusals + plan.conflicts) +
                      " Nothing was written.", code="plan_not_ok")
    if not plan.operations:
        raise Refusal("This change has nothing in it, so nothing was written.",
                      code="empty_plan")
    # Everything again under the lock: journal, drift, card, and space
    # for a stored plan, before the journal or any target write.
    unclosed = find_unclosed_journals(layout)
    if unclosed:
        raise Refusal(unclosed[0]["message"], code=unclosed[0]["code"])
    _check_plan_drift(layout, plan)
    if any(o.volume == "card" for o in plan.operations):
        _check_fingerprint(layout, plan.card_fingerprint)
    _apply_space(layout, plan, card_free_bytes, library_free_bytes)
    if any(o.volume == "card" for o in plan.operations):
        _copy_saves_first(layout, "Before: " + plan.description)

    txid = _new_txid()
    for d in (_journal_dir(layout), layout.library_dir / "backups" / txid):
        d.mkdir(parents=True, exist_ok=True)
    ops = [_serialize_op(layout, op, i, txid)
           for i, op in enumerate(plan.operations)]
    journal = _journal_dir(layout) / f"{txid}.jsonl"
    _create_journal(journal, {"event": "begin", "id": txid, "kind": "change",
                              "card_fingerprint": plan.card_fingerprint,
                              "description": plan.description,
                              "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                              "operations": ops})
    _register_journal(layout, txid)
    try:
        # Every staged copy and backup first, read back by hash, before targets
        # changes. A card copy is removed only in the second pass, when
        # its PC backup and any new master already read back correctly.
        for op, data in zip(plan.operations, ops):
            if data["staged"] and op.content is not None:
                staged_path = _from_ref(layout, data["staged"])
                # The staged copy lands beside its target: prove
                # the target's folder is still the plain folder the
                # drift check saw before writing even the scratch
                # copy (Blocker 1).
                _verify_containment_now(layout, op.target)
                staged_path.parent.mkdir(parents=True, exist_ok=True)
                with open(staged_path, "wb") as fh:
                    fh.write(op.content)
                    fh.flush()
                    os.fsync(fh.fileno())  # durable, like every staged copy
                if sha256_file(staged_path) != op.source_sha256:
                    raise Refusal(
                        f"The staged copy of {op.target.name} did not "
                        "read back with the expected hash, so the "
                        "change stopped. The journal on this PC says "
                        "how far it got.")
            elif data["staged"]:
                _verify_containment_now(layout, op.target)
                _copy_verified(op.source, _from_ref(layout, data["staged"]),
                               op.source_sha256,
                               f"The staged copy of {op.target.name}")
            if data["backup"]:
                _copy_verified(op.target, _from_ref(layout, data["backup"]),
                               op.existing_sha256,
                               f"The PC backup of {op.target.name}")
        _append_journal(journal, {"event": "staged_and_backed_up", "id": txid})
        _notify(progress_callback, "staged_and_backed_up", 0, len(ops))
        for step, (op, data) in enumerate(zip(plan.operations, ops), 1):
            op.target.parent.mkdir(parents=True, exist_ok=True)
            if op.kind == "add":
                _commit_add(layout, _from_ref(layout, data["staged"]), op.target)
            elif op.kind == "replace":
                _just_before_mutation(layout, op.target, op.existing_sha256)
                os.replace(_from_ref(layout, data["staged"]), op.target)
            elif op.kind == "remove":
                _just_before_mutation(layout, op.target, op.existing_sha256)
                op.target.unlink()
            if op.kind != "remove" and sha256_file(op.target) != op.source_sha256:
                raise Refusal(f"{op.target.name} did not read back with the expected hash after the copy.")
            _append_journal(journal, {"event": "step_done", "id": txid,
                                      "index": data["index"]})
            _notify(progress_callback, "step_done", step, len(ops))
    except BaseException as exc:
        try:
            _append_journal(journal, {"event": "error", "id": txid, "error": _error_text(exc)})
        except OSError:
            pass  # the journal stays unclosed; do not mask the real error
        raise
    _append_journal(journal, {"event": "closed", "id": txid, "outcome": "committed"})
    _notify(progress_callback, "closed", len(ops), len(ops))
    return TransactionResult(txid, plan.description, journal,
                             tuple(plan.exact_files(layout)))


# ---------------------------------------------------------------- undo

def _last_undoable(layout: Layout):
    """Newest by journal index order, never mtime. A closed undo journal
    naming what it undoes is the single truth, so there is no second
    append to the original to crash between."""
    journals = _journals(layout)
    undone = {r[0]["undoes"] for _, r in journals
              if r[0]["kind"] == "undo" and r[-1]["event"] == "closed"
              and r[-1].get("outcome") == "committed"}
    try:
        order = json.loads(_index_path(layout).read_text(encoding="utf-8"))["ids"]
    except (OSError, ValueError, KeyError):
        order = []
    rank = {txid: i for i, txid in enumerate(order)}
    candidates = [(rank.get(r[0]["id"], -1), path.name, path, r[0])
                  for path, r in journals
                  if r[0]["kind"] == "change" and r[-1]["event"] == "closed"
                  and r[-1].get("outcome") == "committed"
                  and r[0]["id"] not in undone]
    return max(candidates) if candidates else None


def _undo_problems(layout: Layout, ops: list[dict]) -> list[str]:
    """Why the recorded change cannot be undone right now. Targets
    outside custom_tracks and the PC library raise, as everywhere:
    a journal naming saves is never an undo instruction."""
    problems = []
    for op in ops:
        target = _from_ref(layout, op["target"])
        bad = _journal_paths_problem(layout, op)
        if bad:
            raise Refusal(bad + " Undo will not act on that journal.",
                          code="forbidden_target")
        if target.is_symlink():
            problems.append(f"{target.name} is a link now")
            continue
        if op["kind"] in ("add", "replace"):
            if not target.is_file():
                problems.append(f"{target.name} is missing")
            elif [e.name for e in _folded_siblings(target)] != [target.name]:
                # Same test as the last-moment check, so an undo is
                # refused up front, never stopped half done.
                problems.append(f"{target.name} is spelled differently on "
                                "disk now, or has a same-name twin")
            elif sha256_file(target) != op["source_sha256"]:
                problems.append(f"{target.name} was changed by hand or another tool")
        if op["kind"] == "remove" and _folded_siblings(target):
            problems.append(f"{target.name} is back already, with unknown contents")
        if op.get("backup"):
            backup = _from_ref(layout, op["backup"])
            if (backup.is_symlink() or not backup.is_file()
                    or sha256_file(backup) != op["existing_sha256"]):
                problems.append(f"the PC backup of {target.name} is missing or changed")
    return problems


def _undo_operations(layout: Layout, begin: dict) -> list[Operation]:
    """The undo as Review operations, in the order undo performs it:
    an added file is removed (safety copy on the PC first), a replaced
    file is replaced from its PC backup, a removed file is added back
    from its PC backup. Plan cost arithmetic then matches the undo
    peak exactly: staged restores, a safety copy of everything removed
    or replaced, and the journal."""
    out = []
    for op in reversed(begin["operations"]):
        target = _from_ref(layout, op["target"])
        backup = _from_ref(layout, op["backup"]) if op.get("backup") else None
        if op["kind"] == "add":
            out.append(Operation("remove", target, None, None, 0,
                                 op["source_sha256"], op["source_size"],
                                 op["volume"]))
        elif op["kind"] == "replace":
            out.append(Operation("replace", target, backup,
                                 op["existing_sha256"], op["existing_size"],
                                 op["source_sha256"], op["source_size"],
                                 op["volume"]))
        else:
            out.append(Operation("add", target, backup,
                                 op["existing_sha256"], op["existing_size"],
                                 None, 0, op["volume"]))
    return out


def _undo_cap_refusals(layout: Layout, operations: list[Operation]) -> list[str]:
    """Undoing a disable restores a card track; if tracks were copied on
    by hand since, that restore must not land a 65th valid track. An
    undo that only removes is never gated."""
    if not any(o.volume == "card" and o.kind in ("add", "replace")
               and is_adx_leaf(o.target.name) and _in_tracks(layout, o.target)
               for o in operations):
        return []
    probe = Plan("undo", list(operations))
    _cap_check(layout, probe)
    return probe.refusals


def _plan_signature(layout: Layout, plan: Plan) -> tuple:
    return (plan.undoes, tuple(
        (o.kind, _display(layout, o.target),
         _display(layout, o.source) if o.source else None,
         o.source_sha256, o.source_size, o.existing_sha256,
         o.existing_size, o.volume) for o in plan.operations))


def plan_undo_last(layout: Layout, card_free_bytes: int | None = None,
                   library_free_bytes: int | None = None) -> Plan:
    """Exact dry-run Review for undoing the latest undoable change.

    Writes nothing and raises nothing for the ordinary refusals: no
    change, a damaged or unclosed journal, the old folder, a card
    fingerprint mismatch, drift, a missing or changed PC backup, and
    space all come back as plan refusals beside the exact files and
    per-volume costs, so a Review can show what undo would attempt
    and why it cannot. plan.undoes names the recorded change.
    Applying goes through apply_undo_plan, which repeats every check
    under the writer lock. Undo never touches saves or settings.
    """
    plan = Plan("Undo the latest Studio change")
    unclosed = find_unclosed_journals(layout)
    if unclosed:
        plan.refusals.extend(u["message"] for u in unclosed)
        return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)
    found = _last_undoable(layout)
    if found is None:
        plan.refusals.append("There is no finished Studio change to undo.")
        plan.touches_card = False
        return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)
    begin = found[3]
    plan.description = f"Undo: {begin['description']}"
    plan.undoes = begin["id"]
    plan.touches_card = any(o["target"]["root"] == "card"
                            for o in begin["operations"])
    try:
        plan.operations = _undo_operations(layout, begin)
        problems = _undo_problems(layout, begin["operations"])
    except Refusal as exc:
        plan.operations = []
        plan.refusals.append(exc.message)
        return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)
    except OSError as exc:
        plan.refusals.append(f"A recorded file cannot be read ({exc}), "
                             "so undo will not guess.")
        return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)
    if problems:
        plan.refusals.append(
            "Things no longer match what Studio recorded: " +
            "; ".join(problems) + ". Nothing would be overwritten. "
            "The card and the library are the truth; check those files first.")
    if plan.touches_card and not layout.staging_refusal:
        try:
            _check_fingerprint(layout, begin.get("card_fingerprint"))
        except Refusal as exc:
            plan.refusals.append(exc.message)
    plan.refusals.extend(_undo_cap_refusals(layout, plan.operations))
    plan.warnings.append(
        "Undo puts back only the files that change touched. It never "
        "touches your saves or settings, and it keeps a PC safety copy "
        "of anything it removes or replaces.")
    finished = _finish_plan(layout, plan, card_free_bytes, library_free_bytes)
    # The fingerprint that matters is the one in the journal, not a
    # fresh reading of whatever card is in now.
    finished.card_fingerprint = begin.get("card_fingerprint")
    return _seal_plan(finished)


def apply_undo_plan(layout: Layout, plan: Plan,
                    card_free_bytes: int | None = None,
                    library_free_bytes: int | None = None) -> TransactionResult:
    """Apply an undo preview, or nothing.

    Under the writer lock the latest undoable change must still be the
    previewed one, the rebuilt exact operations must match the
    preview, and the journal, card fingerprint, drift, backups and
    space are all rechecked before any write. A hand-made or stale
    preview refuses rather than steering the undo."""
    if plan.undoes is None:
        raise Refusal("That is not an undo preview. Nothing was written.",
                      code="not_undo_plan")
    _check_seal(plan)
    if not plan.ok:
        raise Refusal("This undo was not applied. " +
                      " ".join(plan.refusals + plan.conflicts) +
                      " Nothing was written.", code="plan_not_ok")
    unclosed = find_unclosed_journals(layout)
    if unclosed:
        raise Refusal(unclosed[0]["message"], code=unclosed[0]["code"])
    with _writer_lock(layout):
        return _undo_last_locked(layout, card_free_bytes, library_free_bytes,
                                 preview=plan)


def undo_last(layout: Layout, card_free_bytes: int | None = None,
              library_free_bytes: int | None = None) -> TransactionResult:
    """Undo the last committed change, exactly the files it touched.

    Studio writes only the journalled targets: never saves, settings,
    the game, the NRO, or unmanaged files the change did not touch.
    Undo can refuse on drift, a missing backup, a damaged or unclosed
    journal, space, or a card fingerprint mismatch. The fingerprint
    catches the ordinary wrong card; its limits are in card_fingerprint.
    """
    unclosed = find_unclosed_journals(layout)
    if unclosed:
        raise Refusal(unclosed[0]["message"], code=unclosed[0]["code"])
    if _last_undoable(layout) is None:
        raise Refusal("There is no finished Studio change to undo.",
                      code="nothing_to_undo")
    with _writer_lock(layout):
        return _undo_last_locked(layout, card_free_bytes, library_free_bytes)


def _undo_last_locked(layout, card_free_bytes=None, library_free_bytes=None,
                      preview: Plan | None = None):
    unclosed = find_unclosed_journals(layout)
    if unclosed:
        raise Refusal(unclosed[0]["message"], code=unclosed[0]["code"])
    found = _last_undoable(layout)
    if found is None:
        raise Refusal("There is no finished Studio change to undo.",
                      code="nothing_to_undo")
    _, _, original_path, begin = found
    ops = begin["operations"]
    if preview is not None:
        rebuilt = Plan(preview.description, _undo_operations(layout, begin),
                       undoes=begin["id"])
        if (preview.undoes != begin["id"]
                or preview.card_fingerprint != begin.get("card_fingerprint")
                or _plan_signature(layout, preview)
                != _plan_signature(layout, rebuilt)):
            raise DriftRefusal(
                "The latest change no longer matches the undo preview, "
                "so Studio will not undo from a stale preview. Preview "
                "the undo again. Nothing was written.")
    if (any(op["target"]["root"] == "card" for op in ops)
            and layout.staging_refusal):
        raise Refusal(layout.staging_refusal, code="old_folder")
    if any(op["target"]["root"] == "card" for op in ops):
        _check_fingerprint(layout, begin.get("card_fingerprint"))

    # The folder checks apply makes, repeated under the lock: the
    # preview's check can be minutes old, and restoring a file must not
    # quietly recreate a custom_tracks or mods folder the player removed.
    targets = [_from_ref(layout, op["target"]) for op in ops]
    if any(_in_tracks(layout, t) for t in targets) and (
            layout.custom_tracks.is_symlink()
            or not layout.custom_tracks.is_dir()):
        raise Refusal("custom_tracks is not there as a plain folder, so "
                      "Studio will not create it behind an undo. Use the "
                      "folder repair on the Folder tab first. Nothing was "
                      "written.", code="missing_folder")
    if any(_in_mods(layout, t) for t in targets) and (
            layout.mods_dir.is_symlink() or not layout.mods_dir.is_dir()):
        raise Refusal(mods_folder_missing(layout) + " Nothing was written.",
                      code="missing_folder")

    problems = _undo_problems(layout, ops)
    cap = _undo_cap_refusals(layout, _undo_operations(layout, begin))
    if cap and not problems:
        raise Refusal("Undo stopped: " + " ".join(cap)
                      + " Nothing was written.", code="cap")
    if problems:
        raise DriftRefusal(
            "Undo stopped because things no longer match what Studio "
            "recorded: " + "; ".join(problems) + ". Nothing was overwritten. "
            "The card and the library are the truth; check those files first.")

    # Conservative peak: a safety copy on the PC for everything removed
    # or replaced, a staged restore beside every restored target, journal.
    card_cost = sum(op["existing_size"] for op in ops
                    if op["volume"] == "card" and op["kind"] in ("replace", "remove"))
    library_cost = (JOURNAL_ALLOWANCE
                    + sum(op["source_size"] for op in ops
                          if op["kind"] in ("add", "replace"))
                    + sum(op["existing_size"] for op in ops
                          if op["volume"] == "library"
                          and op["kind"] in ("replace", "remove")))
    if any(op["volume"] == "card" for op in ops):
        # The save copy an undo writes first counts too (row 578).
        library_cost += _save_copy_bytes(layout)
    refusals = _space_refusals(
        card_cost, library_cost,
        _free(layout.switch_dir) if card_free_bytes is None else card_free_bytes,
        _free(layout.library_dir) if library_free_bytes is None else library_free_bytes,
        _same_volume(layout.switch_dir, layout.library_dir), layout.kind)
    if refusals:
        raise Refusal("Undo stopped: " + " ".join(refusals), code="no_space")
    if any(op["volume"] == "card" for op in ops):
        _copy_saves_first(layout, "Before undo: " + begin["description"])

    txid = _new_txid()
    for d in (_journal_dir(layout), layout.library_dir / "backups" / txid):
        d.mkdir(parents=True, exist_ok=True)
    journal = _journal_dir(layout) / f"{txid}.jsonl"
    description = f"Undo: {begin['description']}"
    _create_journal(journal, {"event": "begin", "id": txid, "kind": "undo",
                              "card_fingerprint": begin.get("card_fingerprint"),
                              "undoes": begin["id"], "description": description,
                              "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                              "operations": ops})
    _register_journal(layout, txid)
    staged_paths: list[Path] = []
    try:
        # Pass 1: every safety copy and every staged restore first,
        # each read back by hash, before anything on the card or in
        # the library changes. A failure here has changed nothing.
        for op in reversed(ops):
            target = _from_ref(layout, op["target"])
            if op["kind"] in ("add", "replace"):
                keep = (layout.library_dir / "backups" / txid
                        / f"{op['index']:03d}-{target.name}")
                _copy_verified(target, keep, op["source_sha256"],
                               f"The safety copy of {target.name}")
            if op["kind"] in ("replace", "remove"):
                staged = target.parent / f".encore-studio-{txid}-{op['index']:03d}.tmp"
                staged_paths.append(staged)
                _verify_containment_now(layout, target)
                _copy_verified(_from_ref(layout, op["backup"]), staged,
                               op["existing_sha256"],
                               f"The restored copy of {target.name}")
        _append_journal(journal, {"event": "staged_and_backed_up", "id": txid})
    except BaseException as exc:
        # Nothing was mutated, so this undo closes itself out: the
        # staged copies this undo wrote go away, the error is
        # recorded, and the journal closes aborted_clean, which
        # find_unclosed_journals and _last_undoable treat as
        # closed-not-committed, so the original change stays undoable.
        for staged in staged_paths:
            try:
                staged.unlink()
            except OSError:
                pass
        try:
            _append_journal(journal, {"event": "error", "id": txid, "error": _error_text(exc)})
            _append_journal(journal, {"event": "closed", "id": txid,
                                      "outcome": "aborted_clean"})
        except OSError:
            pass  # the journal stays unclosed; do not mask the real error
        raise
    try:
        # Pass 2: the mutations, in the same reversed order, from the
        # copies pass 1 staged and verified. A failure here leaves an
        # unclosed undo journal, which recovery can finish or roll
        # back from the observed hashes (see _recovery_context).
        for op in reversed(ops):
            target = _from_ref(layout, op["target"])
            staged = target.parent / f".encore-studio-{txid}-{op['index']:03d}.tmp"
            if op["kind"] == "add":
                _just_before_mutation(layout, target, op["source_sha256"])
                target.unlink()
            elif op["kind"] == "remove":
                _commit_add(layout, staged, target)  # restoring is an add: no clobber
            else:  # replace
                _just_before_mutation(layout, target, op["source_sha256"])
                os.replace(staged, target)
            if op["kind"] in ("replace", "remove") \
                    and sha256_file(target) != op["existing_sha256"]:
                raise Refusal(f"{target.name} did not read back with the expected hash after the restore.")
            _append_journal(journal, {"event": "step_done", "id": txid,
                                      "index": op["index"]})
    except BaseException as exc:
        try:
            _append_journal(journal, {"event": "error", "id": txid, "error": _error_text(exc)})
        except OSError:
            pass  # the journal stays unclosed; do not mask the real error
        raise
    _append_journal(journal, {"event": "closed", "id": txid, "outcome": "committed"})
    return TransactionResult(
        txid, description, journal,
        tuple(_display(layout, _from_ref(layout, op["target"])) for op in ops))


# ---------------------------------------------------------------- recovery

def _journal_paths_problem(layout: Layout, op: dict) -> str | None:
    """Why a journal operation's paths must not even be read, or None.

    The checksum catches accidents, not a hand-edited journal, so a
    target outside custom_tracks and the PC library, a backup outside
    the PC backups folder, or a staged copy not beside its target is
    refused before any of them is hashed. That is what keeps a forged
    journal from steering assessment or undo into the game or saves."""
    target = _from_ref(layout, op["target"])
    try:
        _check_target(layout, target)
    except Refusal as exc:
        return exc.message
    if op["target"]["root"] != op["volume"]:
        return f"{target.name}: the journal target is not believable."
    if op.get("backup"):
        backup = _from_ref(layout, op["backup"])
        if (op["backup"]["root"] != "library"
                or not is_within(backup, layout.library_dir / "backups")):
            return f"{target.name}: the journal backup is not a PC change copy."
    if op.get("staged"):
        staged = _from_ref(layout, op["staged"])
        if staged.parent != target.parent:
            return f"{target.name}: the journal staged copy is not beside its target."
    return None


def _observe(path: Path | None, digest: str | None) -> str:
    if path is None or digest is None:
        return "not_applicable"
    try:
        if path.is_symlink():
            return "other"  # a link is named, never read through
        if not path.exists():
            return "absent"
        if not path.is_file():
            return "other"
        return "good" if sha256_file(path) == digest else "bad"
    except OSError:
        return "read_error"  # never classified as absent


def assess_recovery(layout: Layout) -> list[dict]:
    """Fail-closed observed-hash states for unclosed journals. Writes
    nothing, deletes nothing, and offers no automatic finish or rollback.

    Step records are advisory; observed hashes are the truth. A not-done
    remove has no staged temp, so finishability exempts removes after a
    rehash. Part-done includes an absent replace target, PC-only changes
    need no card, and read errors are distinct from absence. Damaged
    journals and wrong cards are states, not guesses. Actually finishing,
    rolling back, setting aside and pruning need product decisions and
    Windows and card filesystem proof that do not exist here, so the
    action is always none_automatic.
    """
    valid, problems = _journal_states(layout)
    out = [{"id": txid, "state": "damaged_journal", "action": "none_automatic",
            "detail": p, "operations": []} for txid, p in problems]
    for path, records in valid:
        if records[-1]["event"] == "closed":
            continue
        begin, txid, undo = records[0], records[0]["id"], records[0]["kind"] == "undo"
        card_ops = any(o["target"]["root"] == "card" for o in begin["operations"])
        if card_ops:
            try:
                _check_fingerprint(layout, begin.get("card_fingerprint"))
            except Refusal as exc:
                out.append({"id": txid, "state": "wrong_card",
                            "action": "none_automatic", "detail": str(exc),
                            "operations": []})
                continue
        bad = next((b for b in (_journal_paths_problem(layout, o)
                                for o in begin["operations"]) if b), None)
        if bad:
            out.append({"id": txid, "state": "contradictory",
                        "action": "none_automatic", "kind": begin["kind"],
                        "detail": bad + " Studio did not read any of the "
                                  "files that journal names.",
                        "operations": []})
            continue
        rows = []
        for op in begin["operations"]:
            target = _from_ref(layout, op["target"])
            if not undo:
                before = None if op["kind"] == "add" else op["existing_sha256"]
                after = None if op["kind"] == "remove" else op["source_sha256"]
                staged = _from_ref(layout, op["staged"]) if op.get("staged") else None
                backup = _from_ref(layout, op["backup"]) if op.get("backup") else None
            else:
                before = None if op["kind"] == "remove" else op["source_sha256"]
                after = None if op["kind"] == "add" else op["existing_sha256"]
                staged = (None if op["kind"] == "add" else target.parent /
                          f".encore-studio-{txid}-{op['index']:03d}.tmp")
                backup = (_from_ref(layout, op["backup"]) if op["kind"] == "remove"
                          else layout.library_dir / "backups" / txid /
                          f"{op['index']:03d}-{target.name}")
            try:
                if target.is_symlink():
                    observed = "other"
                elif not target.exists():
                    observed = "absent"
                elif not target.is_file():
                    observed = "other"
                else:
                    digest = sha256_file(target)
                    observed = ("before" if digest == before else
                                "after" if digest == after else "other")
            except OSError:
                observed = "read_error"
            # Absent is before or after only when that side is absence;
            # an absent replace is its own intermediate observation.
            state = observed
            if observed == "absent":
                state = ("before" if before is None else
                         "after" if after is None else "absent_replace")
            rows.append({"index": op["index"], "kind": op["kind"],
                         "target": _display(layout, target), "state": state,
                         "staged": _observe(staged, after),
                         "backup": _observe(backup, before if not undo or op["kind"] != "remove" else after),
                         "after_is_absence": after is None,
                         "before_is_absence": before is None})
        states = {r["state"] for r in rows}
        if "read_error" in states or any("read_error" in (r["staged"], r["backup"]) for r in rows):
            state = "read_error"
        elif "other" in states:
            state = "contradictory"
        elif states == {"before"}:
            state = "all_old"
        elif states == {"after"}:
            state = "all_new"
        else:
            state = "part_done"
        finishable = state in ("all_old", "part_done", "all_new") and all(
            r["state"] == "after" or r["after_is_absence"] and r["state"] == "before"
            or r["staged"] == "good" for r in rows)
        rollbackable = state in ("all_old", "part_done", "all_new") and all(
            r["state"] == "before" or r["before_is_absence"] and r["state"] == "after"
            or r["backup"] == "good" for r in rows)
        out.append({"id": txid, "state": state, "action": "none_automatic",
                    "kind": begin["kind"], "pc_only": not card_ops,
                    "finishable_in_principle": finishable,
                    "rollbackable_in_principle": rollbackable,
                    "detail": ("Observed hashes only. Studio has written "
                               "nothing and will not finish, roll back or set "
                               "this aside on its own."),
                    "operations": rows})
    return out


# ---------------------------------------------------------------- history

@dataclass(frozen=True)
class BackupInfo:
    """One PC backup file, expected or found. state: "present",
    "missing", "changed", "orphan" (on disk, named by no valid
    journal) or "symlink" (never read through)."""
    path: Path
    display: str
    transaction_id: str | None
    size: int
    expected_size: int | None
    state: str
    hash_ok: bool | None


@dataclass(frozen=True)
class HistoryEntry:
    id: str
    created_utc: str | None
    kind: str  # "change" or "undo"
    description: str
    files: tuple[str, ...]
    closed: bool
    outcome: str | None  # "committed", "rolled_back" or None
    state: str  # outcome, or "unclosed"
    undoable: bool
    not_undoable_reason: str
    undoes: str | None
    undone_by: str | None
    touches_card: bool
    backup_bytes: int
    backups: tuple[BackupInfo, ...]
    journal: Path

    @property
    def summary(self) -> str:
        return self.description


@dataclass(frozen=True)
class HistoryReport:
    """Newest first, by journal index order, never mtime. A damaged
    or missing-where-expected journal is a problem here and makes
    nothing undoable: history fails closed rather than reading clean."""
    entries: tuple[HistoryEntry, ...]
    problems: tuple[str, ...]
    backups: tuple[BackupInfo, ...]
    backups_total_bytes: int

    @property
    def ok(self) -> bool:
        return not self.problems


def _expected_backups(layout: Layout, valid) -> dict[str, dict]:
    expected: dict[str, dict] = {}
    for _path, records in valid:
        begin = records[0]
        for op in begin["operations"]:
            if begin["kind"] == "undo" and op["kind"] in ("add", "replace"):
                target = _from_ref(layout, op["target"])
                rel = f"backups/{begin['id']}/{op['index']:03d}-{target.name}"
                expected.setdefault(rel, {"txid": begin["id"],
                                          "sha": op["source_sha256"],
                                          "size": op["source_size"]})
            if (op.get("backup") and op["backup"]["root"] == "library"
                    and op["backup"]["path"].startswith("backups/")):
                rel = op["backup"]["path"]
                owner = rel.split("/")[1] if rel.count("/") >= 2 else begin["id"]
                expected.setdefault(rel, {"txid": owner,
                                          "sha": op["existing_sha256"],
                                          "size": op["existing_size"]})
            if begin["kind"] == "change" and op["kind"] == "add":
                # A rollback safety copy, when one was made.
                target = _from_ref(layout, op["target"])
                rel = (f"backups/{begin['id']}/"
                       f"rollback-{op['index']:03d}-{target.name}")
                if (layout.library_dir / rel).exists():
                    expected.setdefault(rel, {"txid": begin["id"],
                                              "sha": op["source_sha256"],
                                              "size": op["source_size"]})
    return expected


def backups_inventory(layout: Layout) -> tuple[BackupInfo, ...]:
    """Every PC backup the valid journals name, plus every file under
    backups/ they do not. Reads backup files only, never the game,
    saves or card. Symlinks are named, never read through."""
    valid, _problems = _journal_states(layout)
    expected = _expected_backups(layout, valid)
    out: list[BackupInfo] = []
    seen = set()
    for rel, want in sorted(expected.items()):
        seen.add(rel)
        path = layout.library_dir / Path(rel)
        if path.is_symlink():
            out.append(BackupInfo(path, "PC library " + rel, want["txid"],
                                  0, want["size"], "symlink", None))
        elif not path.is_file():
            out.append(BackupInfo(path, "PC library " + rel, want["txid"],
                                  0, want["size"], "missing", None))
        else:
            try:
                ok = sha256_file(path) == want["sha"]
                size = path.stat().st_size
            except OSError:
                ok, size = False, 0
            out.append(BackupInfo(path, "PC library " + rel, want["txid"],
                                  size, want["size"],
                                  "present" if ok else "changed", ok))
    root = layout.library_dir / "backups"
    if root.is_dir():
        for path in sorted(root.rglob("*")):
            if not (path.is_file() or path.is_symlink()):
                continue
            rel = path.relative_to(layout.library_dir).as_posix()
            if rel in seen:
                continue
            if path.is_symlink():
                out.append(BackupInfo(path, "PC library " + rel, None, 0,
                                      None, "symlink", None))
            else:
                out.append(BackupInfo(path, "PC library " + rel, None,
                                      path.stat().st_size, None,
                                      "orphan", None))
    return tuple(out)


def transaction_history(layout: Layout) -> HistoryReport:
    """The Backups screen in core: every recorded change with its
    time, id, summary, exact files, journal state, backups and
    whether it can be undone right now, and why not when it cannot.
    Only the latest committed, not-yet-undone change can be undoable,
    and only when its undo preview is clean against this card and
    library. Writes nothing."""
    valid, problems = _journal_states(layout)
    backups = backups_inventory(layout)
    try:
        order = json.loads(_index_path(layout).read_text(encoding="utf-8"))["ids"]
    except (OSError, ValueError, KeyError):
        order = []
    rank = {txid: i for i, txid in enumerate(order)}
    undone_by = {r[0]["undoes"]: r[0]["id"] for _p, r in valid
                 if r[0]["kind"] == "undo" and r[-1]["event"] == "closed"
                 and r[-1].get("outcome") == "committed"}
    unclosed = [r for _p, r in valid if r[-1]["event"] != "closed"]
    candidate, undo_refusals = None, []
    if not problems and not unclosed:
        found = _last_undoable(layout)
        if found is not None:
            candidate = found[3]["id"]
            undo_refusals = plan_undo_last(layout).refusals
    entries = []
    for path, records in sorted(
            valid, key=lambda v: rank.get(v[1][0]["id"], -1), reverse=True):
        begin = records[0]
        closed = records[-1]["event"] == "closed"
        outcome = records[-1].get("outcome") if closed else None
        if begin["kind"] == "undo":
            files = tuple(f"{o.kind} {_display(layout, o.target)}"
                          for o in _undo_operations(layout, begin))
        else:
            files = tuple(
                f"{o['kind']} {_display(layout, _from_ref(layout, o['target']))}"
                for o in begin["operations"])
        mine = tuple(b for b in backups if b.transaction_id == begin["id"])
        undoable = begin["id"] == candidate and not undo_refusals
        if undoable:
            reason = ""
        elif problems:
            reason = "Studio's change journal cannot be trusted, so nothing is undoable."
        elif not closed:
            reason = "This change did not finish."
        elif outcome == "rolled_back":
            reason = "This change was rolled back."
        elif begin["kind"] == "undo":
            reason = "This is an undo, not a change to undo."
        elif begin["id"] in undone_by:
            reason = "Already undone."
        elif unclosed:
            reason = "An unfinished change needs attention first."
        elif begin["id"] == candidate:
            reason = " ".join(undo_refusals)
        else:
            reason = "Undo newer changes first."
        entries.append(HistoryEntry(
            begin["id"], begin.get("created_utc"), begin["kind"],
            begin["description"], files, closed, outcome,
            outcome or "unclosed", undoable, reason, begin.get("undoes"),
            undone_by.get(begin["id"]),
            any(o["target"]["root"] == "card" for o in begin["operations"]),
            sum(b.size for b in mine), mine, path))
    return HistoryReport(tuple(entries), tuple(m for _i, m in problems), backups,
                         sum(b.size for b in backups))


def save_backup_status(layout: Layout | None = None) -> dict:
    """Where save copies stand for this card: built, with the facts."""
    from .saves import list_save_copies, save_sources
    if layout is None:
        return {"state": "no_card", "available": False,
                "detail": "Choose your folder first. Studio copies your "
                          "saves to this PC before every change it makes."}
    sources = save_sources(layout)
    copies = list_save_copies(layout)
    _w = target_words(layout.kind)
    if not sources:
        detail = (f"No saves {_w.on_low} yet. Encore keeps them in "
                  "save/TitleData, save/UserData and game/UDATA, with its "
                  "settings and options.txt beside them. Studio will copy "
                  "them to this PC before every change once they are there.")
        return {"state": "no_saves", "available": False, "detail": detail,
                "copies": copies}
    detail = ("Studio copies your saves (save/TitleData, save/UserData and "
              "game/UDATA) with settings and options.txt to this PC before "
              f"every change it makes {_w.to}, recovery included, and "
              f"reads each copy back. It never writes saves {_w.to}.")
    return {"state": "ready", "available": True, "detail": detail,
            "copies": copies}


def _copy_saves_first(layout: Layout, why: str) -> None:
    from .saves import copy_saves
    copy_saves(layout, why)


# ---------------------------------------------------------- recovery acts
# User-chosen only, never automatic, and only where observed hashes
# prove the exact state. Narrow on purpose: one valid unclosed
# journal, no damaged journal beside it, this card by fingerprint,
# targets inside custom_tracks and the PC library, staged and backup
# paths exactly the ones this code writes, every file exactly before,
# exactly after, or an absent replace with both copies good. Anything
# else refuses with the reason and writes nothing. Damaged journals
# and contradictory states get an evidence copy at most. Undo
# journals are recoverable on the same terms, with the before/after
# model assess_recovery computes for them: before is the state the
# undo started from, after is the state it was restoring, finish is
# offered only once the undo's copies were staged and backed up, and
# rollback restores from the undo's own safety copies. Synthetic
# proof only; Windows and card filesystems unproven.

def _recovery_context(layout: Layout, txid: str, action: str):
    refusals: list[str] = []
    if action not in ("finish", "rollback"):
        return None, None, [], [f"Unknown recovery action: {action}."]
    valid, problems = _journal_states(layout)
    if problems:
        return None, None, [], [
            "Studio's change journal cannot be trusted: " + "; ".join(m for _i, m in problems)
            + ". Recovery will not act on a damaged journal; copy the "
              f"evidence and look at the PC library and "
              f"{target_words(layout.kind).the}."]
    unclosed = [(p, r) for p, r in valid if r[-1]["event"] != "closed"]
    mine = [(p, r) for p, r in unclosed if r[0]["id"] == txid]
    if not mine:
        return None, None, [], [f"{txid} is not an unfinished recorded change."]
    if len(unclosed) > 1:
        return None, None, [], [
            "More than one change is unfinished, so their order cannot "
            "be trusted. Studio will not finish or roll back any of them."]
    path, records = mine[0]
    begin = records[0]
    undo = begin["kind"] == "undo"
    staged_event = any(r.get("event") == "staged_and_backed_up"
                       for r in records)
    started = next((r["action"] for r in records
                    if r["event"] == "recovery_started"), None)
    if started is not None and started != action:
        refusals.append(f"A {started} of this change was already started, "
                        f"so Studio will not switch to {action} part way.")
    card_ops = any(o["target"]["root"] == "card" for o in begin["operations"])
    if card_ops and layout.staging_refusal:
        refusals.append(layout.staging_refusal)
    elif card_ops:
        try:
            _check_fingerprint(layout, begin.get("card_fingerprint"))
        except Refusal as exc:
            refusals.append(exc.message)
    done = {r["index"] for r in records if r["event"] == "recovery_step_done"}
    rows, targets = [], set()
    for op in begin["operations"]:
        target = _from_ref(layout, op["target"])
        row = {"op": op, "target": target, "state": "other",
               "staged": None, "backup": None}
        rows.append(row)
        try:
            _check_target(layout, target)
        except Refusal as exc:
            refusals.append(exc.message)
            continue
        key = (op["target"]["root"], conflict_key(op["target"]["path"]))
        if key in targets or op["target"]["root"] != op["volume"]:
            refusals.append(f"{target.name}: the journal target is not believable.")
            continue
        targets.add(key)
        # The paths the journal itself must name: for a change, this
        # journal's own staged copy and backup; for an undo, the
        # staged copy and backup of the change it undoes, named by
        # that change's id. Anything else is not a journal this code
        # wrote, so recovery will not act on it.
        owner = begin["undoes"] if undo else txid
        want_staged = (_ref(layout, target.parent /
                            f".encore-studio-{owner}-{op['index']:03d}.tmp")
                       if op["kind"] in ("add", "replace") else None)
        want_backup = ({"root": "library",
                        "path": f"backups/{owner}/{op['index']:03d}-{target.name}"}
                       if op["kind"] in ("replace", "remove") else None)
        sizes_ok = all(isinstance(op.get(k), int) and op[k] >= 0
                       for k in ("source_size", "existing_size"))
        hashes_ok = ((op["kind"] == "remove" or bool(op.get("source_sha256")))
                     and (op["kind"] == "add" or bool(op.get("existing_sha256"))))
        if (op.get("staged") != want_staged or op.get("backup") != want_backup
                or not sizes_ok or not hashes_ok):
            refusals.append(
                f"{target.name}: the staged copy, backup or hashes in the "
                "journal are not the ones Studio writes, so it will not act.")
            continue
        if undo:
            # The undo's before/after, the same model assess_recovery
            # computes: before is what the target held when the undo
            # started (the change's source contents, or absence for a
            # file the change removed); after is what the undo was
            # restoring (absence for a file the change added, the
            # backed-up contents for the rest). The copies recovery
            # works from are the undo's own: its staged restore beside
            # the target and its safety copy in this undo's backups.
            before = (op["source_sha256"] if op["kind"] in ("add", "replace")
                      else None)
            after = (op["existing_sha256"] if op["kind"] in ("replace", "remove")
                     else None)
            row["staged"] = (target.parent /
                             f".encore-studio-{txid}-{op['index']:03d}.tmp"
                             if op["kind"] in ("replace", "remove") else None)
            row["safety"] = (layout.library_dir / "backups" / txid /
                             f"{op['index']:03d}-{target.name}"
                             if op["kind"] in ("add", "replace") else None)
            row["backup"] = _from_ref(layout, want_backup) if want_backup else None
        else:
            before = None if op["kind"] == "add" else op["existing_sha256"]
            after = None if op["kind"] == "remove" else op["source_sha256"]
            row["staged"] = _from_ref(layout, want_staged) if want_staged else None
            row["backup"] = _from_ref(layout, want_backup) if want_backup else None
            row["safety"] = (layout.library_dir / "backups" / txid /
                             f"rollback-{op['index']:03d}-{target.name}")
        row["before"], row["after"] = before, after
        try:
            if target.is_symlink() or (target.exists() and not target.is_file()):
                observed = "other"
            elif not target.exists():
                observed = ("before" if before is None else
                            "after" if after is None else "absent_replace")
            else:
                digest = sha256_file(target)
                observed = ("before" if digest == before else
                            "after" if digest == after else "other")
        except OSError:
            observed = "read_error"
        # Folded siblings are a different file a card may see as this one.
        if [e.name for e in _folded_siblings(target)] not in ([], [target.name]):
            observed = "other"
        row["state"] = observed
        row["staged_good"] = _observe(row["staged"], after) == "good"
        row["backup_good"] = _observe(row["backup"], before) == "good"
        row["safety_good"] = _observe(row["safety"], before) == "good"
        row["rollback_safety"] = (layout.library_dir / "backups" / txid /
                                  f"rollback-{op['index']:03d}-{target.name}")
        row["rollback_temp"] = (target.parent /
                                f".encore-studio-{txid}-rollback-{op['index']:03d}.tmp")
        final = "after" if action == "finish" else "before"
        if observed in ("other", "read_error"):
            refusals.append(
                f"{target.name} is {'unreadable' if observed == 'read_error' else 'neither the old nor the new contents Studio recorded'}, "
                "so recovery will not guess.")
        elif op["index"] in done and observed != final:
            refusals.append(
                f"{target.name} was recorded recovered but no longer "
                "matches, so something changed it since. Studio stopped.")
        elif observed != final:
            if undo and action == "finish":
                # Finishing an undo works from the copies its pass 1
                # staged and verified: the staged restore for a
                # replace or remove, and the safety copy that makes
                # removing an added file safe to complete.
                if op["kind"] == "add" and not row["safety_good"]:
                    refusals.append(f"{target.name}: the undo's safety copy is missing or changed, so finishing could lose the file the undo removes.")
                if op["kind"] in ("replace", "remove") and not row["staged_good"]:
                    refusals.append(f"{target.name}: the staged restore copy is missing or changed.")
            elif undo:
                # Rolling an undo back puts the before state back
                # from the undo's own safety copy; a remove target
                # the undo restored is itself the source, and gets
                # its own safety copy at apply time.
                if op["kind"] in ("add", "replace") and not row["safety_good"]:
                    refusals.append(f"{target.name}: the undo's safety copy is missing or changed, so there is nothing proven to put back from.")
                if (op["kind"] in ("add", "replace")
                        and row["rollback_temp"].exists()
                        and _observe(row["rollback_temp"], before) != "good"):
                    refusals.append(f"{target.name}: a different rollback staged copy is already there.")
                if (op["kind"] == "remove"
                        and row["rollback_safety"].exists()
                        and _observe(row["rollback_safety"], after) != "good"):
                    refusals.append(f"{target.name}: a different rollback safety copy is already there.")
            elif action == "finish":
                if op["kind"] in ("add", "replace") and not row["staged_good"]:
                    refusals.append(f"{target.name}: the staged copy is missing or changed.")
                if op["kind"] in ("replace", "remove") and not row["backup_good"]:
                    refusals.append(f"{target.name}: the PC backup is missing or changed, so finishing could lose the old file.")
            else:
                if op["kind"] in ("replace", "remove") and not row["backup_good"]:
                    refusals.append(f"{target.name}: the PC backup is missing or changed.")
                if (op["kind"] == "add" and row["safety"].exists()
                        and _observe(row["safety"], after) != "good"):
                    refusals.append(f"{target.name}: a different rollback safety copy is already there.")
                if (op["kind"] in ("replace", "remove")
                        and row["rollback_temp"].exists()
                        and _observe(row["rollback_temp"], before) != "good"):
                    refusals.append(f"{target.name}: a different rollback staged copy is already there.")
    if undo and action == "finish" and not staged_event:
        # Finish is only ever from the staged copies, and an undo
        # whose journal has no staged_and_backed_up record has none
        # proven, even if every target already reads as the after
        # state: rollback, back to the state before the undo
        # started, is the only choice. (A pass-1 failure closes
        # aborted_clean instead, so this is a stop the journal
        # cannot explain further than its records.)
        refusals.append(
            "The undo stopped before its copies were staged and backed "
            "up, so there is nothing proven to finish it from. Putting "
            "it back how it was is the choice Studio can offer.")
    if not refusals:
        card_keys = {conflict_key(r["target"].name) for r in rows
                     if r["op"]["volume"] == "card"
                     and _in_tracks(layout, r["target"])}
        count = sum(1 for p in active_track_files(layout)
                    if conflict_key(p.name) not in card_keys and is_listable_adx(p))
        for r in rows:
            if (r["op"]["volume"] != "card"
                    or not _in_tracks(layout, r["target"])):
                continue
            if undo:
                # The resulting file, in the undo's own model: the
                # after side for a finish, the before side for a
                # rollback, sourced from the target, the staged
                # restore or the undo's safety copy as the state says.
                if action == "finish":
                    content = None if r["after"] is None else (
                        r["target"] if r["state"] == "after" else r["staged"])
                else:
                    content = None if r["before"] is None else (
                        r["target"] if r["state"] == "before" else r["safety"])
            elif action == "finish":
                content = None if r["op"]["kind"] == "remove" else (
                    r["target"] if r["state"] == "after" else r["staged"])
            else:
                content = None if r["op"]["kind"] == "add" else (
                    r["target"] if r["state"] == "before" else r["backup"])
            if content is not None and is_listable_adx(content, r["target"].name):
                count += 1
        current = sum(1 for p in active_track_files(layout)
                      if is_listable_adx(p))
        if count > MAX_ACTIVE_TRACKS and count > current:
            # Strict about creating or worsening an over-64 card, never
            # about leaving one: finishing a stopped disable on a card
            # that was already over must not be trapped by the cap.
            refusals.append(
                f"custom_tracks would hold {count} valid tracks, but Encore "
                f"lists at most {MAX_ACTIVE_TRACKS} in arbitrary FAT "
                "directory order. Recovery will not create that state.")
    return path, records, rows, refusals


def recovery_options(layout: Layout, txid: str) -> dict:
    """What the user may choose for one unfinished change, and the
    exact reason for anything refused. Writes nothing, chooses
    nothing: finish and rollback are only ever user-chosen."""
    out = {"id": txid, "automatic": False}
    for action in ("finish", "rollback"):
        _p, _r, _rows, refusals = _recovery_context(layout, txid, action)
        out[action] = {"available": not refusals, "refusals": tuple(refusals)}
    journal = _journal_dir(layout) / f"{txid}.jsonl"
    out["evidence_copy"] = {"available":
                            bool(txid) and "/" not in txid and chr(92) not in txid
                            and not journal.is_symlink() and journal.is_file()}
    # The set-aside is offered only for the two orphan shapes a
    # crash at journal creation can leave, and only when the change
    # provably never started (S3): it is the in-app remedy for a
    # record that would otherwise write-lock Studio until a person
    # hand-edited the journal index.
    problem = _set_aside_problem(layout, txid)
    out["set_aside"] = {"available": problem is None,
                        "refusals": () if problem is None else (problem,)}
    return out


def apply_recovery(layout: Layout, txid: str, action: str,
                   card_free_bytes: int | None = None,
                   library_free_bytes: int | None = None) -> TransactionResult:
    """Finish or roll back one unfinished change the user chose.

    Every check in recovery_options is repeated under the writer
    lock, with the card fingerprint, before any write. The recovery
    is recorded in the same journal (recovery_started, its own step
    records, a matching close), so a stop part way can be resumed in
    the same direction and never switched. Adds never clobber,
    replace and remove rehash just before the mutation, a rolled-back
    add keeps a PC safety copy first, and saves are never targets.
    A failure part way leaves the journal unclosed for assessment,
    not an error record that would bar resuming."""
    _p, _r, _rows, refusals = _recovery_context(layout, txid, action)
    if refusals:
        raise Refusal(" ".join(refusals) + " Nothing was written.",
                      code="recovery_refused")
    with _writer_lock(layout):
        path, records, rows, refusals = _recovery_context(layout, txid, action)
        if refusals:
            raise Refusal(" ".join(refusals) + " Nothing was written.",
                          code="recovery_refused")
        undo = records[0]["kind"] == "undo"
        if undo and action == "finish":
            # The staged restores are already beside their targets,
            # but a no-clobber commit can fall back to a copy where
            # links are refused, so the restore sizes count again.
            card_cost = sum(r["op"]["existing_size"] for r in rows
                            if r["state"] != "after" and r["op"]["volume"] == "card"
                            and r["op"]["kind"] in ("replace", "remove"))
            library_cost = JOURNAL_ALLOWANCE + sum(
                r["op"]["existing_size"] for r in rows
                if r["state"] != "after" and r["op"]["volume"] == "library"
                and r["op"]["kind"] in ("replace", "remove"))
        elif undo:
            # Rolling an undo back restores from its safety copies:
            # the restored file or a staged copy of it lands on the
            # target's volume, and a restored remove target keeps a
            # safety copy in the PC library before it is removed.
            card_cost = sum(r["op"]["source_size"] for r in rows
                            if r["state"] != "before" and r["op"]["volume"] == "card"
                            and r["op"]["kind"] in ("add", "replace"))
            library_cost = JOURNAL_ALLOWANCE + sum(
                (r["op"]["source_size"] if r["op"]["kind"] in ("add", "replace")
                 else r["op"]["existing_size"]) for r in rows
                if r["state"] != "before"
                and (r["op"]["volume"] == "library"
                     or r["op"]["kind"] == "remove"))
        elif action == "rollback":
            card_cost = sum(r["op"]["existing_size"] for r in rows
                            if r["state"] != "before" and r["op"]["volume"] == "card"
                            and r["op"]["kind"] in ("replace", "remove"))
            library_cost = JOURNAL_ALLOWANCE + sum(
                (r["op"]["source_size"] if r["op"]["kind"] == "add"
                 else r["op"]["existing_size"] if r["op"]["volume"] == "library"
                 else 0) for r in rows if r["state"] != "before")
        else:
            # Staged copies are already beside their targets, but a
            # no-clobber commit can fall back to a copy where links are
            # refused, so the staged sizes are counted again.
            card_cost = sum(r["op"]["source_size"] for r in rows
                            if r["state"] != "after" and r["op"]["volume"] == "card"
                            and r["op"]["kind"] in ("add", "replace"))
            library_cost = JOURNAL_ALLOWANCE + sum(
                r["op"]["source_size"] for r in rows
                if r["state"] != "after" and r["op"]["volume"] == "library"
                and r["op"]["kind"] in ("add", "replace"))
        if any(r["op"]["volume"] == "card" for r in rows):
            # The save copy a recovery writes first counts too
            # (row 578).
            library_cost += _save_copy_bytes(layout)
        space = _space_refusals(
            card_cost, library_cost,
            _free(layout.switch_dir) if card_free_bytes is None else card_free_bytes,
            _free(layout.library_dir) if library_free_bytes is None else library_free_bytes,
            _same_volume(layout.switch_dir, layout.library_dir), layout.kind)
        if space:
            raise Refusal(" ".join(space), code="no_space")
        if any(r["op"]["volume"] == "card" for r in rows):
            _copy_saves_first(layout, f"Before recovery ({action}): {txid}")
        if not any(r["event"] == "recovery_started" for r in records):
            _append_journal(path, {"event": "recovery_started", "id": txid,
                                   "action": action})
        done = {r["index"] for r in records
                if r["event"] == "recovery_step_done"}
        if undo:
            # An undo runs its operations in reverse; finishing one
            # continues in that order, rolling one back unwinds it.
            ordered = list(reversed(rows)) if action == "finish" else rows
        else:
            ordered = rows if action == "finish" else list(reversed(rows))
        for row in ordered:
            op, target, state = row["op"], row["target"], row["state"]
            final = "after" if action == "finish" else "before"
            if state != final:
                target.parent.mkdir(parents=True, exist_ok=True)
                if undo and action == "finish":
                    if op["kind"] == "add":
                        _just_before_mutation(layout, target, op["source_sha256"])
                        target.unlink()
                    elif op["kind"] == "replace":
                        _just_before_mutation(layout, target, op["source_sha256"])
                        os.replace(row["staged"], target)
                    else:  # remove: the staged restore goes back, no clobber
                        _commit_add(layout, row["staged"], target)
                elif undo:
                    if op["kind"] == "remove":
                        # The file the undo restored gets a safety
                        # copy in this undo's backups, then goes.
                        if not row["rollback_safety"].exists():
                            _copy_verified(target, row["rollback_safety"],
                                           op["existing_sha256"],
                                           f"The safety copy of {target.name}")
                        _just_before_mutation(layout, target, op["existing_sha256"])
                        target.unlink()
                    else:
                        if not row["rollback_temp"].exists():
                            _verify_containment_now(layout, target)
                            _copy_verified(row["safety"], row["rollback_temp"],
                                           row["before"],
                                           f"The restored copy of {target.name}")
                        if state == "absent_replace" or op["kind"] == "add":
                            _commit_add(layout, row["rollback_temp"], target)
                        else:
                            _just_before_mutation(layout, target, op["existing_sha256"])
                            os.replace(row["rollback_temp"], target)
                elif action == "finish":
                    if op["kind"] == "add" or state == "absent_replace":
                        _commit_add(layout, row["staged"], target)
                    elif op["kind"] == "replace":
                        _just_before_mutation(layout, target, op["existing_sha256"])
                        os.replace(row["staged"], target)
                    else:
                        _just_before_mutation(layout, target, op["existing_sha256"])
                        target.unlink()
                elif op["kind"] == "add":
                    if not row["safety"].exists():
                        _copy_verified(target, row["safety"], op["source_sha256"],
                                       f"The safety copy of {target.name}")
                    _just_before_mutation(layout, target, op["source_sha256"])
                    target.unlink()
                else:
                    if not row["rollback_temp"].exists():
                        _verify_containment_now(layout, target)
                        _copy_verified(row["backup"], row["rollback_temp"],
                                       op["existing_sha256"],
                                       f"The restored copy of {target.name}")
                    if state == "absent_replace" or op["kind"] == "remove":
                        _commit_add(layout, row["rollback_temp"], target)
                    else:
                        _just_before_mutation(layout, target, op["source_sha256"])
                        os.replace(row["rollback_temp"], target)
                want = row["after"] if action == "finish" else row["before"]
                if want is None:
                    if _folded_siblings(target):
                        raise Refusal(f"{target.name} is still there after recovery.")
                elif not target.is_file() or sha256_file(target) != want:
                    raise Refusal(f"{target.name} did not read back with the "
                                  "expected hash after recovery.")
            if op["index"] not in done:
                _append_journal(path, {"event": "recovery_step_done",
                                       "id": txid, "index": op["index"]})
        _append_journal(path, {"event": "closed", "id": txid,
                               "outcome": ("committed" if action == "finish"
                                           else "rolled_back")})
        begin = records[0]
        return TransactionResult(
            txid, f"{'Finished' if action == 'finish' else 'Rolled back'}: "
            + begin["description"], path,
            tuple(_display(layout, r["target"]) for r in rows))


def copy_recovery_evidence(layout: Layout, txid: str) -> Path:
    """Set aside a copy of one journal and its assessment, changing
    nothing else. Works for damaged and undo journals too: the journal
    bytes are copied hash-verified into a new folder that cannot
    clobber an earlier copy, the original stays exactly where it was,
    and no card file is copied or touched."""
    if (not txid or "/" in txid or chr(92) in txid or txid in (".", "..")
            or any(ord(c) < 32 for c in txid)):
        raise Refusal("That is not a journal id. Nothing was copied.")
    journal = _journal_dir(layout) / f"{txid}.jsonl"
    if journal.is_symlink() or not journal.is_file():
        raise Refusal(f"There is no journal {txid} to copy. Nothing was copied.")
    with _writer_lock(layout):
        stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
        dest = (layout.library_dir / "recovery-evidence" /
                f"{txid}-{stamp}-{uuid.uuid4().hex[:8]}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.mkdir()  # exclusive: a race refuses, never clobbers
        _copy_verified(journal, dest / journal.name, sha256_file(journal),
                       "The evidence copy of the journal")
        note = {"id": txid, "copied_utc": stamp,
                "assessment": assess_recovery(layout),
                "note": ("Evidence only. The original journal, "
                         + target_words(layout.kind).the
                         + " and the library were not changed by this copy.")}
        with open(dest / "assessment.json", "x", encoding="utf-8") as fh:
            fh.write(json.dumps(note, indent=2, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return dest


# ------------------------------------------------------------ zip import

@dataclass
class ZipTrackImport:
    """A checked zip, its scratch extraction and the install Review.
    Keep this object until the plan is applied or abandoned, then
    close() it: the extraction is temporary scratch on this PC, never
    the library and never the card."""
    report: ArchiveReport
    plan: Plan
    staging_dir: Path | None = None
    extracted: tuple[Path, ...] = ()
    _temp: object = field(default=None, repr=False)

    @property
    def ok(self) -> bool:
        return self.report.ok and self.plan.ok and bool(self.plan.operations)

    def close(self) -> None:
        temp, self._temp = self._temp, None
        if temp is not None:
            try:
                temp.cleanup()
            except OSError:
                pass  # scratch the OS would not release; never mask the apply

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def prepare_zip_track_import(layout: Layout, zip_path: str | Path,
                             destination: str = "active",
                             on_conflict: str = "refuse",
                             card_free_bytes: int | None = None,
                             library_free_bytes: int | None = None) -> ZipTrackImport:
    """Inspect a zip of individual ADX tracks and build its Review.

    All or nothing at every stage, nothing silent: any archive refusal
    (code, nested archives, PNG packs, joined recipes, traversal,
    links, bombs, folded duplicates) means no extraction at all and
    every refusal named in the plan; a clean zip is extracted to
    temporary PC scratch only, then the ordinary install planner
    checks every ADX, name, conflict, cap and space, so one bad track
    refuses the whole change rather than importing the rest quietly.
    There is no partial import. Applying the plan is the journalled
    apply_plan; the zip itself is never copied to the card.
    """
    if destination not in ("active", "library"):
        raise Refusal(f"Unknown destination: {destination}")
    if on_conflict not in ("refuse", "replace"):
        raise Refusal(f"Unknown conflict choice: {on_conflict}")
    p = Path(zip_path)
    problem = _source_problem(layout, p)
    if problem:
        report = ArchiveReport(p, (), 0, (ArchiveRefusal(p.name, problem),))
    else:
        report = inspect_zip(p)
    if not report.ok:
        plan = Plan(f"Import tracks from {p.name}",
                    touches_card=destination == "active")
        plan.refusals.extend(str(r) + "." for r in report.refusals)
        plan.refusals.append("Nothing was extracted and no track was "
                             "imported: a zip is imported whole or not at all.")
        return ZipTrackImport(report, _finish_plan(
            layout, plan, card_free_bytes, library_free_bytes))
    if not report.entries or report.total_bytes == 0:
        plan = Plan(f"Import tracks from {p.name}",
                    touches_card=destination == "active")
        plan.refusals.append(f"{p.name} holds no ADX tracks. Nothing was extracted.")
        return ZipTrackImport(report, _finish_plan(
            layout, plan, card_free_bytes, library_free_bytes))
    if report.total_bytes > shutil.disk_usage(tempfile.gettempdir()).free:
        plan = Plan(f"Import tracks from {p.name}",
                    touches_card=destination == "active")
        plan.refusals.append("There is not enough temporary space on this "
                             "PC to check that zip. Nothing was extracted.")
        return ZipTrackImport(report, _finish_plan(
            layout, plan, card_free_bytes, library_free_bytes))
    temp = tempfile.TemporaryDirectory(prefix="encore-studio-zip-")
    try:
        extracted = tuple(sorted(extract_zip_safely(p, temp.name),
                                 key=lambda q: conflict_key(q.name)))
        plan = plan_install_tracks(layout, list(extracted), destination,
                                   on_conflict,
                                   card_free_bytes=card_free_bytes,
                                   library_free_bytes=library_free_bytes)
    except BaseException:
        temp.cleanup()
        raise
    plan.description = f"Import {len(extracted)} track" + (
        "s" if len(extracted) != 1 else "") + f" from {p.name}" + (
        (" onto the card, with the master kept in the PC library"
         if layout.kind == "card" else
         " into the install folder, with the master kept in the PC library")
        if destination == "active" else " into the PC library")
    plan.warnings.append("The zip is transport only and is never copied "
                         f"{target_words(layout.kind).to}. One refused "
                         "track refuses the whole zip; there is no "
                         "partial import.")
    # The description above is the planner's own wording, set after
    # the inner planner finished; seal the plan as it now stands.
    return ZipTrackImport(report, _seal_plan(plan), Path(temp.name),
                          extracted, temp)


def plan_track_changes(layout: Layout, enable: list[str] | None = None,
                       disable: list[str] | None = None,
                       card_free_bytes: int | None = None,
                       library_free_bytes: int | None = None) -> Plan:
    """One Review for a mixed on-and-off queue.

    The enable and disable planners still decide every file, drift
    and backup; this only joins their operations into one journalled
    change, disables first, and checks the 64 cap on the resulting
    set, so turning one track off can make room for another in the
    same change. A track queued both ways is a conflict, and any
    refusal from either side refuses the whole queue.
    """
    enable, disable = list(enable or []), list(disable or [])
    plan = Plan("Turn tracks on and off")
    both = {conflict_key(n) for n in enable} & {conflict_key(n) for n in disable}
    for name in enable:
        if conflict_key(name) in both:
            plan.conflicts.append(f"{name} is queued both on and off.")
    if both or not (enable or disable):
        if not (enable or disable):
            plan.refusals.append("Nothing is queued.")
        return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)
    parts = []
    if disable:
        parts.append(plan_disable_tracks(layout, disable, _sync=False))
    if enable:
        parts.append(plan_enable_tracks(layout, enable, _check_cap=False,
                                        _sync=False))
    for part in parts:
        plan.operations.extend(part.operations)
        plan.conflicts.extend(part.conflicts)
        # Space and the old folder are rechecked once, below, on the
        # joined costs; carrying a part's copy would double-count.
        plan.refusals.extend(r for r in part.refusals
                             if "free space" not in r
                             and r != layout.staging_refusal)
        plan.warnings.extend(part.warnings)
    if enable:
        # A disable-only queue is how an over-64 card is fixed, one track
        # at a time if that is what the user queued; the cap gates only
        # a queue that turns something on.
        _cap_check(layout, plan)
    _titles_sync(layout, plan)
    return _finish_plan(layout, plan, card_free_bytes, library_free_bytes)
