"""Write the release notes for one Encore Studio zip.

The player text is read from docs/PACKAGING.md ("Exact player text for
the release notes"), so the notes and the docs never drift apart. Only
the version and the SHA-256 are filled in, as that section says.

    python packaging/release_notes.py --version 0.1.0 \
        --sha256 <hash of the final zip> --commit <sha> --out notes.md
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEADING = "## Exact player text for the release notes"


def player_text() -> str:
    doc = (ROOT / "docs" / "PACKAGING.md").read_text(encoding="utf-8")
    start = doc.index(HEADING)
    lines, in_quote = [], False
    for line in doc[start:].splitlines()[1:]:
        if line.startswith(">"):
            in_quote = True
            lines.append(line[2:] if line.startswith("> ") else "")
        elif in_quote:
            break
    if not lines:
        raise SystemExit("refusing: player text not found in PACKAGING.md")
    return "\n".join(lines).strip()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--version", required=True)
    p.add_argument("--sha256", required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    if not re.fullmatch(r"[0-9a-fA-F]{64}", a.sha256):
        raise SystemExit("refusing: --sha256 must be 64 hex digits")

    zip_name = f"EncoreStudio-{a.version}-windows.zip"
    text = player_text().replace("<version>", a.version)
    text = text.replace("<SHA-256>", a.sha256.upper())
    notes = f"""\
**Download:** `{zip_name}`

**SHA-256:** `{a.sha256.upper()}`

Built by GitHub Actions from commit `{a.commit}` on `main`, after the
full test suite passed. Windows only. The zip holds one folder: extract
the whole folder, keep it together, and run `EncoreStudio.exe` from
inside it. Updating means extracting the new folder; your library under
Documents stays where it is.

FFmpeg and vgmstream-cli are not in the zip. Studio downloads them only
when you ask, hash-checked against its pinned versions.

## Before you run it

{text}

## Licence

Encore Studio is GPL-3.0-only. `LICENSE`, `NOTICES.md` and the
`licences` folder inside the zip cover Studio and everything bundled
with it.
"""
    Path(a.out).write_text(notes, encoding="utf-8")
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
