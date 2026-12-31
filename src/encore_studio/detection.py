"""Folder detection and the setup checklist.

The Studio library is on the PC, under Documents by default (see
library.py), never on the card. A layout carries the card folders and the
PC library root together, and refuses a library root that overlaps the
card, so a change can never mistake one volume for the other. This module
never creates folders and never writes.

Own-game check: presence, names, counts and sizes only. The game is
never read, hashed, supplied, downloaded or deleted, and no supported
version or region is ever claimed. The records establish .iso as the
disc image extension; no other extension is invented here, and final
tree confirmation of that constant is still owed.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .adx import MAX_ACTIVE_TRACKS, is_adx_leaf, is_listable_adx, verify_adx
from .common import (Refusal, ascii_fold, find_child, human_bytes, is_within,
                     sha256_file)
from .library import default_library_dir

GAME_FOLDER = "jsrf-encore"
OLD_FOLDER = "jsrf-unleashed"
NRO_NAME = "jsrf-encore.nro"

OLD_FOLDER_MESSAGE = (
    "The old jsrf-unleashed folder is still here. Studio will not rename, "
    "merge or fix it. Put the card back in your Switch and start JSRF "
    "Encore once. It will bring your game, saves and settings over by "
    "itself. Then come back here. Nothing will be staged before that "
    "first launch."
)


LOOSE_ENCORE_MESSAGE = (
    "This jsrf-encore folder is not inside a switch folder, so Encore on "
    "the Switch does not read it, and it is not an Encore install folder "
    "either (game, save and settings in one folder). Studio will not "
    "change it. Choose the SD card, its switch folder, switch/jsrf-encore, "
    "or the install folder itself.")


@dataclass(frozen=True)
class TargetWords:
    """How the UI names the chosen target, per kind. Every
    target-dependent string in the app is built from these, so a
    card reads exactly as it always has and an install folder is
    never called a card. ``short`` is the one-word form used in
    headings ("Card checklist", "Install checklist")."""
    noun: str        # "SD card" / "install folder"
    the: str         # "the card" / "the install folder"
    the_cap: str     # "The card" / "The install folder"
    this: str        # "this card" / "this install folder"
    this_cap: str    # "This card" / "This install folder"
    on_cap: str      # "On the card" / "In the install folder"
    on_low: str      # "on the card" / "in the install folder"
    to: str          # "to the card" / "into the install folder"
    from_: str       # "from the card" / "from the install folder"
    off: str         # "off the card" / "out of the install folder"
    changed_cap: str  # "Changed on card" / "Changed in install"
    copy_noun: str   # "card copy" / "install copy"
    only_adj: str    # "card-only" / "install-only"
    space_name: str  # "Card" / "Install folder"
    short: str       # "Card" / "Install"
    leave_title: str  # warn title while a write runs
    not_touched_title: str  # warn title for PC-only work
    checking: str    # "Studio is checking this card" / "... install folder"
    records: str     # "this card's change records" / "this install's ..."


_CARD_WORDS = TargetWords(
    noun="SD card", the="the card", the_cap="The card",
    this="this card", this_cap="This card",
    on_cap="On the card", on_low="on the card",
    to="to the card", from_="from the card", off="off the card",
    changed_cap="Changed on card", copy_noun="card copy",
    only_adj="card-only", space_name="Card", short="Card",
    leave_title="Leave the card in",
    not_touched_title="The card is not being touched",
    checking="Studio is checking this card",
    records="this card's change records")

_INSTALL_WORDS = TargetWords(
    noun="install folder", the="the install folder",
    the_cap="The install folder",
    this="this install folder", this_cap="This install folder",
    on_cap="In the install folder", on_low="in the install folder",
    to="into the install folder", from_="from the install folder",
    off="out of the install folder",
    changed_cap="Changed in install", copy_noun="install copy",
    only_adj="install-only", space_name="Install folder",
    short="Install",
    leave_title="Leave the install folder as it is",
    not_touched_title="The install folder is not being touched",
    checking="Studio is checking this install folder",
    records="this install's change records")


def target_words(kind: str | None) -> TargetWords:
    """The words for a layout kind; anything unknown reads as a card,
    which is the layout every pre-install build ever produced."""
    return _INSTALL_WORDS if kind == "install" else _CARD_WORDS


@dataclass(frozen=True)
class Layout:
    understood: str  # "sd_root", "switch", "game" or "install"
    understood_text: str
    switch_dir: Path
    game_dir: Path
    old_folder: Path | None = None
    # The PC library root. Injectable for tests and a user-chosen
    # location; the default is Documents/Encore Studio. It is a path
    # only here: detection never creates it.
    library_dir: Path = field(default_factory=default_library_dir)
    # "card": the Switch SD layout (switch_dir is the card's switch
    # folder). "install": an Encore install folder off the Switch,
    # where switch_dir is the folder holding the install and game_dir
    # is the install itself. The inner layout under game_dir is the
    # same either way; kind only changes which program file the
    # checklist looks for and how the target is described.
    kind: str = "card"

    @property
    def sd_root(self) -> Path:
        return self.switch_dir.parent

    @property
    def custom_tracks(self) -> Path:
        return self.game_dir / "custom_tracks"

    @property
    def mods_dir(self) -> Path:
        """Encore's read-only mods folder: one folder per pack, each laid
        out like the game folder. Made by Encore builds with mod support."""
        return self.game_dir / "mods"

    @property
    def game_data_dir(self) -> Path:
        return self.game_dir / "game"

    @property
    def staging_refusal(self) -> str | None:
        if self.old_folder is not None:
            return OLD_FOLDER_MESSAGE
        return None


def _layout(understood: str, text: str, switch_dir: Path, game_dir: Path,
            library_base: str | Path | None = None,
            kind: str = "card") -> Layout:
    library = default_library_dir(library_base)
    # The volume root the library must stay clear of: the card root
    # for a card layout, the install folder itself for an install
    # (whose parent is just whatever folder holds it, often a drive
    # root the library legitimately lives under).
    root = switch_dir.parent if kind == "card" else game_dir
    if is_within(library, root) or is_within(root, library):
        if kind == "install":
            raise Refusal(
                "The Studio library belongs on this PC, under Documents "
                "by default, and that library folder overlaps the "
                "install folder. Choose a library folder on the PC, "
                "away from the install folder. Nothing has been "
                "written.", code="library_on_card")
        raise Refusal(
            "The Studio library belongs on this PC, under Documents by "
            "default, and that library folder overlaps the SD card folder. "
            "Choose a library folder on the PC, away from the card. "
            "Nothing has been written.", code="library_on_card")
    # The old-folder migration guard is a Switch story; an install
    # folder is never blocked by a jsrf-unleashed sibling.
    old = find_child(switch_dir, OLD_FOLDER) if kind == "card" else None
    return Layout(understood, text, switch_dir, game_dir,
                  old if old is not None and old.is_dir() else None,
                  library, kind)


def _looks_like_install(folder: Path) -> bool:
    """An Encore install folder off the Switch: game/, save/ and
    options.txt or settings together, with no card around them.

    The engine keeps this same inner layout on every platform (off
    the Switch its folders hang off the settings file's folder), so a
    Windows install folder carries it, and so does a phone or Mac
    install folder a player can reach as files. The program file is
    deliberately not part of the signature: the Windows engine exe
    proves it when present, and a phone or Mac copy has neither exe
    nor NRO to show."""
    if not folder.is_dir():
        return False
    game = find_child(folder, "game")
    if game is None or not game.is_dir():
        return False
    save = find_child(folder, "save")
    if save is None or not save.is_dir():
        return False
    if find_child(folder, "options.txt") is None and \
            find_child(folder, "settings") is None:
        return False
    # game/, save/ and a settings file are common names, so on their
    # own they would admit plenty of folders that are not Encore. One
    # sign of Encore itself is needed as well: the Windows engine, the
    # custom_tracks folder Encore reads, or the player's own JSRF in
    # game/ (default.xbe or a disc image), which is what Encore runs.
    engine = find_child(folder, "engine")
    if engine is not None and engine.is_dir():
        exe = find_child(engine, "jsrf_recomp.exe")
        if exe is not None and exe.is_file():
            return True
    tracks = find_child(folder, "custom_tracks")
    if tracks is not None and tracks.is_dir():
        return True
    return classify_own_game(game).state != "missing"


def detect_layout(path: str | Path,
                  library_base: str | Path | None = None) -> Layout:
    """Accept an SD root, a switch folder, or switch/jsrf-encore itself.

    Also accepts an Encore install folder off the Switch (see
    _looks_like_install), or a folder holding exactly one.

    library_base is the exact PC library root when given. Without it the
    root is Documents/Encore Studio. Detection writes nothing either way.
    """
    p = Path(path)
    if not p.exists():
        raise Refusal(f"That folder does not exist: {p}", code="missing")
    if not p.is_dir():
        raise Refusal("That is a file, not a folder. Choose the SD card, "
                      "its switch folder, switch/jsrf-encore, or an Encore "
                      "install folder.", code="not_a_folder")
    name = ascii_fold(p.name)

    if name == OLD_FOLDER:
        raise Refusal(OLD_FOLDER_MESSAGE, code="old_folder")
    if name == "custom_tracks":
        raise Refusal("That is the tracks folder inside Encore. Choose the "
                      "SD card, its switch folder, switch/jsrf-encore, or an "
                      "Encore install folder instead.",
                      code="too_deep")
    if name == GAME_FOLDER:
        # The name alone is not enough: Encore on the Switch reads
        # switch/jsrf-encore and no other, so a jsrf-encore folder
        # anywhere else (a download, a backup copy, a source tree) is
        # only Encore if it is an install folder in its own right.
        if ascii_fold(p.parent.name) == "switch":
            return _layout("game", "This is the JSRF Encore folder itself.",
                           p.parent, p, library_base)
        if _looks_like_install(p):
            return _layout("install",
                           "This is a JSRF Encore install folder (game, "
                           "saves and settings in one folder).",
                           p.parent, p, library_base, kind="install")
        raise Refusal(LOOSE_ENCORE_MESSAGE, code="loose_encore_folder")

    # A switch folder has jsrf-encore directly inside it; an SD root
    # has switch/jsrf-encore. A folder holding both (the inner folder
    # copied to the card's root by mistake) is not guessed at: picking
    # the stray copy would send every change to a folder Encore never
    # reads.
    game = find_child(p, GAME_FOLDER)
    direct = game if game is not None and game.is_dir() else None
    switch = find_child(p, "switch")
    nested = None
    if switch is not None and switch.is_dir():
        inner = find_child(switch, GAME_FOLDER)
        if inner is not None and inner.is_dir():
            nested = inner
    if direct is not None and nested is not None:
        raise Refusal(f"This folder holds two JSRF Encore folders: {direct.name} "
                      f"and {switch.name}/{nested.name}. Encore runs from "
                      f"{switch.name}/{nested.name}. Move or remove the other "
                      "one, or choose the switch folder itself, so Studio "
                      "changes the right one.", code="two_encore_folders")
    if direct is not None and nested is None and \
            ascii_fold(p.name) != "switch":
        # A jsrf-encore folder inside something that is not a switch
        # folder is not where Encore on the Switch looks. Only an
        # install folder of that name (checked below with the other
        # install shapes) is Encore here.
        if not _looks_like_install(direct):
            raise Refusal(LOOSE_ENCORE_MESSAGE, code="loose_encore_folder")
        direct = None
    if direct is not None:
        return _layout("switch", "This looks like the switch folder on your SD card.", p, direct,
                       library_base)
    # An SD root: switch/jsrf-encore inside it.
    if switch is not None and switch.is_dir():
        game = nested
        if game is not None:
            return _layout("sd_root", "This looks like the root of your SD card.", switch, game,
                           library_base)
        old = find_child(switch, OLD_FOLDER)
        if old is not None and old.is_dir():
            raise Refusal(OLD_FOLDER_MESSAGE, code="old_folder")
        raise Refusal("This card has a switch folder, but no jsrf-encore folder "
                      "in it. Install JSRF Encore first, then come back. Studio "
                      "will not invent an install here.", code="no_encore")
    old = find_child(p, OLD_FOLDER)
    if old is not None and old.is_dir():
        raise Refusal(OLD_FOLDER_MESSAGE, code="old_folder")
    if name == "switch":
        raise Refusal("This switch folder has no jsrf-encore folder in it. "
                      "Install JSRF Encore first, then come back.", code="no_encore")
    # An Encore install folder off the Switch (a Windows install, or
    # a phone or Mac install folder reached as files): the same inner
    # layout, without the card around it. The folder itself first,
    # then a single install folder inside the chosen one, mirroring
    # how an SD root is understood through its switch folder.
    if _looks_like_install(p):
        return _layout("install",
                       "This is a JSRF Encore install folder (game, "
                       "saves and settings in one folder).",
                       p.parent, p, library_base, kind="install")
    try:
        children = [e for e in p.iterdir() if e.is_dir()]
    except OSError:
        children = []
    installs = [e for e in children if _looks_like_install(e)]
    if len(installs) > 1:
        raise Refusal(
            "This folder holds more than one JSRF Encore install "
            "folder (" + ", ".join(e.name for e in installs) + "). "
            "Choose the install folder itself, so Studio changes the "
            "right one.", code="two_install_folders")
    if installs:
        child = installs[0]
        return _layout("install",
                       "This is a JSRF Encore install folder (game, "
                       "saves and settings in one folder).",
                       p, child, library_base, kind="install")
    raise Refusal("This does not look like an SD card, a switch folder, the "
                  "JSRF Encore folder, or an Encore install folder, so Studio "
                  "will not create anything in it. Choose the card itself, its "
                  "switch folder, switch/jsrf-encore, or the install folder "
                  "itself (game, save and settings in one folder).",
                  code="misclick")


@dataclass(frozen=True)
class GameClassification:
    state: str  # "extracted", "one_image", "missing", "multiple_images"
    detail: str
    image_names: tuple[str, ...] = ()
    image_sizes: tuple[int, ...] = ()
    media_present: bool = False
    media_empty: bool = False


def classify_own_game(game_data_dir: str | Path) -> GameClassification:
    """Mirror the port classify step as recorded. Names and sizes only."""
    d = Path(game_data_dir)
    note = (" Studio cannot tell whether it is the supported version or "
            "region; if the game does not start, that is the first thing to check.")
    if not d.is_dir():
        return GameClassification(
            "missing",
            f"There is no game folder at {d} yet. The game does not come with "
            "the port or with Studio. Copy your own copy there: default.xbe "
            "plus the Media folder, or a single .iso.")
    entries = list(d.iterdir())
    media = find_child(d, "Media")
    media_present = media is not None and media.is_dir()
    media_empty = bool(media_present and not any(media.iterdir()))
    xbe = find_child(d, "default.xbe")
    images = sorted(
        (e for e in entries if e.is_file() and len(e.name) > 4
         and not e.name.startswith("._")  # macOS AppleDouble, not a disc
         and e.name.lower().endswith(".iso")),
        key=lambda e: ascii_fold(e.name))
    names = tuple(e.name for e in images)
    sizes = tuple(e.stat().st_size for e in images)
    if xbe is not None and xbe.is_file():
        return GameClassification(
            "extracted",
            "default.xbe found. Your game is in the right place." + note,
            names, sizes, media_present, media_empty)
    if len(images) == 1:
        return GameClassification(
            "one_image",
            f"One disc image found ({names[0]}, {human_bytes(sizes[0])}). "
            "Warning, estimate only (a heuristic, not a requirement): the "
            "first launch may unpack it, which takes a while and may need "
            "roughly the size of the image again in free space. Studio "
            "does not unpack your game." + note,
            names, sizes, media_present, media_empty)
    if len(images) > 1:
        return GameClassification(
            "multiple_images",
            f"{len(images)} disc images found ({', '.join(names)}). Leave a "
            "single one in the game folder. Studio will not delete a disc image.",
            names, sizes, media_present, media_empty)
    return GameClassification(
        "missing",
        f"No game found in {d}. The game does not come with the port or with "
        "Studio. Copy your own copy there: default.xbe plus the Media "
        "folder, or a single .iso. A Media folder on its own is not enough.",
        names, sizes, media_present, media_empty)


@dataclass
class CheckLine:
    id: str
    status: str  # "pass", "warning" or "fail"
    title: str
    detail: str
    data: dict = field(default_factory=dict)


def active_track_files(layout: Layout) -> list[Path]:
    d = layout.custom_tracks
    if not d.is_dir():
        return []
    return sorted((e for e in d.iterdir() if e.is_file() and is_adx_leaf(e.name)),
                  key=lambda e: ascii_fold(e.name))


def checklist(layout: Layout, free_bytes: int | None = None) -> list[CheckLine]:
    lines: list[CheckLine] = []
    lines.append(CheckLine("folder", "pass", "Folder", layout.understood_text,
                           {"understood": layout.understood}))
    if layout.old_folder is not None:
        lines.append(CheckLine("old_folder", "fail", "Old folder", OLD_FOLDER_MESSAGE))

    nros = sorted((e for e in layout.game_dir.iterdir()
                   if e.is_file() and e.name.lower().endswith(".nro")),
                  key=lambda e: ascii_fold(e.name)) if layout.game_dir.is_dir() else []
    nro = find_child(layout.game_dir, NRO_NAME)
    if layout.kind == "install" and (nro is None or not nro.is_file()):
        # An install folder shows its program differently: the
        # Windows engine exe under engine/, or nothing Studio can
        # see (a phone or Mac copy has neither exe nor NRO). Absence
        # is a warning, not a failure: the game, save and settings
        # files are what marked this as an install.
        engine = find_child(layout.game_dir, "engine")
        exe = find_child(engine, "jsrf_recomp.exe") \
            if engine is not None else None
        if exe is not None and exe.is_file():
            size = exe.stat().st_size
            digest = sha256_file(exe)
            lines.append(CheckLine(
                "program", "pass", "JSRF Encore",
                f"{exe.name}, {human_bytes(size)} ({size} bytes), SHA-256 {digest}. "
                "Studio shows the size and hash for support. It does not claim a "
                "version, and a hash alone does not prove where a file came from.",
                {"name": exe.name, "size": size, "sha256": digest}))
        else:
            lines.append(CheckLine(
                "program", "warning", "JSRF Encore",
                "Studio cannot see Encore's program files in this folder "
                "(no jsrf-encore.nro, and no engine/jsrf_recomp.exe). A "
                "copy of a phone or Mac install would not have either "
                "one. The game, save and settings files here are what "
                "mark this folder as an Encore install."))
    elif nro is None or not nro.is_file():
        found = ", ".join(e.name for e in nros) or "none"
        lines.append(CheckLine(
            "nro", "fail", "JSRF Encore",
            f"{NRO_NAME} was not found in the Encore folder (NRO files here: {found})."))
    else:
        size = nro.stat().st_size
        digest = sha256_file(nro)
        lines.append(CheckLine(
            "nro", "pass", "JSRF Encore",
            f"{nro.name}, {human_bytes(size)} ({size} bytes), SHA-256 {digest}. "
            "Studio shows the size and hash for support. It does not claim a "
            "version, and a hash alone does not prove where a file came from.",
            {"name": nro.name, "size": size, "sha256": digest}))
        others = [e.name for e in nros if ascii_fold(e.name) != ascii_fold(NRO_NAME)]
        if others:
            lines.append(CheckLine(
                "second_nro", "warning", "Extra NRO",
                "There is another NRO beside Encore (" + ", ".join(others) +
                "). That is an easy way to launch the wrong thing by mistake.",
                {"others": others}))

    game = classify_own_game(layout.game_data_dir)
    status = "pass" if game.state in ("extracted", "one_image") else "fail"
    lines.append(CheckLine("own_game", status, "Your game", game.detail,
                           {"state": game.state, "images": list(game.image_names)}))
    if game.state == "extracted" and (not game.media_present or game.media_empty):
        lines.append(CheckLine(
            "media", "warning", "Media folder",
            "The game normally has a Media folder beside default.xbe, and "
            "Studio cannot see one with anything in it. This is Studio's own "
            "observation, not a rule the port checks."))

    free = shutil.disk_usage(layout.switch_dir).free if free_bytes is None else free_bytes
    lines.append(CheckLine("free_space", "pass" if free > 0 else "fail", "Free space",
                           f"{human_bytes(free)} free on this card."
                           if layout.kind == "card" else
                           f"{human_bytes(free)} free on this drive.",
                           {"free_bytes": free}))

    tracks = active_track_files(layout)
    # Only valid listable ADX consume a slot. Invalid .adx and non-.adx
    # sidecars do not, however many of them sit in the folder.
    count = sum(1 for t in tracks if is_listable_adx(t))
    invalid = len(tracks) - count
    if count > MAX_ACTIVE_TRACKS:
        lines.append(CheckLine(
            "tracks", "fail", "Custom tracks",
            f"{count} valid tracks are "
            + ("on the card" if layout.kind == "card"
               else "in this install")
            + f", but Encore lists at most "
            f"{MAX_ACTIVE_TRACKS}, and which ones it lists past that is not "
            "alphabetical or predictable; the cap follows "
            + ("arbitrary FAT " if layout.kind == "card" else "")
            + "directory order before sorting. Disable some tracks so 64 "
            "or fewer valid tracks remain.",
            {"count": count, "invalid": invalid, "cap": MAX_ACTIVE_TRACKS}))
    elif count == MAX_ACTIVE_TRACKS:
        lines.append(CheckLine(
            "tracks", "warning", "Custom tracks",
            f"{count} of {MAX_ACTIVE_TRACKS} valid tracks. The folder is full; "
            "one more track would push something out of the list unpredictably.",
            {"count": count, "invalid": invalid, "cap": MAX_ACTIVE_TRACKS}))
    else:
        lines.append(CheckLine(
            "tracks", "pass", "Custom tracks",
            f"{count} of {MAX_ACTIVE_TRACKS} valid tracks in custom_tracks"
            + (f", plus {invalid} invalid .adx file(s) Encore skips and "
               "which take no slot" if invalid else "") + ".",
            {"count": count, "invalid": invalid, "cap": MAX_ACTIVE_TRACKS}))
    checked = [(t, verify_adx(t)) for t in tracks]
    bad = [(t.name, r.reason) for t, r in checked if not r.ok]
    if bad:
        lines.append(CheckLine(
            "track_health", "warning", "Track health",
            "Studio-strict health, separate from the 64 count (a track can "
            "be listable by Encore and still fail this): " +
            "; ".join(f"{n} ({r})" for n, r in bad),
            {"bad": [n for n, _ in bad]}))
    return lines


@dataclass(frozen=True)
class UnpackNote:
    """The labelled unpack heuristic with the space beside it.

    heuristic is always True and may_not_fit is an estimate against
    roughly the image size again, never a requirement, a refusal or
    a promise. Names and sizes only; the game is never read.
    """
    state: str
    detail: str
    image_name: str | None
    image_bytes: int | None
    free_bytes: int | None
    may_not_fit: bool | None
    heuristic: bool = True


def unpack_note(layout: Layout, free_bytes: int | None = None) -> UnpackNote:
    game = classify_own_game(layout.game_data_dir)
    if game.state != "one_image":
        return UnpackNote(game.state, game.detail, None, None, free_bytes, None)
    free = (shutil.disk_usage(layout.switch_dir).free
            if free_bytes is None else free_bytes)
    size = game.image_sizes[0]
    detail = game.detail + (f" {human_bytes(free)} is free on this card."
                            if layout.kind == "card" else
                            f" {human_bytes(free)} is free on this drive.")
    if free < size:
        detail += (" By that estimate only, the first launch may not "
                   "have room to unpack; Studio does not know the real "
                   "figure and will not invent one.")
    return UnpackNote(game.state, detail, game.image_names[0], size, free,
                      free < size)
