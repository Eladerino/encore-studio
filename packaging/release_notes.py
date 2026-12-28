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
    p.add_argument("--mac-sha256", default=None,
                   help="SHA-256 of the macOS zip, when this release "
                        "carries one; the notes then list both downloads "
                        "and carry the Gatekeeper note for the Mac app")
    p.add_argument("--commit", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    if not re.fullmatch(r"[0-9a-fA-F]{64}", a.sha256):
        raise SystemExit("refusing: --sha256 must be 64 hex digits")
    if a.mac_sha256 is not None and \
            not re.fullmatch(r"[0-9a-fA-F]{64}", a.mac_sha256):
        raise SystemExit("refusing: --mac-sha256 must be 64 hex digits")

    zip_name = f"EncoreStudio-{a.version}-windows.zip"
    text = player_text().replace("<version>", a.version)
    text = text.replace("<SHA-256>", a.sha256.upper())
    download = (f"**Download:** `{zip_name}`\n\n"
                f"**SHA-256:** `{a.sha256.upper()}`")
    platform = (
        "Built by GitHub Actions from commit "
        f"`{a.commit}` on `main`, after the\n"
        "full test suite passed. Windows only. The zip holds one folder: "
        "extract\n"
        "the whole folder, keep it together, and run `EncoreStudio.exe` "
        "from\n"
        "inside it. Updating means extracting the new folder; your "
        "library under\n"
        "Documents stays where it is.")
    gatekeeper = ""
    tools = (
        "FFmpeg and vgmstream-cli are not in the zip. Studio downloads "
        "them only\n"
        "when you ask, hash-checked against its pinned versions.")
    if a.mac_sha256:
        mac_zip = f"EncoreStudio-{a.version}-macos-arm64.zip"
        download += (f"\n\n**Download (macOS, Apple Silicon):** "
                     f"`{mac_zip}`\n\n"
                     f"**SHA-256:** `{a.mac_sha256.upper()}`")
        platform = (
            "Built by GitHub Actions from commit "
            f"`{a.commit}` on `main`, after the\n"
            "full test suite passed on Windows, macOS and Linux. Each "
            "zip holds one\n"
            "folder: extract the whole folder and keep it together. On "
            "Windows run\n"
            "`EncoreStudio.exe` from inside it; on a Mac, open "
            "`EncoreStudio.app`.\n"
            "Updating means extracting the new folder; your library "
            "under\n"
            "Documents stays where it is.")
        tools = (
            "FFmpeg and vgmstream-cli are not in the zip. On Windows, "
            "Studio\n"
            "downloads them only when you ask, hash-checked against "
            "its pinned\n"
            "versions. On a Mac, install FFmpeg yourself (and "
            "vgmstream-cli too,\n"
            "if you want it) and choose it in Settings > Tools.")
        gatekeeper = """
## A note for Mac users

The Mac app is not signed with an Apple developer certificate, so
macOS Gatekeeper stops it the first time you open it and says it
cannot be checked for malicious software. That is expected for this
build, not a sign of damage. After that first refused open, open
System Settings, then Privacy & Security, and use the Open Anyway
button for Encore Studio, then choose Open in the dialog. After
that first open it starts normally. On older macOS, right-click
(or Control-click) `EncoreStudio.app`, choose Open, then choose
Open again in the dialog.
"""
    notes = f"""\
{download}

{platform}

{tools}
{gatekeeper}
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
