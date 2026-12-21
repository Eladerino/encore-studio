"""Frozen-app entry point for the PyInstaller build.

Imports the PySide6 window directly, so a packaged build never depends
on how ``encore_studio.__main__`` routes a source checkout. The window
starts empty and touches no drive or card until a folder is chosen.

A failure before the window exists is reported by the last-resort
reporter (audit M9): a line in studio.log and a plain message where
the platform allows, never silence.
"""
from encore_studio.startup_report import run_guarded


def _main() -> int:
    from encore_studio.qt_app import main
    return main()


if __name__ == "__main__":
    raise SystemExit(run_guarded(_main))
