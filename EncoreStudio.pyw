#!python3.12
"""Double-click launcher for Encore Studio (no console window).

Opens the PySide6 app built from Claude's boards. The window starts
empty and touches no drive or card until a folder is chosen.

The ``#!python3.12`` first line matters on Windows: .pyw files open
through the py launcher (pyw.exe), whose default here is Python 3.14
without PySide6; the shebang makes it pick Python 3.12, which has
PySide6. If the file is ever started by an interpreter without PySide6
anyway, it re-execs once with the Python 3.12 pythonw beside the usual
per-user install, and otherwise lets the import error stand.

A failure before the window exists must not be silent in this
no-console path (audit M9): the last-resort reporter in
encore_studio.startup_report (standard library only, so it imports
even when PySide6 does not) logs the failure and shows a plain
message where the platform allows.
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "src"))


def _reexec_python312() -> None:
    if os.environ.get("ENCORE_STUDIO_REEXEC"):
        return
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return
    pythonw = (Path(local) / "Programs" / "Python" / "Python312"
               / "pythonw.exe")
    if pythonw.is_file() and Path(sys.executable).resolve() != pythonw.resolve():
        os.environ["ENCORE_STUDIO_REEXEC"] = "1"
        os.execv(str(pythonw), [str(pythonw), str(Path(__file__).resolve()),
                                *sys.argv[1:]])


def _report(exc) -> None:
    try:
        from encore_studio.startup_report import report_startup_failure
        report_startup_failure(exc)
    except Exception:
        pass


try:
    import PySide6  # noqa: F401
except ImportError as exc:
    _reexec_python312()
    _report(exc)
    raise

try:
    from encore_studio.qt_app import main  # noqa: E402
except BaseException as exc:  # noqa: BLE001 - pre-window, report it
    _report(exc)
    raise

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001 - pre-window, report it
        _report(exc)
        raise SystemExit(1) from exc
