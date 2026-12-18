"""python -m encore_studio opens the desktop window (the PySide6 app,
the same one EncoreStudio.pyw starts)."""
from .qt_app import main

if __name__ == "__main__":
    raise SystemExit(main())
