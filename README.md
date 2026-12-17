<p align="center">
  <img src="src/encore_studio/assets/encore-banner.svg" alt="Encore Studio banner" width="100%">
</p>

<p align="center">
  <img src="src/encore_studio/assets/encore-icon.svg" alt="Encore Studio icon" width="96">
</p>

<h1 align="center">Encore Studio</h1>

<p align="center">
  <b>Desktop companion for JSRF Encore on Switch.</b><br>
  Checks your SD card, manages custom tracks and mixes, and backs up saves before every change.<br>
  <i>Fan-made; no game files included.</i>
</p>

<p align="center">
  <code>Windows first</code> · <code>Python 3.12 + PySide6</code> · <code>offline, no account, no telemetry</code> · <code>MIT code</code>
</p>

---

> **Status: pre-release desk prototype.** The core and the window run, and 153 synthetic tests pass.
> Nothing here has been tested on a real SD card or a console yet, and save backup is still planned
> rather than built. This repo stays private until JSRF Encore ships, then a preview release follows.

## Contents

- [What it is](#what-it-is)
- [What it does today](#what-it-does-today)
- [What it will never do](#what-it-will-never-do)
- [How a change works](#how-a-change-works)
- [Running it from source](#running-it-from-source)
- [Running the tests](#running-the-tests)
- [Project layout](#project-layout)
- [Where things stand](#where-things-stand)
- [Licence](#licence)
- [Credits](#credits)

## What it is

Encore Studio is a mod stager first and a track converter second, made for JSRF Encore players who
would rather not dig through SD card folders by hand. You point it at your card, and it shows you
what it found, what it plans to change, and what it can and cannot prove, in plain language, before
anything is written.

It works only with an Encore install that is already on the card. It does not install or update
Encore, and it never touches, reads or supplies the game itself. You bring your own game and your
own music.

## What it does today

| Area | What Studio does | State |
| --- | --- | --- |
| **Card check** | Finds `switch/jsrf-encore/` from the SD root, `switch/` or the folder itself, checks the release package against its manifest, and shows free space on the card and the PC separately. | Built, synthetic tests |
| **Custom tracks** | Keeps a track library on your PC (under Documents), enables and disables tracks on the card with hash read-back, and counts only valid, listable ADX tracks toward Encore's 64. | Built, synthetic tests |
| **Converter** | Turns your own audio into non-looping ADX through FFmpeg you supply (on PATH, or picked and checked in the app). | Built; looping is gated |
| **Mixes** | A plain-text mix recipe that bundles tracks together. Encore has no in-game playlists yet, so this stays internal. | Prototype, not in v1 |
| **Graffiti** | Checks your own PNG art and keeps it safe in the PC library, ready for later. Writes nothing to the card: Encore cannot import custom graffiti yet. | Prep only |
| **Safety** | Dry-run preview, per-change backups of anything replaced or removed, a journal of every change, and undo that refuses when its checks fail. | Built, synthetic tests |
| **Save backup** | A copy of your saves before every change. | Planned, not built |
| **Access** | An accessible name on every control (608 of 608 checked) and a true Windows high contrast mode. | Built, checked offscreen |

## What it will never do

- Launch the game, inject anything, patch the program or run mod code. It is a stager, not a loader.
- Supply, download, search for, unpack, copy, hash or change your game.
- Edit or restore saves. Track changes stay away from saves, options and the program.
- Phone home. There is no account, no telemetry and no network use.
- Promise more than it checked. "Files match the package they came in" is the strongest thing the
  package check says, never "safe" or "authentic".

## How a change works

```text
 choose a folder        Studio touches nothing until you pick the SD root,
       │                switch/, or switch/jsrf-encore/
       ▼
 checklist              what was found, package check, space on card and PC
       │
       ▼
 dry run                every file it would add, replace or remove, before writing
       │
       ▼
 apply                  backups first, then the change, journalled step by step,
       │                with space and card identity checked again at apply time
       ▼
 undo (if safe)         offered for a recorded change while its checks still pass;
                        it can refuse, and a per-change backup is not a restore point
```

## Running it from source

Studio targets Windows with Python 3.12 and PySide6. Other systems may run it for development, but
only Windows is in scope for v1.

```powershell
py -3.12 -m pip install PySide6
pyw -3.12 EncoreStudio.pyw         # or double-click EncoreStudio.pyw
```

The window starts empty and touches no drive or card until you choose a folder.

For converting tracks, install FFmpeg yourself and either put it on PATH or pick it in Studio, which
checks it before use. FFmpeg is not bundled.

Packaging uses PyInstaller in onedir mode; see [`docs/PACKAGING.md`](docs/PACKAGING.md) and
[`packaging/`](packaging/). Release builds are unsigned, with SHA-256 hashes for players to check.

## Running the tests

The suite builds every fixture synthetically (generated tones and hand-built headers), so it needs
no game data.

```bash
PYTHONPATH=src:tests python3 -m unittest discover -s tests -v
```

- 153 tests. Two Qt-only tests skip without PySide6.
- Tests that need FFmpeg skip when it is missing.
- Some fixtures are POSIX-only and skip on Windows.

## Project layout

```text
encore-studio/
├── EncoreStudio.pyw            double-click launcher
├── src/encore_studio/
│   ├── qt_app.py               the PySide6 window
│   ├── detection.py            finding the Encore folder and the checklist
│   ├── manifest.py             reading the release package manifest
│   ├── library.py              the PC track library
│   ├── mix.py                  mix recipes (internal prototype)
│   ├── adx.py, converter.py    ADX checks and the FFmpeg conversion step
│   ├── graffiti.py             graffiti prep checks
│   ├── transactions.py         dry run, backups, journal, undo
│   ├── archive.py              safe handling of zip archives
│   └── assets/                 icon, banner and bundled fonts
├── tests/                      synthetic test suite
├── packaging/                  PyInstaller spec, build script, version info
└── docs/
    ├── USER-GUIDE.md           player guide and troubleshooting
    ├── V1-SCOPE.md             v1 scope and decision record
    ├── PACKAGING.md            release shape and player download text
    ├── RELEASE-CHECKLIST.md    gates before any release
    ├── NOTICES.md              credits and licence notices
    └── DESK-RECORD.md          the original desk README, kept as a record
```

## Where things stand

Proven so far, all on synthetic data at a desk:

- The core and the window, with 153 tests passing.
- A first PyInstaller onedir build as a packaging proof, not published.
- Windows high contrast, read from the system setting.

Still to prove before a preview release (full list in
[`docs/RELEASE-CHECKLIST.md`](docs/RELEASE-CHECKLIST.md)):

- A real SD card on Windows, with FAT32 and exFAT.
- The console reading what Studio staged.
- A real generated Encore package manifest through Studio's reader.
- Save backup, built and tested against the verified save layout.
- Looping tracks, once a loop-capable encoder is built and tested.

## Licence

- **Code:** MIT. See [`LICENSE`](LICENSE).
- **Icon and banner artwork** (`encore-icon.svg`, `encore-banner.svg`): GPL-3.0, as JSRF Encore's
  own art. Any zip that carries them also carries the GPL-3.0 text.
- **Fonts:** Inter and Sedgwick Ave Display, unmodified, under the SIL Open Font Licence 1.1.

Details and file hashes are in [`docs/NOTICES.md`](docs/NOTICES.md).

## Credits

- Built by Sudo, with design boards and direction by Claude, for Eladerino's JSRF Encore.
- Inter and Sedgwick Ave Display, under OFL-1.1.
- Python, PySide6 and Qt.
- FFmpeg, supplied by the player for audio preparation.

Unofficial fan project, not affiliated with or endorsed by SEGA. No game data is included.
