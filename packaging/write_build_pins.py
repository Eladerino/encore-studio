"""Write packaging/build-pins.txt from the environment that builds.

Used by the release workflow before packaging/build-windows.ps1, so a
release build records what it was actually built with, not what was
meant. The versions come from packaging/requirements-build.txt; this
file is the proof of what got installed. Desk builders can run it too:

    python packaging/write_build_pins.py

Fills every line in packaging/build-pins.example.txt from this machine.
"""
from __future__ import annotations

import importlib.metadata as md
import os
import platform
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def commit() -> str:
    sha = os.environ.get("GITHUB_SHA")
    if sha:
        return sha
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        raise SystemExit("refusing: cannot tell which Studio commit this is")


def main() -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import qVersion

    wheels = ", ".join(f"{name} {md.version(name)}" for name in (
        "PySide6", "PySide6_Essentials", "PySide6_Addons", "shiboken6"))
    runner = os.environ.get("ImageOS", "")
    image = os.environ.get("ImageVersion", "")
    built_on = platform.platform()
    if runner:
        built_on += f" (GitHub runner image {runner} {image})".rstrip()

    lines = [
        "Encore Studio build pins, written by packaging/write_build_pins.py",
        "from the environment that ran the build. Do not hand-edit.",
        "",
        f"python:       {platform.python_version()} "
        f"({platform.python_implementation()}, "
        f"{platform.architecture()[0]}, {sys.version.split()[0]})",
        f"pyside6:      {wheels}",
        f"qt:           {qVersion()} (inside PySide6; the folder inventory "
        "beside the zip lists every Qt file actually bundled)",
        f"pyinstaller:  {md.version('pyinstaller')}, hooks contrib "
        f"{md.version('pyinstaller-hooks-contrib')}",
        "ffmpeg:       not bundled; Studio downloads the pinned build on the "
        "player's yes (src/encore_studio/tool_pins.json)",
        "vgmstream:    not bundled; same as FFmpeg",
        f"windows:      built on {built_on}",
        f"studio:       commit {commit()}",
    ]
    out = HERE / "build-pins.txt"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(out.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
