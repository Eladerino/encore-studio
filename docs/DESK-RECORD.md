# Encore Studio

A friendly mod stager and sound converter for JSRF Encore. Mod stager first,
converter second, never technically a loader: it does not launch the game,
inject anything, patch the program, or run mod code.

Status, Dec 17, 2026: desk prototype, synthetic data only, not console
tested, not a public build. No repo, push or publication now. The v1 cuts below
are enacted in the UI-free core, synthetic tests only (104 tests OK Dec 17).
A PySide6 window built from Claude's boards now exists and was capture-checked
offscreen on a synthetic fixture and launched once on a real desktop with no
card chosen. That is a window, not a release: no packaged build exists, no
PyInstaller run has ever happened, and real Windows scaling, FAT32 and exFAT,
a real card, the console, and looping are all unproven. Core and window work
is still in progress, so this file claims only what was verified when it was
written.

## Confirmed Dec 17, 2026

The user directly confirmed seven calls at 08:47 NST:

1. A generated build-side package manifest in the Encore release, with no
   NRO change for that manifest generation. Manual update was separately cut
   Dec 17 to instructions in About only, with no updater (below). The generator
   is on the JSRF `build.sh` side; Studio is only
   the consumer; the core consumer is built and synthetic-tested, not yet
   tested against a real generated manifest. The contract is exact as of
   Dec 17: `switch/jsrf-encore/package-manifest.json`, `format`
   `jsrf-encore-package-manifest`, `format_version` 1, an explicit
   `version`, a `note`, and `entries` sorted by zip path, each with `path`,
   `role`, `type`, `size`, and `sha256`. Roles are `nro`, `options`,
   `readme`, `license`, `notice`, `licenses`, `game-dir`, and `manifest`;
   the manifest self-entry and the empty `game/` directory entry have null
   size and hash. The current dry test has 17 entries, but Studio never
   hard-codes the count. Integrity only: "files match the package they came
   in", never verified safe or authentic, and the player's own game is
   never read or hashed. Exact package approval and the freeze SHA remain
   JSRF-side and user matters, not blockers for the Studio consumer.
2. MIT. See `LICENSE`.
3. Unsigned v1 plus SHA-256. See `docs/PACKAGING.md`. Never disable SmartScreen or antivirus for this tool.
4. Its own repo after Encore ships. The outward step still needs the user's
   go at the time. The local JSRF branch holding this prototype is
   preservation only and unpushed.
5. Python plus PySide6, with a UI-free tested core. The PySide6 window was
   built Dec 17, 2026 from Claude's boards, fonts bundled under OFL-1.1;
   see below.
6. A PC library under Documents, not on the card. Enabling and disabling are
   cross-volume copies with hash read-back, which is a written tier, not proof
   against cache, device, or pulled-card loss; the card is the truth and library
   state is checked for drift; a second computer without the library sees card tracks
   as unmanaged; PC and card space are checked separately.
7. Graffiti prep-only in v1, bluntly labelled; Studio does not target
   originals for writing.

Earlier desk records proposed a card library and a licence consistent with
the GPL-3.0 JSRF project and left repo and manifest open. That history is
superseded as current direction, not erased.

V1 cuts and gates accepted Dec 17, 2026 at 10:01 NST, settled for v1 and not
decisions still owed: manual update is instructions in About only, with no
updater and no release-file writes; save restore, presets, loudness control,
graffiti pack import, and the holding folder are out of v1; the labelled
one-image unpack warning is kept, without an invented space figure and never
as Studio unpacking a game; Studio works with an existing Encore folder only,
with bounded missing-folder repair inside it and no fresh install, NRO, or game
creation; and joined tracks are gated until hardware proves a real length
bound, with no invented limit. Individual graffiti prep remains. Save backup
is planned only and unbuilt, and restore is cut.

Unresolved and not enacted (detail in `docs/V1-SCOPE.md`): joined-track layout
if its gate is met; the user's own FFmpeg versus pinned packaging; whole-file
loop only versus sample loop points; whether repair should ever cover more than the current custom_tracks only, and
any stated unpack space; the artwork GPL/MIT boundary; and the Backups
screen, which exists but is thin because the core has no history list.

## What is here

- `docs/V1-SCOPE.md`: tightened v1 scope, honest gating, the seven confirmed
  calls, the Dec 17 v1 cuts and gates, the unresolved list, and the gates
  before any headline claim.
- `LICENSE`, `docs/PACKAGING.md`, `docs/NOTICES.md`,
  `docs/RELEASE-CHECKLIST.md`, and `docs/USER-GUIDE.md`: MIT licence,
  packaging shape with the exact unsigned-download player text, credits and
  licence obligations, the one gate list, and a pre-release guide written
  from verified behaviour only.
- `packaging/`: PyInstaller onedir spec, frozen-app entry point, version-info
  generator, documented Windows build script, and the build pin sheet.
  Prepared, never run: PyInstaller was absent from the machine they were
  prepared on and nothing was downloaded or installed. There is no `.ico`
  yet, the artwork GPL/MIT boundary is gated, and FFmpeg supply is unresolved.
- `src/encore_studio/qt_app.py`: the PySide6 window, built from Claude's
  23 boards and adjusted only for the accepted cuts, gates and unbuilt core,
  deviations named in the project records. It starts empty and touches no drive
  or card until a folder is chosen. Inter and Sedgwick Ave Display are bundled
  in `src/encore_studio/assets/fonts/` with their OFL-1.1 texts, pinned by
  hash in `docs/NOTICES.md`. The icon and banner SVGs beside them are
  local-use only until the artwork licence gate closes. Screens are thinner
  than their boards where the core has nothing honest to show, Backups most
  of all, and no drive scan, save backup, eject, Checked tier, history list,
  joined tracks, or progress percentages are faked. The older Tkinter
  prototype is rejected and excluded from the packaging spec.
- `src/encore_studio/`: UI-free Python core, standard library only. Folder
  detection and checklist, own-game check, strict ADX verification, dry-run
  plans, per-change backups, transaction journal, undo that does not target
  saves and can refuse when checks fail,
  archive safety, converter boundary, mix manifest, and graffiti prep checks.
- `tests/`: synthetic test suite. Run it with:

  `PYTHONPATH=src:tests python3 -m unittest discover -s tests -v`

- `ui/`: board renders, the older rendered layout prototype, and offscreen
  captures of the real Qt window on a synthetic fixture. The older captures
  still show card-library copy and paths and are stale. The boards were not
  redrawn and may still show cut or gated features, older safety copy, or
  provisional behaviour; the window, not the board, is the current behaviour,
  and neither is hardware proof.
- `checkpoints/`: lane reports and complete test output.

## Honest limits

Custom tracks are real in Encore today. Individual graffiti is prep only until
the editor census and Encore import land, and pack import is out of v1.
Loose-file mods do not exist yet. FFmpeg cannot write looping ADX, so looping
stays gated until a VGAudioCli or radx stage is built and tested. A non-looping
track plays once, then silence. Joined tracks are gated until hardware proves
a real length bound, loudness control is out of v1, and console behaviour is
not proven.

Transaction safety fixes named in `docs/V1-SCOPE.md` are core requirements and
design. Any that land have at most synthetic, desk-only proof until tested
further. Windows, FAT32 and exFAT, OneDrive and other synced or network
libraries, pulled cards, power loss, and device caches are unproven. There is
no full restore point, no one-click undo guarantee, and no built save backup
before every change. Only valid, listable ADX tracks count toward Encore's 64;
non-ADX and invalid ADX files take no slot, and past 64 the survivors follow
arbitrary FAT directory order, not the alphabetically first 64.

Windows first, offline, no account, no telemetry. Players supply their own
game and their own music. Unofficial fan project, no game data.

Credits: Claude for the 23-board Encore Studio canvas and the Encore Graffiti
and B-side/Deck design direction, with ideas the boards credit to Duet; Inter
and Sedgwick Ave Display, bundled under OFL-1.1; Python, PySide6 and Qt;
FFmpeg for audio preparation; VGAudio by Alex Barney and radx by OnVar (Isaac
Lozano), the loop-capable encoder candidates, neither bundled. Full notices in
`docs/NOTICES.md`.
