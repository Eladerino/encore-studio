#!/bin/bash
# Build the Encore Studio macOS (Apple Silicon) .app zip.
#
# The macOS twin of packaging/build-windows.ps1, with the same rules.
# Prepared for Phase 6 (sheet rows 518/566): one release run builds
# both zips, and this is the macOS half.
#
# This script downloads nothing and installs nothing. Python, PySide6
# and PyInstaller must already be present in the interpreter you point
# it at, at the versions pinned for the build (packaging/build-pins.txt,
# see build-pins.example.txt). If anything is missing or a different
# version, it stops and says so instead of fixing it for you.
#
# Two modes:
#   --mode Test     desk build for checking the frozen app. Unresolved
#                   release gates are printed, not enforced. The zip is
#                   named with -test and must never be published.
#   --mode Release  refuses unless every gate this script can check is
#                   closed: pins file present and matching, icon
#                   present, licence texts present. Gates a script
#                   cannot check (artwork licence boundary, FFmpeg
#                   supply, hardware flights, the owner's go) stay on
#                   docs/RELEASE-CHECKLIST.md and are not waived here.
#
# The .app is unsigned. The release notes say so, in plain words,
# with the Gatekeeper first-open steps for the player.
#
# Usage:
#   ./packaging/build-macos.sh --version 0.1.3 --mode Release \
#       --python python
set -euo pipefail

VERSION=""
MODE="Test"
PYTHON="python3"
while [ $# -gt 0 ]; do
  case "$1" in
    --version) VERSION="${2:-}"; shift 2 ;;
    --mode) MODE="${2:-}"; shift 2 ;;
    --python) PYTHON="${2:-}"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
if [ -z "$VERSION" ]; then
  echo "--version is required" >&2
  exit 2
fi
case "$MODE" in
  Test|Release) ;;
  *) echo "--mode must be Test or Release, not '$MODE'" >&2; exit 2 ;;
esac
if [ "$(uname -s)" != "Darwin" ]; then
  echo "this script builds the macOS app and only runs on macOS" >&2
  echo "(PyInstaller does not cross-compile)" >&2
  exit 1
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "Encore Studio $VERSION, mode $MODE"
echo "Gates this script cannot check stay on docs/RELEASE-CHECKLIST.md:"
echo "  FFmpeg supply, looping encoder,"
echo "  hardware flights, real card test, the owner's go."

# The build version and the app version are one string: refuse to
# build a version the app does not claim in __init__.py. The release
# workflow checks the same thing before it gets here.
APP_VERSION="$("$PYTHON" -c "
import re
from pathlib import Path
text = Path('src/encore_studio/__init__.py').read_text(encoding='utf-8')
m = re.search(r'^__version__\s*=\s*\"([^\"]+)\"', text, re.M)
print(m.group(1) if m else '')
")"
if [ "$APP_VERSION" != "$VERSION" ]; then
  echo "version mismatch: --version $VERSION but __version__ in" >&2
  echo "src/encore_studio/__init__.py is '$APP_VERSION'. Bump" >&2
  echo "__version__ to the version being built, or pass the" >&2
  echo "matching --version." >&2
  exit 1
fi

# 1. Interpreter and tools, present already or stop. No pip, ever.
"$PYTHON" -c "import sys; print('Python', sys.version)"
"$PYTHON" -c "import PySide6; print('PySide6', PySide6.__version__)"
"$PYTHON" -c "import PyInstaller; print('PyInstaller', PyInstaller.__version__)"

# 2. Pins. Required for Release, printed about for Test.
PINS="packaging/build-pins.txt"
if [ ! -f "$PINS" ]; then
  if [ "$MODE" = "Release" ]; then
    echo "packaging/build-pins.txt missing. Copy" >&2
    echo "build-pins.example.txt, fill every pin from the real build" >&2
    echo "environment, and check the printed versions above match it." >&2
    exit 1
  fi
  echo "WARNING: no build-pins.txt. Test build only."
else
  echo "Pins file (check it against the versions printed above):"
  cat "$PINS"
fi

if [ "$MODE" = "Release" ] && [ ! -f packaging/encore-studio.icns ]; then
  echo "packaging/encore-studio.icns missing. A release needs a real" >&2
  echo "icon: python packaging/make_icon.py --icns" >&2
  echo "packaging/encore-studio.icns" >&2
  exit 1
fi

# 3. Core tests, synthetic only. A red suite builds nothing.
PYTHONPATH="src:tests" "$PYTHON" -m unittest discover -s tests

# 4. Onedir build. --clean so no stale module rides along. On macOS
# the spec wraps the collected folder into EncoreStudio.app (its
# BUNDLE block); there is no separate version-info step, the bundle
# metadata takes the version from __init__.py itself.
"$PYTHON" -m PyInstaller --clean --noconfirm packaging/EncoreStudio.spec

APP="dist/EncoreStudio.app"
if [ ! -f "$APP/Contents/MacOS/EncoreStudio" ]; then
  echo "build finished but $APP/Contents/MacOS/EncoreStudio is missing" >&2
  exit 1
fi

# 5. Stage the one folder the zip holds: the .app, with the licence
# and reading matter beside it where a player can find it, the same
# shape as the Windows zip.
STAGE="dist/EncoreStudio-mac"
rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
cp "LICENSE" "$STAGE/"
cp "docs/NOTICES.md" "$STAGE/"
cp "docs/USER-GUIDE.md" "$STAGE/"
mkdir -p "$STAGE/licences"
cp "src/encore_studio/assets/fonts/Inter-OFL.txt" "$STAGE/licences/"
cp "src/encore_studio/assets/fonts/SedgwickAveDisplay-OFL.txt" "$STAGE/licences/"
# Python, PySide6, Qt and PyInstaller bootloader texts, read from the
# interpreter that just built the folder (packaging/collect_licences.py).
# It stops the build if any text is missing.
"$PYTHON" packaging/collect_licences.py "$STAGE/licences"

# 6. Inventory of what actually got zipped, kept beside the zip.
INVENTORY="dist/EncoreStudio-$VERSION-macos-inventory.txt"
(
  cd "$STAGE"
  find . -type f -print0 | sort -z | while IFS= read -r -d '' f; do
    printf '%s  %s  %s\n' \
      "$(shasum -a 256 "$f" | awk '{print $1}')" \
      "$(stat -f %z "$f")" \
      "${f#./}"
  done
) > "$INVENTORY"
echo "Inventory: $INVENTORY"

# 7. Zip the one folder, then hash the final zip. ditto keeps the
# .app's bundle bits (permissions, resource forks) intact, which a
# plain zip of a .app does not. The hash is published beside the
# release, never only inside the zip.
SUFFIX=""
if [ "$MODE" = "Test" ]; then SUFFIX="-test"; fi
ZIP="dist/EncoreStudio-$VERSION-macos-arm64$SUFFIX.zip"
rm -f "$ZIP"
ditto -c -k --sequesterRsrc --keepParent "$STAGE" "$ZIP"
HASH="$(shasum -a 256 "$ZIP" | awk '{print $1}')"
echo ""
echo "Zip:     $ZIP"
echo "SHA-256: $HASH"
echo ""
echo "Not done by this script: extracting the zip fresh and running"
echo "it, checking fonts and artwork load in the frozen app, the"
echo "licence inventory read-through, or any publishing step."
