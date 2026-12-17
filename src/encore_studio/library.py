"""Where the PC library lives.

The Studio library is on the PC, under the user's Documents folder, in a
folder called "Encore Studio". The SD card holds only the active copy of
a track. Nothing here creates a folder: resolving a path writes nothing,
and the library folders are created by the first journalled change that
needs them.

Windows Documents can be redirected (another drive, OneDrive, a network
folder), so the drive letter is never assumed. On Windows the redirected
location is read from the per-user shell folders registry value through
the standard library winreg module; if that value is missing or unusable,
the fallback is Documents under the user's home folder. Honest limit:
the registry value is what Windows records for the known folder, but this
code has not been run on a real Windows machine with redirected
Documents, so that path is unproven until it is.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

LIBRARY_FOLDER_NAME = "Encore Studio"
_UNSET = object()


def _windows_documents_registry_value() -> str | None:
    """The recorded Documents location, or None. Read only."""
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer"
                r"\User Shell Folders") as key:
            value, _kind = winreg.QueryValueEx(key, "Personal")
    except OSError:
        return None
    return value if isinstance(value, str) and value.strip() else None


def documents_dir(home: str | Path | None = None, system: str | None = None,
                  registry_value=_UNSET) -> Path:
    """The user's Documents folder, without assuming a drive letter.

    home, system and registry_value are injectable so tests never read a
    real home folder or a real registry.
    """
    home_path = Path(home).expanduser() if home is not None else Path.home()
    platform = sys.platform if system is None else system
    if platform.startswith("win"):
        value = (_windows_documents_registry_value()
                 if registry_value is _UNSET else registry_value)
        if isinstance(value, str) and value.strip():
            expanded = value.replace("%USERPROFILE%", str(home_path))
            expanded = os.path.expandvars(expanded)
            candidate = Path(expanded).expanduser()
            # A relative or still-unexpanded value is not believable.
            if candidate.is_absolute() and "%" not in str(candidate):
                return candidate
    return home_path / "Documents"


def default_library_dir(library_base: str | Path | None = None,
                        home: str | Path | None = None,
                        system: str | None = None,
                        registry_value=_UNSET) -> Path:
    """The library root.

    library_base, when given, is the exact library root, not a parent to
    add a folder name to. That keeps tests and a future user-chosen
    library location unambiguous. Without it, the root is
    Documents/Encore Studio.
    """
    if library_base is not None:
        return Path(library_base).expanduser()
    return documents_dir(home=home, system=system,
                         registry_value=registry_value) / LIBRARY_FOLDER_NAME


def nearest_existing(path: Path) -> Path:
    """The closest existing ancestor, for free-space and volume checks on
    a library that does not exist yet."""
    p = Path(os.path.abspath(path))
    while not p.exists() and p.parent != p:
        p = p.parent
    return p
