"""Frozen-app entry point for the PyInstaller build.

Imports the PySide6 window directly, so a packaged build never depends
on how ``encore_studio.__main__`` routes a source checkout. The window
starts empty and touches no drive or card until a folder is chosen.
"""
from encore_studio.qt_app import main

if __name__ == "__main__":
    raise SystemExit(main())
