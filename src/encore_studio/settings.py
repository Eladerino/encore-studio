"""Per-user settings for Encore Studio (plan Dec 19, 2026, section 2).

One small JSON file per user, never per card: on Windows
``%LOCALAPPDATA%\\Encore Studio\\settings.json``, elsewhere
``~/.config/encore-studio/settings.json``. It remembers the tool files
the player picked, the copies Studio installed, and whether the
first-launch tools prompt has been answered.

A missing or unreadable settings file means defaults. Studio never
refuses to start over it, and a damaged file is replaced on the next
save rather than repaired by guessing. Writes are atomic: a temp file
in the same folder, then a replace, so a crash mid-save cannot leave
half a settings file behind.

``ENCORE_STUDIO_SETTINGS_FILE`` overrides the file path (tests use it
to stay out of the player's real settings).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

TOOL_NAMES = ("ffmpeg", "vgmstream")


def settings_dir() -> Path:
    """The per-user folder Studio keeps its own state in."""
    override = os.environ.get("ENCORE_STUDIO_SETTINGS_DIR")
    if override:
        return Path(override)
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / "Encore Studio"
    return Path.home() / ".config" / "encore-studio"


def settings_path() -> Path:
    override = os.environ.get("ENCORE_STUDIO_SETTINGS_FILE")
    if override:
        return Path(override)
    return settings_dir() / "settings.json"


def tools_root() -> Path:
    """Where Studio-installed tool copies live, one folder per version."""
    return settings_dir() / "tools"


def _defaults() -> dict:
    return {"tools": {"ffmpeg": {"path": None, "installed": None},
                      "vgmstream": {"path": None, "installed": None},
                      "setup_prompt_seen": False}}


def settings_file_damaged(path: Path | None = None) -> bool:
    """True when a settings file exists but cannot be read as a
    settings object. A missing file is not damaged: it is a first run."""
    target = Path(path) if path is not None else settings_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True
    return not isinstance(raw, dict)


def preserve_damaged_settings(path: Path | None = None) -> Path | None:
    """Copy a damaged settings file aside as settings.json.damaged,
    before any save can overwrite it, and return the copy's path.
    Returns None when the file is not damaged, and never raises: a
    copy that cannot be made must not stop Studio starting. An
    existing aside copy with the same bytes is kept as it is."""
    target = Path(path) if path is not None else settings_path()
    try:
        if not settings_file_damaged(target):
            return None
        aside = target.with_name(target.name + ".damaged")
        data = target.read_bytes()
        if aside.is_file() and aside.read_bytes() == data:
            return aside
        aside.write_bytes(data)
        return aside
    except OSError:
        return None


def load_settings(path: Path | None = None) -> dict:
    """The settings, with defaults filling anything missing or damaged.

    Never raises: an unreadable or malformed file is defaults, because
    the settings only ever hold conveniences (tool picks), never data
    the player cannot replace."""
    data = _defaults()
    target = Path(path) if path is not None else settings_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return data
    if not isinstance(raw, dict):
        return data
    tools = raw.get("tools")
    if isinstance(tools, dict):
        for name in TOOL_NAMES:
            entry = tools.get(name)
            if isinstance(entry, dict):
                picked = entry.get("path")
                if isinstance(picked, str) and picked:
                    data["tools"][name]["path"] = picked
                installed = entry.get("installed")
                if isinstance(installed, dict) and \
                        isinstance(installed.get("version"), str) and \
                        isinstance(installed.get("path"), str):
                    data["tools"][name]["installed"] = {
                        "version": installed["version"],
                        "path": installed["path"],
                        "sha256": installed.get("sha256")
                        if isinstance(installed.get("sha256"), str)
                        else None}
        if tools.get("setup_prompt_seen") is True:
            data["tools"]["setup_prompt_seen"] = True
    return data


def _replace_with_retry(tmp: str, target: Path, attempts: int = 6,
                        pause: float = 0.1) -> None:
    """os.replace, retried briefly on PermissionError. On Windows a
    replace fails while another handle holds the file without delete
    sharing (a second Studio reading it, an antivirus scan, OneDrive);
    those holds last moments, so a short retry turns a spurious
    failure into a save. The last failure is still raised."""
    for attempt in range(attempts):
        try:
            os.replace(tmp, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(pause)


def save_settings(data: dict, path: Path | None = None) -> Path:
    """Write the settings atomically (temp file + replace)."""
    target = Path(path) if path is not None else settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".settings-", suffix=".tmp",
                               dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        _replace_with_retry(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


def _update(mutate, path: Path | None = None) -> dict:
    data = load_settings(path)
    mutate(data)
    save_settings(data, path)
    return data


def tool_path(name: str, path: Path | None = None) -> str | None:
    return load_settings(path)["tools"][name]["path"]


def set_tool_path(name: str, picked: str | None,
                  path: Path | None = None) -> dict:
    def change(data):
        data["tools"][name]["path"] = picked
    return _update(change, path)


def installed_record(name: str, path: Path | None = None) -> dict | None:
    return load_settings(path)["tools"][name]["installed"]


def set_installed_record(name: str, record: dict | None,
                         path: Path | None = None) -> dict:
    def change(data):
        data["tools"][name]["installed"] = record
    return _update(change, path)


def setup_prompt_seen(path: Path | None = None) -> bool:
    return bool(load_settings(path)["tools"]["setup_prompt_seen"])


def mark_setup_prompt_seen(path: Path | None = None) -> dict:
    def change(data):
        data["tools"]["setup_prompt_seen"] = True
    return _update(change, path)
