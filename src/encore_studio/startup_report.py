"""Last-resort startup failure reporter (audit M9, Dec 21, 2026).

Standard library only, and it must stay that way: this module is
imported and run when the Qt app may not exist at all, including when
PySide6 itself failed to import. On a pre-window failure it appends
one diagnostic line to studio.log in the settings folder (falling
back to a log beside the executable, then the temp folder) and shows
a plain message where the platform allows: a ctypes MessageBox on
Windows, stderr elsewhere. It never raises: a reporter that throws
would hide the failure it was called for.
"""
from __future__ import annotations

import sys
import tempfile
import traceback
from datetime import datetime, timezone
from pathlib import Path


def _candidate_logs() -> list[Path]:
    paths = []
    try:
        from . import settings as _settings
        paths.append(_settings.settings_dir() / "studio.log")
    except Exception:
        pass
    try:
        paths.append(Path(sys.executable).resolve().parent / "studio.log")
    except Exception:
        pass
    paths.append(Path(tempfile.gettempdir()) / "encore-studio.log")
    return paths


def _write_line(line: str, log_path: Path | None = None) -> Path | None:
    targets = [Path(log_path)] if log_path is not None else _candidate_logs()
    for target in targets:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            return target
        except Exception:
            continue
    return None


def _show_message(text: str) -> None:
    try:
        if sys.platform.startswith("win"):
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, text, "Encore Studio could not start", 0x10)
        else:
            print(text, file=sys.stderr)
    except Exception:
        pass


def report_startup_failure(exc: BaseException,
                           log_path: Path | None = None) -> Path | None:
    """Record one startup failure and say so plainly. Never raises.
    Returns the log file written, or None when no log could be kept."""
    try:
        detail = "".join(
            traceback.format_exception(type(exc), exc,
                                       exc.__traceback__)).strip()
        one_line = " | ".join(detail.splitlines()[-3:]) if detail else str(exc)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        written = _write_line(
            f"{stamp} startup failed: {one_line}", log_path)
        where = (f" A note about it was saved in {written}."
                 if written is not None else
                 " Studio could not save a note about it either.")
        _show_message(
            "Encore Studio could not start.\n\n"
            f"{type(exc).__name__}: {exc}\n{where}")
        return written
    except Exception:
        return None


def run_guarded(main_fn, log_path: Path | None = None) -> int:
    """Run a main() and report, rather than swallow, a failure that
    happens before a window exists."""
    try:
        return main_fn()
    except BaseException as exc:  # noqa: BLE001 - last resort by design
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        report_startup_failure(exc, log_path)
        return 1
