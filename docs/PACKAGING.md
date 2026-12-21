# Encore Studio packaging and release shape

Status: pre-release desk record, Dec 17, 2026, refreshed Dec 18, 2026
(Sudo, Row 30). Nothing has been published or uploaded, and no release
build exists. Studio's source now lives in the private repo
`Eladerino/encore-studio`: `main` at 56916a4, with the Dec 18 review
fixes on branch `features-wired-fixes` at 06b6673, not merged. A release
build is made from `main` only, and only after Brandon's merge yes, so
the branch state is part of the packaging record until then. First PyInstaller run, Dec 17, 2026, on
the PC (PyInstaller 6.11.1, Python 3.12): the onedir spec built into a
test folder, `EncoreStudio.exe` SHA-256
`371AA69C7DDD47DE4474479028C96E9691E92C8DD11CA2BAFD27B523CF0F421F`
(rebuilt after the finish-pass review fixes; an earlier same-day build
is superseded), folder 116,130,781 bytes, packaged exe alive 6 seconds
under the offscreen platform in a smoke run. The build had no `.ico` and no
`version_info.txt` (the spec warns for both): a packaging proof only,
not a release build, and no zip was made or offered.
This file fixes the shape a v1 release must take and the checks that gate
it. It does not promise a date. The gate list itself lives in
`docs/RELEASE-CHECKLIST.md`.

## Built by GitHub Actions (Dec 21, 2026)

Release zips are built by `.github/workflows/release.yml`, started by
hand from `main` (see the README, "Making a release"). It runs the whole
test suite on Linux, macOS and Windows first (`tests.yml`, the same workflow
that runs on every push and pull request), then on a Windows runner:

- installs the pinned build tools from `packaging/requirements-build.txt`
  (Python 3.12, PySide6 6.8.1, PyInstaller 6.11.1)
- renders `packaging/encore-studio.ico` from the icon SVG
  (`packaging/make_icon.py`) and records what was installed in
  `packaging/build-pins.txt` (`packaging/write_build_pins.py`)
- runs `packaging/build-windows.ps1 -Mode Release`, which now copies
  the Python, PySide6/Qt (LGPL-3.0) and PyInstaller bootloader licence
  texts into `licences/` with `packaging/collect_licences.py`
- checks the folder holds no FFmpeg, vgmstream or game files and does
  hold every licence text, starts the built `EncoreStudio.exe` under
  Qt's offscreen platform for 15 seconds, and hashes the zip
- with publish on, creates the `v<version>` tag and release, attaches
  the zip and its `.sha256`, writes the release notes from the player
  text below, and downloads the zip back to check the hash

A dry run (publish off) keeps the zip, hash, inventory and pins as a
workflow artifact. The human gates in `docs/RELEASE-CHECKLIST.md`
(hardware flights, the owner's go, the fresh-machine run) are not
automated and still decide when a public release is ready.

## The shape

- Windows first, Python plus PySide6, UI-free tested core.
- One onedir zip. The zip holds one folder with the executable and its
  libraries beside it, plus `LICENSE`, the notices, and the full licence
  texts for everything bundled. The player extracts the whole folder, keeps
  it together, and runs the executable from inside it. No installer is
  claimed for v1.
- Onedir, not one-file. Faster start, fewer scanner false positives, and no
  self-extracting shape.
- No packing, no obfuscation, no executable compressors, and nothing else
  that hides what is inside the folder from a scanner or a curious player.
- Unsigned in v1. No paid code signing initially. The honest cost of that is
  a Windows SmartScreen warning, handled below with a hash check rather than
  with advice to turn protection off.
- A SHA-256 hash of the zip published beside every release, on the official
  release page next to the download. Not only inside the zip: a hash inside
  the file it describes proves nothing, because whoever changed the zip could
  change the hash in it too.
- The PC library lives under Documents, separate from the extracted app
  folder, so replacing the app folder is not a way to lose a library. The
  core puts it at Documents/Encore Studio by default, with redirected
  Documents handled in code; real Windows and synced Documents folders are
  unproven.
- No account, no telemetry, and no network use in v1. The tool does not
  download itself, its dependencies, mods, or game data.

## Test state at packaging time

The build script runs the synthetic test suite before building, and a
release build records the count from the machine that built it. Current
counts, with provenance kept separate: Sudo's executed run on `main`
(56916a4) was 167 ran, 119 passed, 48 environment skips (FFmpeg and
PySide6 absent), 0 failures. Claude reports 169 tests with 2 skips on
`features-wired-fixes` (06b6673); Sudo has verified that branch only
statically (a count finds 171 `def test` methods in its tree) and has
not run its suite. The Dec 17 finish-pass suite on the pre-repo tree
was 153 green on both the VM and the PC. No count here is a claim about
a real card or a Switch.

## Prepared, not run

In `packaging/`, prepared Dec 17, 2026:

- `EncoreStudio.spec`: PyInstaller onedir spec. No console window, no UPX,
  the Qt window only (the older Tkinter prototype is excluded, so a build
  that needs it fails loudly), and the whole
  `src/encore_studio/assets/` tree as data at `encore_studio/assets`,
  fonts and OFL licence texts included. That is where `qt_app.py` looks
  (`Path(__file__).parent / "assets"`). Whether that path resolves the same
  way inside the pinned PyInstaller version is unproven until an extracted
  build is actually run and the fonts and artwork are seen loading.
- `encore_studio_entry.py`: frozen-app entry point importing the PySide6
  window directly, so a packaged build never depends on how a source
  checkout routes `__main__`.
- `make_version_info.py`: generates the Windows version-info file for an
  exact version and refuses placeholders. Version info describes the
  executable honestly in file properties. It is not code signing and does
  not identify a publisher to SmartScreen.
- `build-windows.ps1`: documented build script, never yet run anywhere. It
  downloads and installs nothing, stops if Python, PySide6 or PyInstaller
  are missing, runs the synthetic core tests first, builds onedir, copies
  `LICENSE`, the notices, the user guide and the font licence texts beside
  the executable, writes a hashed inventory of the folder, zips the one
  folder, and prints the zip SHA-256. Test mode prints the unresolved
  gates; Release mode refuses the ones a script can check. The Python,
  PySide6 and Qt licence texts are a named TODO in the script until the
  first real build shows the exact folder, and a zip built with that TODO
  still open is not a release.
- `build-pins.example.txt`: the pin sheet, below.

Icon: there is no `.ico`. The project has `assets/encore-icon.svg` only,
PyInstaller on Windows needs a `.ico`, and generating one waits on the
artwork licence gate below. The spec uses `packaging/encore-studio.ico` if
it exists at build time and otherwise warns and falls back to the default,
which is fine for a desk test and not acceptable for a release.

## Zip layout

One zip, one folder inside it, kept together:

```
EncoreStudio-<version>-windows.zip
  EncoreStudio/
    EncoreStudio.exe
    LICENSE
    NOTICES.md
    USER-GUIDE.md
    licences/
      Inter-OFL.txt
      SedgwickAveDisplay-OFL.txt
      <Python, PySide6 and Qt licence texts, from the pinned build>
    <PyInstaller runtime: _internal/ in current PyInstaller, flat in
     older versions; the pinned version decides, and this file gets
     corrected to match the folder that was actually zipped>
      encore_studio/assets/
        encore-icon.svg
        encore-banner.svg
        fonts/  (the three font files and both OFL texts)
```

Nothing else rides along: no FFmpeg (the supply decision settled on the
player's own, so none is bundled), no separate looping encoder (the core
writes its own loop header; nothing to bundle), no game data, no saves, no test fixtures, no checkpoints, no board
files, no local paths beyond what the tool itself shows. The hashed
inventory the build script writes is how that gets checked, file by file,
against the folder that was actually zipped.

Updating means extracting the new folder and running from it. The Documents
library stays where it is. There is no updater in v1, for Studio or for
Encore; manual Encore update is instructions in About only.

## What must be pinned at build

`packaging/build-pins.example.txt` is the sheet; a release build fills
every line from the environment that actually builds it. In short:

- Python: exact version and build, 64-bit. Desk reference only, Dec 17,
  2026: the window ran under Python 3.12.5 on Windows, the core tests
  under 3.12.3 on Linux.
- PySide6: exact version and which wheels, each versioned. Desk reference
  only: 6.8.1 ran the window. A version that happened to be installed is
  not a pin until somebody chooses it and writes down why.
- Qt: the version inside that PySide6, and every component and plugin
  actually in the onedir folder. The window imports QtCore, QtGui, QtSvg
  and QtWidgets; the folder may hold more, and the folder is what gets
  inventoried and licensed.
- PyInstaller: exact version plus hooks contrib, and whether the runtime
  lands in `_internal` or flat. Check the spec against that version before
  trusting it.
- FFmpeg: supply shape SETTLED Dec 17, 2026 for v1: Studio bundles
  nothing and downloads nothing. It uses `ffmpeg` on PATH, or a file the
  player picks in the app (the pick is validated by running its
  `-version` and is never kept when validation fails). A search of the
  build PC on Dec 17, 2026 found no FFmpeg in PATH, WinGet, Scoop,
  Chocolatey or the usual install folders, so on that machine Convert
  honestly shows its no-FFmpeg state until the player supplies one. A
  pinned LGPL build shipped as a separate replaceable executable stays a
  possible later shape, with the obligations in `docs/NOTICES.md`.
  Replaced Dec 19, 2026: the download shape landed instead. Studio can
  fetch the pinned FFmpeg and vgmstream-cli on the player's own yes,
  into Studio's own per-user tools folder, hash-checked against the
  pins in `src/encore_studio/tool_pins.json`. Still nothing bundled.
  See `docs/NOTICES.md`, section "Tool downloads".
- Looping encoder: nothing extra to bundle. On the features branches
  Studio writes the ADX loop header itself in the core, so no encoder
  binary rides along; the loop feature itself stays gated for release
  claims until the independent readback and Switch playback in
  `docs/V1-SCOPE.md` exist. See `docs/NOTICES.md`.
- Fonts: pinned by hash already, in `docs/NOTICES.md`.
- Windows: build machine version, and the oldest Windows the release claims
  to run on, tested rather than assumed.
- The exact Studio commit. Studio has its own repo now (see the status
  line at the top); the pin is the `main` commit the release is built
  from, written into the pin sheet at build time.

## Artwork licence gate

`assets/encore-icon.svg` and `assets/encore-banner.svg` were copied from
the design board project for local use. The boundary is now written, in
`docs/NOTICES.md`: provenance cleared at the source (the Encore project's
own branding drawings, made in the Encore repo, OFL-lettered), Studio's
copies hash-verified byte-identical. Since Dec 20, 2026 Studio's code is
GPL-3.0-only (the owner's Dec 17 call), the same licence family as the
artwork, so there is no licence split and the `LICENSE` text covers both.
The licence gate on the artwork is closed; any `.ico` made from the icon is
GPL-3.0 artwork on the same terms. A desk test build is still a desk test
until the other release gates pass.

## Verifying the download, for players

Encore Studio v1 is unsigned, so Windows cannot vouch for who made it. The
SHA-256 hash on the official release page is how a player checks that the zip
on their PC is byte for byte the zip that was published. It proves the file
matches the published hash. It does not, by itself, prove a file is safe, and
it is only as trustworthy as the page the hash came from. That is why the
source matters as much as the hash.

Check the hash before extracting or running anything:

1. Download the zip only from the official release page. Not from a mirror, a
   re-upload, a chat message, or a video description.
2. On that same release page, find the SHA-256 published beside the download
   and keep it in view.
3. Open PowerShell and run this, replacing the file name with the exact name
   of the downloaded zip and the path with where it actually is:

   ```powershell
   Get-FileHash -LiteralPath ".\THE-DOWNLOADED-FILE.zip" -Algorithm SHA256
   ```

4. Compare the `Hash` value PowerShell prints with the published SHA-256.
   Every character must match. Upper case versus lower case does not matter.
   One different character means it is a different file.
5. If the hash does not match, or the zip came from anywhere other than the
   official release page, stop. Do not extract it and do not run it. Get a
   fresh copy from the official release page and check that one. If a fresh
   official copy still does not match, report the file name, the hash
   PowerShell printed, and where it came from, and wait.

## The SmartScreen warning, for players

Because v1 is unsigned, Windows SmartScreen will likely show a blue "Windows
protected your PC" screen the first time the executable runs. That screen
means Windows does not recognise the publisher. It is expected for an unsigned
tool, and it is also exactly what a tampered copy would show, which is why the
hash check comes first and is not optional.

Never disable SmartScreen. Never disable antivirus. Never add a security
exclusion for Encore Studio. No step in this walkthrough asks for any of that,
and any copy of these instructions that does is not ours.

Only proceed past the warning when both of these are true:

- The zip came from the official release page.
- The SHA-256 check above matched the published hash exactly.

If both are true:

1. On the "Windows protected your PC" screen, choose "More info".
2. Check that the app name shown is the Encore Studio executable from the
   folder just extracted. If it names something else, stop.
3. Choose "Run anyway".

Button wording can vary a little between Windows versions. If there is no
"Run anyway" option, if antivirus quarantines the file, or if anything about
the warning names a specific threat rather than an unrecognised publisher,
stop there. Do not turn protection off to get past it. Report the file name,
the SHA-256 PowerShell printed, the official release it came from, and the
exact warning text, and wait for an answer. A false positive is ours to sort
out with the scanner vendor, not the player's to work around.

## Two different hashes, kept separate

The Encore release carries a generated, build-side package manifest. That
manifest is Encore-side: it lists the Encore package entries so Studio can
check that files on a card match the package they came in. It is integrity,
not authenticity, it changes no NRO, and it says nothing at all about the
Studio zip.

The Studio zip has its own SHA-256, published beside the Studio release as
described above. Neither hash does the other's job, and no wording in the
tool or the release notes may blur them into "verified safe".

## Exact player text for the release notes

Copy this into the release notes as written, filling only the file name and
the hash. Do not soften it, do not add a shortcut past it, and check the
button wording against a real Windows machine at release time, because
wording can vary between Windows versions.

> Encore Studio is unsigned. That means Windows cannot vouch for who made
> it, and the first time you run it Windows SmartScreen will likely show a
> blue screen that says "Windows protected your PC" and names the publisher
> as unknown. That is expected for an unsigned fan tool. It is also exactly
> what a tampered copy would show, so check the file first.
>
> 1. Download `EncoreStudio-<version>-windows.zip` only from this release
>    page. Not from a mirror, a re-upload, a chat message, or a video
>    description.
> 2. Open PowerShell and run:
>    `Get-FileHash -LiteralPath ".\EncoreStudio-<version>-windows.zip" -Algorithm SHA256`
> 3. Compare the `Hash` it prints with the SHA-256 published on this page:
>    `<SHA-256>`. Every character must match. Upper case versus lower case
>    does not matter. One different character means it is a different file:
>    do not extract it, do not run it, and get a fresh copy from this page.
> 4. If the hash matches, extract the whole folder, keep it together, and
>    run `EncoreStudio.exe` from inside it.
> 5. On the "Windows protected your PC" screen, choose "More info", check
>    that the app named is `EncoreStudio.exe`, then choose "Run anyway".
>
> Never disable SmartScreen. Never disable your antivirus. Never add a
> security exclusion for Encore Studio. Nothing in these instructions asks
> you to, and any version of them that does is not ours. If there is no "Run
> anyway" option, if your antivirus quarantines the file, or if the warning
> names a specific threat rather than an unrecognised publisher, stop there
> and report the file name, the hash PowerShell printed, and the exact
> warning text. A false positive is ours to sort out with the scanner
> vendor, not yours to work around.
>
> The hash proves the zip matches the one published on this page. It does
> not by itself prove a file is safe, and it is only as trustworthy as the
> page it came from. That is why the source matters as much as the hash.

## Release checklist

Moved to `docs/RELEASE-CHECKLIST.md`, Dec 17, 2026, so there is one gate
list and not two drifting copies. Every line there must be true before a
public build, including the zip, licence and SmartScreen lines this file
used to carry.
