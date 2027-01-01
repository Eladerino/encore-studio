"""Copy the third-party licence texts into a built Encore Studio folder.

Called by packaging/build-windows.ps1 after PyInstaller, so the zip
carries, in its licences/ folder, the texts for what the build bundles
beside Studio's own LICENSE (GPL-3.0-only):

- Python: the LICENSE.txt of the interpreter that built the folder
- PySide6, shiboken6 and Qt: LGPL-3.0 (packaging/licences/LGPL-3.0.txt,
  the FSF text; Studio's LICENSE already holds the GPL-3.0 text)
- PyInstaller's bootloader: PyInstaller's own COPYING.txt
- THIRD-PARTY.txt: the exact versions in this build and where each
  component's source is published
- JSRF Blackbook: its MIT text, for the parts Studio ports from it

Everything is read from the environment that ran the build, so the
versions written down are the versions that were bundled. Run it with
the same interpreter as PyInstaller:

    python packaging/collect_licences.py dist/EncoreStudio/licences

It refuses, and the build stops, if any text is missing.
"""
from __future__ import annotations

import importlib.metadata as md
import platform
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def python_licence() -> Path:
    base = Path(sys.base_prefix)
    candidates = [base / "LICENSE.txt",
                  base / "Lib" / "LICENSE.txt",
                  base / "lib" / f"python{sys.version_info.major}."
                  f"{sys.version_info.minor}" / "LICENSE.txt"]
    for path in candidates:
        if path.is_file():
            return path
    raise SystemExit("refusing: Python's LICENSE.txt not found under "
                     f"{base}; a zip without it is not a release")


def pyinstaller_copying() -> Path:
    for f in md.files("pyinstaller") or []:
        if f.name.upper() == "COPYING.TXT":
            return Path(f.locate())
    raise SystemExit("refusing: PyInstaller's COPYING.txt not found")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    dest = Path(argv[0])
    dest.mkdir(parents=True, exist_ok=True)

    lgpl = HERE / "licences" / "LGPL-3.0.txt"
    if not lgpl.is_file():
        raise SystemExit(f"refusing: {lgpl} missing")
    blackbook = HERE / "licences" / "JSRF-Blackbook-MIT.txt"
    if not blackbook.is_file():
        raise SystemExit(f"refusing: {blackbook} missing")

    shutil.copyfile(python_licence(), dest / "Python-LICENSE.txt")
    shutil.copyfile(lgpl, dest / "LGPL-3.0.txt")
    shutil.copyfile(blackbook, dest / "JSRF-Blackbook-MIT.txt")
    shutil.copyfile(pyinstaller_copying(), dest / "PyInstaller-COPYING.txt")

    from PySide6 import __version__ as pyside_version
    from PySide6.QtCore import qVersion
    shiboken = md.version("shiboken6")
    pyinstaller = md.version("pyinstaller")
    qt = qVersion()
    py = platform.python_version()

    (dest / "THIRD-PARTY.txt").write_text(f"""\
Third-party software bundled in this Encore Studio folder
=========================================================

Encore Studio itself is GPL-3.0-only; its text is LICENSE, beside the
executable. NOTICES.md beside it lists the fonts and artwork. The
licence texts for everything below are in this licences folder.

Python {py}
  Licence: Python Software Foundation License; see Python-LICENSE.txt.
  Source: https://www.python.org/downloads/source/

PySide6 {pyside_version} and shiboken6 {shiboken} (Qt for Python)
Qt {qt}, the Qt libraries and plugins inside PySide6
  Licence: LGPL-3.0 (see LGPL-3.0.txt; the GPL-3.0 text it builds on
  is LICENSE beside the executable). Offered by The Qt Company under
  LGPL-3.0, GPL-2.0 or GPL-3.0.
  These libraries sit in this folder as separate, unmodified files, so
  you can replace them with your own build of the same version.
  Source: https://code.qt.io/cgit/pyside/pyside-setup.git/ (tag
  v{pyside_version}) and https://download.qt.io/official_releases/qt/

PyInstaller {pyinstaller} bootloader
  Licence: GPL-2.0-or-later with the PyInstaller bootloader exception;
  see PyInstaller-COPYING.txt.
  Source: https://github.com/pyinstaller/pyinstaller (tag v{pyinstaller})

JSRF Blackbook by Miggas, parts ported into Studio's own code
  Licence: MIT; see JSRF-Blackbook-MIT.txt.
  Source: https://github.com/Miggas/JSRF-Blackbook

Not bundled: FFmpeg and vgmstream-cli. Studio downloads them only when
you ask it to, into its own tools folder, and each download carries its
own licence (see NOTICES.md, "Tool downloads").
""", encoding="utf-8")
    for p in sorted(dest.iterdir()):
        print(f"licences/{p.name}  {p.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
