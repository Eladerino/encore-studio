"""Character stats: the numbers behind each character, edited into a pack.

Each of the game's characters has a file, Media/Player/<Name>.bin, that
starts with a block of numbers: stamina, cans, speeds, turning, damage.
Studio reads the block, shows it in units a person can read, and writes
what the player changes into a copy of that file in a mod pack in the PC
library. The game folder is only ever read.

What each number means, its place, unit and limits, and how the block is
found, are ported from JSRF Blackbook by Miggas (src/jstats.c at 27d8203,
MIT licence). Blackbook edits the game's file in place; Studio does not.

  Copyright (c) 2026 Miggas
  The MIT licence text is in packaging/licences/JSRF-Blackbook-MIT.txt.

A pack made here holds a changed copy of a file from the player's own
game, so it is for their own use and not for passing on.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from pathlib import Path

from .common import Refusal, conflict_key
from .detection import Layout
from .gamefiles import (drop_pack_file, game_files, pack_file, read_game_file,
                        read_head, write_pack_file)

PLAYER_DIR = ("Media", "Player")
DEFAULT_STATS_PACK = "My characters"

STATS_NOTE = (
    "Character stats need an Encore build that lets mod packs change "
    "characters, and have not been tried in the game yet.")

# The game's numbers are speeds a frame (a speed of 1 is a tenth of a
# metre a frame, 60 frames a second), angles of 65536 to a turn, and
# tenths of a metre.
KMH = 21.6
DEG = 360.0 / 65536.0
FRAME = 1 / 60.0
BLOCK_BYTES = 0x1E0

INT, FLOAT = True, False
(HEALTH, SPEED, JUMP, DAMAGE,
 MOVE, AIR, PIPE, BODY, POWER) = range(9)
GROUPS = ("Health and cans", "Speed", "Jumping, turning and rails",
          "Damage taken", "Slopes and turning", "In the air and falling",
          "Half-pipes", "Walls and size", "With the invincible item")
# The short list; the rest is under Advanced.
MAIN_GROUPS = (HEALTH, SPEED, JUMP, DAMAGE)
ADVANCED_GROUPS = (MOVE, AIR, PIPE, BODY, POWER)


@dataclass(frozen=True)
class Stat:
    at: int            # from the block's start
    is_int: bool
    group: int
    scale: float       # shown = the game's number times this
    unit: str
    name: str
    hint: str
    low: float         # as shown; a file's own number beyond these stays
    high: float
    step: float


def _one(*fields) -> tuple[Stat, ...]:
    return (Stat(*fields),)


def _move(at, is_int, group, *rest) -> tuple[Stat, ...]:
    """A number of the block of moving, which the file has twice: for
    skating, and 0x98 further on for while the invincible item lasts."""
    return (Stat(at, is_int, group, *rest),
            Stat(at + 0x98, is_int, POWER, *rest))


STATS: tuple[Stat, ...] = (
    *_one(0x00, INT, HEALTH, 1.0, "", "Stamina",
          "Health when full.", 1, 999, 5),
    *_one(0x0C, INT, HEALTH, 1.0, "", "Most cans",
          "How many spray cans they can carry.", 1, 99, 1),
    *_one(0x4C, INT, HEALTH, 1.0, "cans", "Boost dash costs",
          "", 0, 99, 1),
    *_one(0x10, FLOAT, HEALTH, 1.0, "s", "Time between sprays",
          "Lower sprays faster.", 0.02, 5, 0.01),
    *_one(0x1DC, FLOAT, HEALTH, 1.0, "", "Graffiti stamina",
          "How much spray it takes to beat them, when their back is the target.", 0.1, 100, 0.5),
    *_one(0x20, INT, HEALTH, 1.0, "", "Tired below",
          "With less stamina than this they move as if tired.", 0, 999, 1),
    *_move(0xB0, FLOAT, SPEED, KMH, "km/h", "Skating speed",
           "On level ground.", 1, 500, 1),
    *_move(0xB8, FLOAT, SPEED, KMH, "km/h", "Top speed",
           "Without a boost, downhill too. Higher makes speeding up slower.", 1, 500, 1),
    *_move(0xAC, FLOAT, SPEED, KMH, "km/h", "Boost dash speed",
           "", 1, 500, 1),
    *_move(0xB4, FLOAT, SPEED, KMH, "", "Acceleration",
           "Higher speeds up, and slows down, faster.", 0.05, 100, 0.1),
    *_one(0x64, FLOAT, SPEED, 1.0, "x", "Speed onto a rail or wall",
          "Their speed is multiplied by this as a grind or wallride starts.", 0.1, 10, 0.05),
    *_one(0x54, FLOAT, SPEED, KMH, "km/h", "Speed with police on them",
          "While they hang on.", 1, 500, 1),
    *_one(0x5C, FLOAT, JUMP, 5.0, "%", "Fall strength",
          "How hard they drop after a jump or off an edge.", 5, 1000, 5),
    *_one(0x60, INT, JUMP, FRAME, "s", "Jump time",
          "Up and down, always 2 m high. Longer falls softer too. A trick "
          "jump lasts as its trick does.",
          0.2, 10, 0.05),
    *_move(0x108, FLOAT, JUMP, 1.0, "", "Turning when slow",
           "Added to the turning at top speed, the more the slower they go.", 0, 10, 0.05),
    *_move(0x104, FLOAT, JUMP, 1.0, "", "Turning at top speed",
           "", 0, 10, 0.05),
    *_move(0x128, INT, JUMP, DEG * 60, "° a second", "Turning in the air",
           "", 0, 720, 1),
    *_move(0x13C, FLOAT, JUMP, 0.1, "m", "Rail reach",
           "How near a rail has to be for them to land on it.", 0.05, 10, 0.05),
    *_one(0x24, INT, DAMAGE, 1.0, "", "Hit or rammed",
          "By most enemies and rivals.", 0, 999, 1),
    *_one(0x28, INT, DAMAGE, 1.0, "", "Held by police",
          "", 0, 999, 1),
    *_one(0x38, INT, DAMAGE, 1.0, "", "Shot",
          "", 0, 999, 1),
    *_one(0x3C, INT, DAMAGE, 1.0, "", "Explosion",
          "", 0, 999, 1),
    *_one(0x34, INT, DAMAGE, 1.0, "", "Fire",
          "", 0, 999, 1),
    *_one(0x30, INT, DAMAGE, 1.0, "", "Electric fence",
          "", 0, 999, 1),
    *_one(0x40, INT, DAMAGE, 1.0, "", "Falling from high up",
          "Landing hard.", 0, 999, 1),
    *_one(0x44, INT, DAMAGE, 1.0, "", "Knocked back hard",
          "", 0, 999, 1),
    *_one(0x48, INT, DAMAGE, 1.0, "", "Falling off the stage",
          "", 0, 999, 1),
    *_one(0x2C, INT, DAMAGE, 1.0, "", "Other hits",
          "", 0, 999, 1),
    *_move(0xC4, FLOAT, MOVE, KMH, "km/h", "Speed lost uphill",
           "On the steepest slope.", 0, 500, 1),
    *_move(0xC8, INT, MOVE, DEG, "°", "Uphill: slower from",
           "", 0, 29, 1),
    *_move(0xC0, INT, MOVE, DEG, "°", "Uphill: slowest from",
           "Steeper than this, they slide back down.", 30, 89, 1),
    *_move(0xD0, FLOAT, MOVE, KMH, "km/h", "Speed gained downhill",
           "On the steepest slope, up to the top speed.", 0, 500, 1),
    *_move(0xD4, INT, MOVE, DEG, "°", "Downhill: faster from",
           "", 0, 29, 1),
    *_move(0xCC, INT, MOVE, DEG, "°", "Downhill: fastest from",
           "", 30, 89, 1),
    *_move(0x110, FLOAT, MOVE, 1.0, "", "Boosting: turning when slow",
           "Added to the next one.", 0, 10, 0.05),
    *_move(0x10C, FLOAT, MOVE, 1.0, "", "Boosting: turning at full speed",
           "", 0, 10, 0.05),
    *_move(0x100, INT, MOVE, DEG, "°", "Skid from",
           "The stick this far off the way they go stops them in place of "
           "turning them.",
           1, 179, 1),
    *_one(0xA8, FLOAT, AIR, KMH, "km/h", "Trick jump from",
          "At this speed or more a jump can be a trick.", 0, 500, 1),
    *_one(0x84, FLOAT, AIR, KMH, "km/h", "Pushing off in the air",
          "The speed the stick gives in a jump from a standstill.", 0, 500, 1),
    *_one(0x88, FLOAT, AIR, KMH * 60, "km/h a second", "Braking in the air",
          "The stick held backwards.", 0, 2000, 1),
    *_move(0x12C, INT, AIR, DEG, "°", "Air brake from",
           "The stick this far off the way they go brakes.", 1, 179, 1),
    *_move(0x124, INT, AIR, DEG, "°", "Air turn from",
           "Less than this off, they don't turn.", 0, 90, 1),
    *_one(0x80, FLOAT, AIR, KMH, "km/h", "Fastest fall",
          "", 1, 500, 1),
    *_one(0x7C, INT, AIR, FRAME, "s", "Shortest jump",
          "The button let go sooner still rises for this long.", 0, 10, 0.02),
    *_one(0x8C, INT, AIR, FRAME, "s", "Jump with police on them",
          "How long it rises.", 0, 10, 0.02),
    *_one(0x6C, FLOAT, AIR, KMH, "km/h", "Knocked back: fastest fall",
          "", 1, 1000, 1),
    *_one(0x90, FLOAT, AIR, 0.1, "m", "Knocked back: how high",
          "", 0, 50, 0.1),
    *_one(0x94, INT, AIR, FRAME, "s", "Knocked back: how long",
          "", 0.1, 10, 0.05),
    *_one(0x14, FLOAT, AIR, 1.0, "s", "Time down",
          "On the floor after being knocked down.", 0.05, 60, 0.1),
    *_one(0x98, FLOAT, PIPE, KMH, "km/h", "Air trick from",
          "Out of the top at this speed or more, it's a trick.", 0, 500, 0.5),
    *_move(0xDC, FLOAT, PIPE, KMH, "km/h", "Half-pipe: steering from",
           "Slower than this on the steep part, they turn down it.", 0, 500, 1),
    *_move(0xEC, FLOAT, PIPE, KMH, "km/h", "Half-pipe: steering near the top from",
           "", 0, 500, 1),
    *_move(0xE0, INT, PIPE, DEG, "° a second", "Half-pipe: turning down",
           "", 0, 720, 5),
    *_move(0xF0, INT, PIPE, DEG, "° a second", "Half-pipe: turning down near the top",
           "", 0, 720, 5),
    *_move(0x118, FLOAT, PIPE, 1.0, "", "Half-pipe: turning when slow",
           "Added to the next one.", 0, 10, 0.05),
    *_move(0x114, FLOAT, PIPE, 1.0, "", "Half-pipe: turning at top speed",
           "", 0, 10, 0.05),
    *_move(0x120, FLOAT, PIPE, 1.0, "", "Half-pipe boost: turning when slow",
           "Added to the next one.", 0, 10, 0.05),
    *_move(0x11C, FLOAT, PIPE, 1.0, "", "Half-pipe boost: turning at full speed",
           "", 0, 10, 0.05),
    *_move(0x140, FLOAT, PIPE, 0.1, "m", "Handplant reach",
           "How near the edge has to be.", 0.05, 10, 0.05),
    *_move(0x130, FLOAT, BODY, 0.1, "m", "Body size",
           "What bumps into walls. Much bigger or smaller can get them stuck.", 0.1, 5, 0.05),
    *_move(0x134, FLOAT, BODY, 0.1, "m", "Wallride reach",
           "How near a wall has to be.", 0.1, 10, 0.05),
    *_move(0x138, FLOAT, BODY, 0.1, "m", "Away from the wall",
           "Where they ride, off the wall.", 0, 5, 0.05),
)

# The names the characters have in the game. Their files keep the first
# game's names, and two never got one.
CHARACTER_NAMES = {
    "beat": "Beat", "bis": "Rhyth", "clutch": "Clutch", "combo": "Combo",
    "corn": "Corn", "cube": "Cube", "djk": "Professor K", "galam": "Garam",
    "gouji": "Gouji", "gum": "Gum", "hellmets": "Golden Rhino",
    "immortal": "Immortal", "jazz": "Jazz", "lshocker": "Love Shocker",
    "ntank": "Noise Tank", "pjam": "Poison Jam", "pots": "Pots",
    "rapid99": "Rapid 99", "soda": "Soda", "sugar": "Boogie",
    "typea": "Roboy", "typeb": "A. KU. MU", "yoyo": "Yoyo",
    "yoyob": "NT 3000", "zerobeat": "Zero Beat"}


# --------------------------------------------------------- the block

def _first_item(head: bytes, at: int, size: int,
                magic: bytes) -> tuple[int, int] | None:
    """Where a container's first item is, and its size: "MULT" or "NORM",
    how many, then from 16 on the item's start, the next one's, its size."""
    if size < 32 or head[at:at + 4] != magic or len(head) < at + 32:
        return None
    count, = struct.unpack_from("<I", head, at + 4)
    start, _next, length = struct.unpack_from("<III", head, at + 16)
    if not count or not length or start > size or length > size - start:
        return None
    return at + start, length


def find_block(head: bytes, size: int | None = None) -> int | None:
    """Where the stats are in a character's file, or None when it has
    none. ``head`` may be only the file's start; ``size`` is then the
    whole file's size."""
    size = len(head) if size is None else size
    outer = _first_item(head, 0, size, b"MULT")
    inner = _first_item(head, *outer, b"NORM") if outer else None
    if inner is None or inner[1] < BLOCK_BYTES:
        return None
    return inner[0]


def _round(x: float, places: int) -> float:
    """Half up, as the numbers are shown."""
    return math.floor(x * 10 ** places + 0.5) / 10 ** places


def get_stat(block: bytes, stat: Stat) -> float:
    """The number as shown."""
    if stat.is_int:
        raw, = struct.unpack_from("<i", block, stat.at)
        if stat.scale == 1.0:
            return float(raw)
        # To a whole tenth of a degree or a hundredth of a second: 546 is 3.
        return _round(raw * stat.scale, 2 if stat.scale == FRAME else 1)
    raw, = struct.unpack_from("<f", block, stat.at)
    return raw * stat.scale


def same_shown(a: float, b: float) -> bool:
    if not (math.isfinite(a) and math.isfinite(b)):
        return a == b
    return _round(a, 2) == _round(b, 2)


def show(value: float) -> str:
    if not math.isfinite(value):
        return "?"
    return f"{_round(value, 2):.2f}".rstrip("0").rstrip(".")


def set_stat(block: bytearray, stock: bytes, stat: Stat, value: float) -> bool:
    """Set a number from how it is shown. A number that shows as the
    stock one does gives the stock file's own bytes, so setting one back
    leaves nothing behind. True when the block changed."""
    if same_shown(value, get_stat(stock, stat)):
        new = bytes(stock[stat.at:stat.at + 4])
    elif same_shown(value, get_stat(block, stat)):
        return False
    else:
        if not math.isfinite(value) or not stat.low <= value <= stat.high:
            raise Refusal(
                f"{stat.name} can be {show(stat.low)} to {show(stat.high)}"
                f"{' ' + stat.unit if stat.unit else ''}.", code="stat_range")
        raw = value / stat.scale
        new = struct.pack("<i", math.floor(raw + 0.5)) if stat.is_int \
            else struct.pack("<f", raw)
    if new == block[stat.at:stat.at + 4]:
        return False
    block[stat.at:stat.at + 4] = new
    return True


def parse_value(text: str, stat: Stat) -> float:
    """What was typed, as a number within the stat's limits."""
    try:
        value = float(text.strip().replace(",", "."))
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise Refusal(f"{stat.name}: type a number.", code="stat_number")
    return value


# ---------------------------------------------------------- characters

@dataclass(frozen=True)
class Character:
    file: str          # "Beat.bin", as the game folder spells it
    name: str
    stock: bytes       # the block in the game's own file
    block: bytes       # as it is in the pack, or the stock one
    in_pack: bool = False

    @property
    def changed(self) -> tuple[Stat, ...]:
        return tuple(s for s in STATS if not same_shown(
            get_stat(self.block, s), get_stat(self.stock, s)))


@dataclass(frozen=True)
class CharacterList:
    characters: tuple[Character, ...]
    problems: tuple[str, ...] = field(default_factory=tuple)


def character_name(file: str) -> str:
    stem = file[:-4] if file.lower().endswith(".bin") else file
    return CHARACTER_NAMES.get(conflict_key(stem), stem)


def _block_of(path: Path) -> bytes | None:
    """The stats out of a file, reading only its start."""
    head, size = read_head(path, 4096)
    at = find_block(head, size)
    if at is not None and at + BLOCK_BYTES > len(head):
        head, size = read_head(path, at + BLOCK_BYTES)
    elif at is None and head[:4] == b"MULT" and size > len(head):
        # The first item may start past what was read.
        start, = struct.unpack_from("<I", head, 16) if len(head) >= 20 else (0,)
        if start < size and start + 32 > len(head):
            head, size = read_head(path, min(size, start + 32 + 4096))
            at = find_block(head, size)
            if at is not None and at + BLOCK_BYTES > len(head):
                head, size = read_head(path, at + BLOCK_BYTES)
    if at is None or at + BLOCK_BYTES > len(head):
        return None
    return bytes(head[at:at + BLOCK_BYTES])


def list_characters(layout: Layout, pack: str = DEFAULT_STATS_PACK) -> CharacterList:
    """Every character file with stats in the player's game folder, with
    the numbers the pack gives it. Reads the start of each file."""
    out, problems = [], []
    for path in game_files(layout, PLAYER_DIR, ".bin"):
        try:
            stock = _block_of(path)
        except OSError as exc:
            problems.append(f"{path.name} could not be read: {exc.strerror or exc}")
            continue
        if stock is None:
            continue           # not a character: shared animation and the like
        mine = pack_file(layout, pack, PLAYER_DIR, path.name)
        block = None
        if mine is not None:
            try:
                block = _block_of(mine)
            except OSError:
                block = None
            if block is None:
                problems.append(
                    f"{path.name} in {pack} has no stats Studio can read, so "
                    "the game's own are shown. Saving replaces it.")
        out.append(Character(path.name, character_name(path.name), stock,
                             block if block is not None else stock,
                             mine is not None))
    out.sort(key=lambda c: (conflict_key(c.name), conflict_key(c.file)))
    return CharacterList(tuple(out), tuple(problems))


def edited_block(character: Character, values: dict[int, float]) -> bytes:
    """The character's block with ``values`` (place to number as shown)
    put in. Refuses a number outside its limits by name."""
    block = bytearray(character.block)
    by_place = {s.at: s for s in STATS}
    for at, value in values.items():
        set_stat(block, character.stock, by_place[at], value)
    return bytes(block)


@dataclass(frozen=True)
class StatsSaved:
    pack: str
    saved: tuple[str, ...]      # names of the characters now changed
    restored: tuple[str, ...]   # names of those back as in the game


def save_characters(layout: Layout, edits: dict[str, dict[int, float]],
                    pack: str = DEFAULT_STATS_PACK, emit=None) -> StatsSaved:
    """Write changed stats into the pack in the PC library.

    Every file is made and checked before the first is written. The base
    is the pack's own copy when it has a good one, so what else the pack
    changes in that file stays; otherwise the game's file, read whole. A
    character put back to the game's numbers with nothing else changed
    leaves the pack."""
    ready: list[tuple[str, str, bytes, bytes]] = []
    for file, values in edits.items():
        stock_file = read_game_file(layout, PLAYER_DIR, file)
        at = find_block(stock_file)
        if at is None:
            raise Refusal(f"Your game's {file} has no character stats in it, "
                          "so nothing was saved.")
        stock = stock_file[at:at + BLOCK_BYTES]
        base, base_at = stock_file, at
        mine = pack_file(layout, pack, PLAYER_DIR, file)
        if mine is not None:
            data = mine.read_bytes()
            mine_at = find_block(data)
            if mine_at is not None and mine_at + BLOCK_BYTES <= len(data):
                base, base_at = data, mine_at
        person = Character(file, character_name(file), stock,
                           base[base_at:base_at + BLOCK_BYTES])
        block = edited_block(person, values)
        new = base[:base_at] + block + base[base_at + BLOCK_BYTES:]
        ready.append((file, person.name, new, stock_file))
    saved, restored = [], []
    for done, (file, name, new, stock_file) in enumerate(ready):
        if new == stock_file:
            drop_pack_file(layout, pack, PLAYER_DIR, file, stock_file)
            restored.append(name)
        else:
            write_pack_file(layout, pack, PLAYER_DIR, file, new)
            saved.append(name)
        if emit is not None:
            emit((done + 1) / len(ready))
    return StatsSaved(pack, tuple(saved), tuple(restored))
