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
  <code>Windows first</code> · <code>Python 3.12 + PySide6</code> · <code>no account, no telemetry</code> · <code>GPL-3.0-only code</code>
</p>

<p align="center">
  <a href="https://github.com/Eladerino/encore-studio/actions/workflows/tests.yml"><img src="https://github.com/Eladerino/encore-studio/actions/workflows/tests.yml/badge.svg?branch=main" alt="Tests"></a>
  <a href="https://github.com/Eladerino/encore-studio/actions/workflows/release.yml"><img src="https://github.com/Eladerino/encore-studio/actions/workflows/release.yml/badge.svg" alt="Release"></a>
</p>

---

> **Status: pre-release desk prototype.** Every feature Studio promises is built and wired into the
> window, and 231 synthetic tests pass. Nothing here has been tested on a real SD card or a console
> yet, so looping and long joined tracks are labelled untested in the app. This repo stays private
> until JSRF Encore ships, then a preview release follows.

<a name="screens"></a>
<img src="docs/readme/h-screens.svg" alt="Screens" height="44">

<p align="center">
  <img src="docs/screenshots/card.png" alt="The Card page: a checklist of what Studio found on the SD card, with the selected row explained in the help panel" width="100%">
  <br><sub><b>Card.</b> What Studio found on the card, in plain words, before anything is written.</sub>
</p>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/tracks.png" alt="The Tracks page: seven custom tracks on the card, each with its length, size and checks"><br><sub><b>Tracks.</b> Your library on the PC, the copies on the card, and 7 of Encore's 64 places used.</sub></td>
    <td width="50%"><img src="docs/screenshots/graffiti.png" alt="The Mods page: two mod packs on the card, a note on which one wins a shared file, and the graffiti shelves below"><br><sub><b>Mods.</b> Graffiti and song packs, put on the card and taken off behind Review. Shown with made-up packs.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/backups.png" alt="The Backups page: change records, change copies and two save copies with Show buttons"><br><sub><b>Backups.</b> Every change recorded, undo while its checks pass, and a save copy before every card change.</sub></td>
    <td width="50%"><img src="docs/screenshots/tracks-hc.png" alt="The Tracks page in high contrast mode"><br><sub><b>High contrast.</b> The same page with Windows high contrast on.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/convert.png" alt="The Convert page: a song picked, with Loop the song chosen and a loop point field"><br><sub><b>Convert.</b> Your own song to ADX, looping by default, or played once if you choose.</sub></td>
    <td width="50%"><img src="docs/screenshots/join.png" alt="The Join songs page: three songs in playing order, a crossfade and a loop choice"><br><sub><b>Join songs.</b> Several songs crossfaded into one track, up to 30 minutes.</sub></td>
  </tr>
</table>

<sub>Screens taken from the real window on a made-up test card with invented track names. No game files were used.</sub>

## Contents

- [Screens](#screens)
- [What it is](#what-it-is)
- [What it does today](#what-it-does-today)
- [What it will never do](#what-it-will-never-do)
- [How a change works](#how-a-change-works)
- [Running it from source](#running-it-from-source)
- [Tools Studio can download](#tools-studio-can-download)
- [Running the tests](#running-the-tests)
- [Project layout](#project-layout)
- [Where things stand](#where-things-stand)
- [Licence](#licence)
- [Credits](#credits)

<a name="what-it-is"></a>
<img src="docs/readme/h-what.svg" alt="What it is" height="44">

Encore Studio is a mod stager first and a track converter second, made for JSRF Encore players who
would rather not dig through SD card folders by hand. You point it at your card, and it shows you
what it found, what it plans to change, and what it can and cannot prove, in plain language, before
anything is written.

It works only with an Encore install that is already on the card. It does not install or update
Encore, and it never touches, reads or supplies the game itself. You bring your own game and your
own music.

<a name="what-it-does-today"></a>
<img src="docs/readme/h-today.svg" alt="What it does today" height="44">

| Area | What Studio does | State |
| --- | --- | --- |
| **Card check** | Finds `switch/jsrf-encore/` from the SD root, `switch/` or the folder itself, checks the release package against its manifest, and shows free space on the card and the PC separately. | Built, synthetic tests |
| **Custom tracks** | Keeps a track library on your PC (under Documents), enables and disables tracks on the card with hash read-back, and counts only valid, listable ADX tracks toward Encore's 64. | Built, synthetic tests |
| **Converter** | Turns your own audio into ADX through FFmpeg (on PATH, picked and checked in the app, or the pinned copy Studio downloads for you). Loops by default: Studio writes the loop points into the ADX header itself, from any point you pick back to the end. Play once is a labelled choice. When vgmstream-cli is available, every looped conversion is read back by it and refused if the loop points differ. | Built, synthetic tests; looping not yet played on a Switch |
| **Join songs** | Crossfades 2 to 40 of your songs (or ADX tracks) into one looping or play-once track, up to 30 minutes, shown as one entry in Encore's menu. | Built, synthetic tests; long tracks not yet played on a Switch |
| **Mods** | Builds mod packs on your PC: turns a PNG into the game's graffiti format for a stock slot you pick, or converts your song, looping or played once, to play in place of a stock song. Puts a pack on the card's `mods` folder and takes it off again behind Review, with backups and undo. Stock names come from your game folder by name and size only; Studio never opens or copies game files, and refuses a graffiti slot whose stock file size disagrees with the documented canvas. | Built, synthetic tests; needs the Encore build with mod support, not yet played on a Switch |
| **Character stats** | Changes the numbers behind each character: stamina, cans, speeds, jump time, turning, what each kind of hit takes, and the finer ones for slopes, the air, half-pipes and walls. Writes changed copies of the character files into a pack on your PC; the game folder is only read. Ported from JSRF Blackbook. | Built, synthetic tests; needs an Encore build that lets packs change characters, not yet tried in the game |
| **Graffiti shelves** | Checks your own PNG art and keeps it safe in the PC library, ready to make into graffiti. | Built, synthetic tests |
| **Safety** | Dry-run preview, per-change backups of anything replaced or removed, a journal of every change, and undo that refuses when its checks fail. | Built, synthetic tests |
| **Save backup** | Copies your saves (`game/UDATA`) and Encore's settings file to the PC before every change to the card and before every undo, reads every file back, and stops the change if the copy fails. A Copy my saves now button too. Putting a copy back is a few steps by hand, written out on the Backups page. | Built, synthetic tests |
| **Access** | An accessible name on every control, checked offscreen on every page, and a true Windows high contrast mode. | Built, checked offscreen |

<a name="what-it-will-never-do"></a>
<img src="docs/readme/h-never.svg" alt="What it will never do" height="44">

- Launch the game, inject anything, patch the program or run mod code. It is a stager, not a loader.
- Supply, download, search for, unpack or change your game. It lists your game's files by name and
  size. Only Character stats opens any, when you open that page: it reads your own character files and
  puts changed copies in a pack for you. Those copies are still your game's files, so keep them.
- Write to your saves. It reads them to copy them to your PC, and never writes them back to the card;
  putting a copy back is yours to do by hand. Track changes stay away from options and the program.
- Phone home. There is no account and no telemetry. The only network use is downloading the two
  free tools in [Tools Studio can download](#tools-studio-can-download), only when you ask.
- Promise more than it checked. "Files match the package they came in" is the strongest thing the
  package check says, never "safe" or "authentic".

<a name="how-a-change-works"></a>
<img src="docs/readme/h-how.svg" alt="How a change works" height="44">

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

<a name="running-it-from-source"></a>
<img src="docs/readme/h-run.svg" alt="Running it from source" height="44">

Studio targets Windows with Python 3.12 and PySide6. Other systems may run it for development, but
only Windows is in scope for v1.

```powershell
py -3.12 -m pip install PySide6
pyw -3.12 EncoreStudio.pyw         # or double-click EncoreStudio.pyw
```

The window starts empty and touches no drive or card until you choose a folder.

For converting tracks, Studio needs FFmpeg: put one on PATH, pick one in Studio (which checks it
before use), or let Studio download the pinned copy for you, as the next section describes. FFmpeg
is not bundled.

Packaging uses PyInstaller in onedir mode; see [`docs/PACKAGING.md`](docs/PACKAGING.md) and
[`packaging/`](packaging/). Release builds are unsigned, with SHA-256 hashes for players to check.

<a name="tools-studio-can-download"></a>
<img src="docs/readme/h-run.svg" alt="Tools Studio can download" height="44">

Studio uses two free tools and bundles neither of them:

| Tool | What it does in Studio | Pinned copy Studio can download |
| --- | --- | --- |
| **FFmpeg** | Converts your songs to ADX (Convert). | `n8.1.4-43-gfc652537fd`, static win64 LGPL build of the 8.1 branch, from the BtbN/FFmpeg-Builds release `autobuild-2026-12-18-12-47` (the Windows builds ffmpeg.org's download page links to). Licence: GNU Lesser General Public License, version 3, as the build's own `LICENSE.txt` states it. |
| **vgmstream-cli** | Reads every looped track back after conversion and checks the loop points Studio wrote; a mismatch refuses the file. | `r2168`, from the vgmstream/vgmstream release `r2168`. Licence: the permissive licence stated in the release's own `COPYING` file. |

At first launch Studio offers to download the ones it cannot find, and **Settings > Tools** (under
About & Help) can download, replace or remove them at any time. Studio downloads a tool only when
you press the button: never automatically, never in the background, and Studio does not need the
network to start. Each download comes from the project's own release, its size and SHA-256 are
checked against the pin shipped in Studio before the zip is opened, and the tool is started once
to prove it runs before Studio keeps it. Downloads land in Studio's own folder in your user folder
(`%LOCALAPPDATA%\Encore Studio\tools`); nothing is installed system-wide, and each tool's licence
file is kept beside it there. Studio fetches the tools on request for your own use; it does not
bundle or redistribute either of them. Your own copies work too: a file you pick, or one on PATH,
is found before Studio's downloaded copy is used.

<a name="running-the-tests"></a>
<img src="docs/readme/h-tests.svg" alt="Running the tests" height="44">

The suite builds every fixture synthetically (generated tones and hand-built headers), so it needs
no game data.

```bash
PYTHONPATH=src:tests python3 -m unittest discover -s tests -v
```

- 231 tests. Two Qt-only tests skip without PySide6.
- Tests that need FFmpeg skip when it is missing.
- Some fixtures are POSIX-only and skip on Windows.

GitHub Actions runs the whole suite on every push and pull request
([`tests.yml`](.github/workflows/tests.yml)), on Linux, macOS and Windows. Linux and macOS run
all 231 with FFmpeg and PySide6 installed; Windows uses Studio's own pinned FFmpeg, and the
POSIX-only fixtures skip there. Each run's summary lists what skipped and why.

### Making a release

Releases are built by [`release.yml`](.github/workflows/release.yml) from `main`. In the
Actions tab, pick **Release**, then **Run workflow** on `main`, type the version (for example
`0.1.0`), and choose:

- **publish** off (the default): a dry run. The tests run, the Windows zip is built, smoke-run
  and hashed, and kept as a workflow artifact for 14 days. Nothing is published.
- **publish** on: the same, then a GitHub release tagged `v0.1.0` on that commit, with the zip,
  its `.sha256` file, and release notes holding the hash and the player text from
  [`docs/PACKAGING.md`](docs/PACKAGING.md). The published zip is downloaded back and checked.
  **prerelease** (on by default) marks it as a pre-release.

A failing test stops the release before anything is built. The zip never holds FFmpeg,
vgmstream or game data. [`docs/RELEASE-CHECKLIST.md`](docs/RELEASE-CHECKLIST.md) still decides
when a public release is ready; the workflow does the build, not that call.

<a name="project-layout"></a>
<img src="docs/readme/h-layout.svg" alt="Project layout" height="44">

```text
encore-studio/
├── EncoreStudio.pyw            double-click launcher
├── src/encore_studio/
│   ├── qt_app.py               the PySide6 window
│   ├── detection.py            finding the Encore folder and the checklist
│   ├── manifest.py             reading the release package manifest
│   ├── library.py              the PC track library
│   ├── mix.py                  mix recipes (internal prototype, not in the window)
│   ├── adx.py                  ADX checks, reading and writing loop points
│   ├── converter.py            FFmpeg conversion, looping and joined tracks
│   ├── tools.py                the FFmpeg and vgmstream registry, probes and pinned downloads
│   ├── settings.py             per-user settings file (tool picks, installed copies)
│   ├── tool_pins.json          the pinned tool downloads (asset, size, SHA-256)
│   ├── saves.py                save copies to the PC before every change
│   ├── graffiti.py             graffiti shelf checks
│   ├── mods.py                 mod packs: graffiti and song packs, put on and off the card
│   ├── gamefiles.py            reading one of your game's files, and changed copies in a pack
│   ├── stats.py                character stats (ported from JSRF Blackbook)
│   ├── transactions.py         dry run, backups, journal, undo
│   ├── archive.py              safe handling of zip archives
│   └── assets/                 icon, banner and bundled fonts
├── tests/                      synthetic test suite
├── packaging/                  PyInstaller spec, build script, icon, licence and pin scripts
├── .github/workflows/          tests on every push and pull request; the release build
└── docs/
    ├── USER-GUIDE.md           player guide and troubleshooting
    ├── V1-SCOPE.md             v1 scope and decision record
    ├── PACKAGING.md            release shape and player download text
    ├── RELEASE-CHECKLIST.md    gates before any release
    ├── NOTICES.md              credits and licence notices
    └── DESK-RECORD.md          the original desk README, kept as a record
```

<a name="where-things-stand"></a>
<img src="docs/readme/h-stand.svg" alt="Where things stand" height="44">

Proven so far, all on synthetic data at a desk:

- The core and the window, with 231 tests passing.
- A first PyInstaller onedir build as a packaging proof, not published.
- Windows high contrast, read from the system setting.

Still to prove before a preview release (full list in
[`docs/RELEASE-CHECKLIST.md`](docs/RELEASE-CHECKLIST.md)):

- A real SD card on Windows, with FAT32 and exFAT.
- The console reading what Studio staged.
- A real generated Encore package manifest through Studio's reader.
- A real save copy and put-back on the console, with Encore's save folder.
- Looping tracks and long joined tracks, played in Encore on a Switch.

<a name="licence"></a>
<img src="docs/readme/h-licence.svg" alt="Licence" height="44">

- **Code:** GPL-3.0-only (GNU General Public License, version 3 only). See [`LICENSE`](LICENSE).
- **Icon and banner artwork** (`encore-icon.svg`, `encore-banner.svg`): GPL-3.0, as JSRF Encore's
  own art, the same licence as the code.
- **Fonts:** Inter and Sedgwick Ave Display, unmodified, under the SIL Open Font Licence 1.1.

Details and file hashes are in [`docs/NOTICES.md`](docs/NOTICES.md).

<a name="credits"></a>
<img src="docs/readme/h-credits.svg" alt="Credits" height="44">

- Built by Sudo, with design boards and direction by Claude, for Eladerino's JSRF Encore.
- Inter and Sedgwick Ave Display, under OFL-1.1.
- Python, PySide6 and Qt.
- FFmpeg, supplied by the player for audio preparation.
- Mod packs follow file formats and paths that the JSRF modding community worked out: neodoso's JSRF graffiti and texture tools (GPL-3.0) for the graffiti texture and preview layout and slot names, and chrisderwahre's JSRF music work (MIT) for where stock songs live. Studio's code is written fresh and copies no code from either.
- **Character stats is ported from [JSRF Blackbook](https://github.com/Miggas/JSRF-Blackbook) by Miggas** (MIT): what each number means, its units and limits, and how it's found in the file. Blackbook does far more, on its own, for JSRF Rewired.

Unofficial fan project, not affiliated with or endorsed by SEGA. No game data is included.
