"""Editing the player's own game files into mod packs.

Studio's editing tools start from a file in the player's game folder,
change a copy of it, and keep the copy in a mod pack in the PC library.
Encore reads the pack's copy in place of the game's. This module is the
one way those tools reach either side, so the rules hold for all of them:

- the game folder is only ever read, one named file at a time, when the
  player opens the tool that needs it;
- links are not followed, in the game folder or in a pack;
- a changed file goes only under the library's mods folder, written to a
  scratch and read back before it takes its place.
"""
from __future__ import annotations

from pathlib import Path

from .common import Refusal, conflict_key, find_child, human_bytes, is_within
from .detection import Layout
from .mods import (_case_twin, _game_subdir, _pack_path, _packs_in,
                   _write_new, library_mods)

# The game's largest single file is well under this. A guard against
# reading something that is not a game file whole into memory.
MAX_GAME_FILE = 64 * 1024 * 1024


def game_files(layout: Layout, folder: tuple[str, ...], suffix: str) -> tuple[Path, ...]:
    """The files of one game folder with an ending, by name only."""
    here = _game_subdir(layout, folder)
    if here is None:
        return ()
    return tuple(sorted(
        (e for e in here.iterdir()
         if e.name.lower().endswith(suffix) and not e.name.startswith(".")
         and e.is_file() and not e.is_symlink()),
        key=lambda e: conflict_key(e.name)))


def _leaf_problem(leaf: str) -> bool:
    return (not leaf or "/" in leaf or "\\" in leaf or leaf.startswith("."))


def read_head(path: Path, count: int) -> tuple[bytes, int]:
    """The first ``count`` bytes of a file, and its whole size."""
    with open(path, "rb") as fh:
        return fh.read(count), path.stat().st_size


def read_game_file(layout: Layout, folder: tuple[str, ...], leaf: str) -> bytes:
    """One of the player's own game files, whole. Never changed."""
    here = None if _leaf_problem(leaf) else _game_subdir(layout, folder)
    path = find_child(here, leaf) if here is not None else None
    if path is None or path.is_symlink() or not path.is_file():
        raise Refusal(f"{leaf} is not in your game folder any more, so Studio "
                      "has nothing to start from. Nothing was changed.")
    size = path.stat().st_size
    if size > MAX_GAME_FILE:
        raise Refusal(f"{leaf} is {human_bytes(size)}, which is more than any "
                      "file of the game. Studio did not read it.")
    return path.read_bytes()


def pack_file(layout: Layout, pack: str, folder: tuple[str, ...],
              leaf: str) -> Path | None:
    """The pack's own copy of a game file in the PC library, or None."""
    path = _case_twin(_pack_path(layout, pack, folder, leaf))
    if path.is_symlink() or not path.is_file():
        return None
    return path


def write_pack_file(layout: Layout, pack: str, folder: tuple[str, ...],
                    leaf: str, data: bytes) -> Path:
    """Put a changed game file in the pack, replacing the pack's own."""
    path = _case_twin(_pack_path(layout, pack, folder, leaf))
    _write_new(path, data, overwrite=True)
    return path


def drop_pack_file(layout: Layout, pack: str, folder: tuple[str, ...],
                   leaf: str, stock: bytes) -> None:
    """A file that is as in the game again leaves the pack in the library.

    Putting a pack on the card never removes a card file the library's
    copy lacks. So while the pack on the card still has this file, the
    library keeps it with the game's own bytes, and the next Put on card
    sets the card right too."""
    path = pack_file(layout, pack, folder, leaf)
    on_card = _packs_in(layout.mods_dir).get(conflict_key(pack))
    here = on_card
    for part in (*folder, leaf):
        here = find_child(here, part) if here is not None else None
    if here is not None:
        write_pack_file(layout, pack, folder, leaf, stock)
        return
    if path is None:
        return
    root = library_mods(layout)
    if not is_within(path, root):
        raise Refusal("That pack path leaves Studio's mods library.")
    path.unlink()
    # An empty pack would stay in the list with nothing to put on a card.
    parent = path.parent
    while parent != root and is_within(parent, root):
        try:
            parent.rmdir()
        except OSError:
            break              # something else is in it
        parent = parent.parent
