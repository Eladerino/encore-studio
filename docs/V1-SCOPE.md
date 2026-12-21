# Encore Studio v1 scope and decision record

> **Docs refresh, Dec 18, 2026 (Sudo, Row 30).** This document now reads
> against the repo as it stands today. Studio has its own private repo,
> `Eladerino/encore-studio`, created by Claude and filled from the tree
> Brandon approved sending on Dec 17, 2026 at 19:17 NST. `main` is at
> 56916a4 ("Wire every promised feature"). The review verdicts of Dec 18
> (sheet row 46) are enacted on branch `features-wired-fixes` at 06b6673,
> which is NOT on main and merges only on Brandon's yes: the save set is
> corrected (see section 6), recovery takes a save copy first, looping is
> back behind its gate with play-once the default, and Join songs is
> switched off in the app. Test counts keep their provenance separate:
> the last suite run Sudo executed was on 56916a4 (167 ran, 119 passed,
> 48 environment skips for missing FFmpeg and PySide6, 0 failures);
> Claude reports 169 tests with 2 skips on 06b6673, not yet run by Sudo
> (a static count finds 171 `def test` methods in that tree; discovery
> and skip accounting are Claude's to confirm). Nothing on either branch
> has been played on a Switch: looping and joined tracks remain unproven
> on hardware, and the console flights in "Release gates" still stand.
> The Dec 17 record below is kept as decided, with the sections the
> refresh touches rewritten in place and marked.

> **Dec 20, 2026 licence correction.** Call (2) below reads "MIT", but the
> owner's Dec 17 pick for Studio was GPL-3.0-only. The repo now matches
> that pick: `LICENSE` is the GPL-3.0 text and the README, notices and
> version info say GPL-3.0-only.

Desk record, Dec 17, 2026, reconciled Dec 17 after the user directly
confirmed seven calls at 08:47 NST: (1) a generated build-side package
manifest in the Encore release, with no NRO change for that manifest
generation and the JSRF chat owning the generator; (2) MIT; (3) unsigned v1
plus SHA-256; (4) its own repo after Encore ships, with the outward step
still needing the user's go at the time and no repo or push now; (5) Python
plus PySide6; (6) a PC library under Documents; (7) graffiti prep-only.
Call (4) has since been exercised: Encore v0.6.0 shipped Dec 18, 2026,
Brandon approved sending the Studio tree to Claude the same day, and the
private repo above is the result. The licence call was re-settled Dec 17
at 17:05 NST: MIT for Studio code, GPL-3.0 only on the two artwork files.

V1 cuts and gates accepted Dec 17, 2026 at 10:01 NST, in addition to those
seven calls: manual update is instructions in About only, with no updater;
save restore, presets, loudness control, graffiti pack import, and the holding
folder are out of v1; the labelled one-image unpack warning is kept; Studio
works with an existing Encore folder only, with bounded missing-folder repair
and no fresh install in v1; and joined tracks are gated until hardware proves
a real length bound, with no invented limit. These cuts are settled for v1,
not decisions still owed. Everything in "Unresolved, not enacted" below still
needs its own decision or gate. This document does not claim console testing,
looping playback, performance, or package authenticity. The UI-free core enacts the cuts synthetically (104 tests OK Dec 17, 153 by the
Dec 17 finish pass, 167 on the features branch as run Dec 18); that is
not Windows, card or hardware proof.

History, briefly: earlier Dec 16 to 17 desk records proposed a card library
beside the game folder, a licence consistent with the GPL-3.0 JSRF project,
and left repo and manifest open. Those are superseded as current direction
by the seven calls above, not erased from the records. The local JSRF branch
holding this prototype is preservation only and unpushed; it is not the
future Studio repo and no push is authorized now.

UI state, updated Dec 17, 2026: a PySide6 window built from Claude's 23
boards exists (`src/encore_studio/qt_app.py`), capture-checked offscreen at
1440 by 900 on a synthetic fixture beside the board renders, then launched
once on a real desktop with no card chosen. Inter and Sedgwick Ave Display
are bundled under OFL-1.1 and were seen rendering. It adjusts the boards only
for the accepted cuts, gates and unbuilt core, deviations named in the lane
records: no drive scan, save backup, eject, Checked tier, history list,
joined tracks, combined plan, or progress percentages are faked, and Backups
is visibly thinner than its board for honest core reasons. At desktop scaling
the design-size window was taller than the work area, so scaling is a known
open item, not a solved one. The older rendered captures still show
card-library copy and are stale; the boards were not redrawn and may still
show cut or gated features or provisional behaviour. The canvas was verified
desk-side Dec 17 as a strong shell, not implementation-ready copy; credit for
it and for the Encore Graffiti and B-side/Deck design direction is Claude's,
with ideas the boards credit to Duet. Core and window work is still in
progress, so this record claims only what was verified when it was written,
and none of it is Windows, FAT32 or exFAT, real-card, console, or looping
proof.

Packaging state, refreshed Dec 18, 2026: `packaging/` holds a PyInstaller
onedir spec, entry point, version-info generator, documented build script,
and pin sheet. The spec HAS now run once, as a desk proof on Dec 17, 2026
(PyInstaller 6.11.1 under Python 3.12.5 on the PC; see
`docs/PACKAGING.md` for the hash and size), so the earlier "none of it has
run" line is retired. There is still no `.ico`, the icon and banner
artwork boundary is written (code MIT, the two artwork files GPL-3.0) with
the owner's ship-or-dual-license call still open and the files local-use
only until then, FFmpeg supply is settled (the player's own, validated in
the app; nothing bundled), and no runtime version is pinned for a release
build yet. See `docs/PACKAGING.md` and `docs/RELEASE-CHECKLIST.md`.

## What v1 is

Encore Studio is a mod stager first and a track converter second, for less
technical JSRF Encore players. Windows first. It puts the right files in the
right folders on an SD card, explains what it can and cannot prove in plain
language, previews changes, keeps per-change backups of files it plans to
replace or remove, journals the change, and can offer undo for a recorded
change when its safety checks still pass. A per-change backup is not a full
restore point, and undo can refuse.

Safety status: the transaction fixes named in this document (no-replace adds,
a strict journal reader, a single-writer lock, apply-time space recheck, card
identity, one shared name validator, corrected 64 counting, and observed-hash
recovery) are core requirements and design. Any of them that land in the core
have at most synthetic, desk-only proof until tested further. Windows, FAT32
and exFAT, OneDrive and other synced or network libraries, antivirus and
indexer interference, pulled cards, power loss, and device caches are
unproven. Studio must not present design intent as hardware proof. Other
programs changing files can at best be detected by checks, not prevented.

It has no account, no telemetry, and no network use in v1. It works offline
on a card or a folder the player chooses.

## What v1 is not

- Not a loader in the technical sense. It does not launch the game, inject
  anything, patch the NRO, or run mod code.
- Not a store, gallery, downloader, or community platform.
- Not a source of game data. It never supplies, downloads, links to, searches
  for, copies between cards, unpacks, converts, patches, repairs, deletes, or
  hashes the player's game.
- Not a save editor. Normal track staging does not target saves, options,
  the NRO, or the game. Save copies (section 6) are a separate feature,
  built on the features branches and unproven on a real card; save restore
  is out of v1. No wording
  can promise that a pulled card or filesystem damage will leave saves
  untouched.
- Not an installer or updater. V1 has no fresh install and no updater: it
  works with an existing Encore folder only, and manual update is instructions
  in About only.
- Not three equal mod tabs. Custom tracks are real in Encore today. Custom
  graffiti is gated. A loose-file overlay does not exist.

## V1 feature list, in build order

### 1. UI-free core and tests

- Plan, dry-run preview, per-change backups, transaction journal, staged
  writes on the same volume, hash read-back, undo of the most recent undoable
  recorded change when checks pass, and drift detection. There is no full
  restore point and no one-click guarantee. The card is the truth; Studio
  state is a claim about the card.
- A detected unclosed or damaged journal must block writes and be explained
  first. Detection is a core requirement, not a guarantee: an empty, torn,
  missing, synced away, or other-computer journal must not silently read as
  clean where Studio can tell, and per-machine records cannot report a
  change made on another computer. Finish or roll back from observed file
  hashes is recovery design, not a built and proven route. Until that lands
  and is tested, Studio may only say it found an interrupted or damaged
  record and stopped; it must not offer recovery it cannot do.
- Undo is limited to the files recorded for one change and must refuse, before
  writing, when recorded files or backups are missing or do not match, when
  an interrupted record blocks it, or when card identity cannot be accepted
  under the identity design. Undo does not target saves, and save restore is
  out of v1.
- Written and checked are different tiers. A hash read back right after a
  write may only prove what the operating system cache returned, so that is
  "written and read back", not "verified on the card". A stronger checked
  tier needs a real safe-removal and reinsertion rehash design, and even that
  cannot prove flush to flash or survival of later damage.
- Archive safety before any archive import: refuse absolute paths, traversal,
  symlinks and hardlinks, entries resolving outside the target, duplicate
  entries under the shared validator below, reserved names, unsafe endings,
  absurd decompression ratios or sizes, nested archives past a stated depth,
  and executables, scripts, and NROs inside a mod. Every refusal names the
  entry and the reason.
- Conflicts must be checked at plan time and again around apply by one shared
  validator and conflict key. ASCII-only case folding is not enough: the
  requirement covers conservative Unicode case and normalization collisions,
  Windows-invalid characters, reserved names, controls, and unsafe endings,
  shared by tracks, archives, import, recipes, and graffiti where applicable.
  Existing hand-placed names are not silently renamed. Windows and console
  name behaviour remain unproven until tested there.
- Enable and disable cross volumes now that the library is on the PC (see
  section 3): copy in and hash read back, or remove the card copy only after
  the PC library copy and per-change backup match their recorded hashes at
  check time, journalled. Adds must not replace a file that appeared after
  planning, and replace or remove targets must be rehashed just before the
  change; a race after the last check still cannot be ruled out. No renamed extensions,
  hidden folders, or manifest Encore does not read.
- Tests use fixture cards: existing-folder, migrated, and hand-messed shapes,
  plus the ugly-card cases in the gates below. A fixture shape is not a fresh
  install feature.

### 2. Guided setup and checklist

- Detect an existing Encore folder from a card or folder the player chooses:
  SD root, `switch/`, or `switch/jsrf-encore/`. Refuse misclicks with a reason.
  If `switch/jsrf-encore/` does not already exist, v1 stops and explains that
  installing Encore is outside Studio. There is no fresh install in v1, as a
  button or as a side effect.
- Old folder hand-off: if `switch/jsrf-unleashed/` is present before the
  first Encore launch, Studio does not rename, move, or merge it. It tells
  the player to start Encore once so the port brings the game, saves, and
  settings over itself, then come back. Staging into a pre-migration folder
  is refused, and Studio does not create the Encore folder to get around this.
- Package manifest, approved Dec 17, contract exact Dec 17: generated
  build-side in the Encore release, never hand-written, with no NRO change.
  The generator is on the JSRF `build.sh` side; Studio is only the consumer;
  the core consumer is built and synthetic-tested, not yet tested against a
  real generated manifest. The file is
  `switch/jsrf-encore/package-manifest.json`, with `format`
  `jsrf-encore-package-manifest`, `format_version` 1, an explicit `version`,
  a `note` (generated at staging, integrity only, and the self-entry and
  `game/` conventions in plain words), and `entries` sorted by zip path.
  Each entry carries `path` (as in the zip), `role`, `type`, `size`, and
  `sha256`. Roles are `nro`, `options`, `readme`, `license`, `notice`,
  `licenses`, `game-dir`, and `manifest`. The manifest self-entry and the
  empty `game/` directory entry have null size and hash. The current dry
  test has 17 entries, but Studio never hard-codes the count. A manifest
  inside the same zip proves integrity only, not authenticity: "files match
  the package they came in", never verified safe or authentic. The player's
  own game is never read or hashed for this check. Exact package approval
  and the freeze SHA remain JSRF-side and user matters, not blockers for the
  Studio consumer. For packages without a manifest, Studio verifies what it
  can at warning level: `jsrf-encore.nro` present by exact name, no second
  NRO beside it, size and SHA-256 shown and copyable, shipped text files as
  a warning only, no hard-coded entry count. In that fallback, an unknown
  hash means a build this Studio version does not know, not corrupt and not
  unsafe. No version is claimed from filename or scraped strings.
- Own-game check mirrors the port: `default.xbe` wins outright; otherwise
  exactly one disc image by the port's counting rules; Media alone is missing;
  zero or more than one image fails plainly. The holding folder is out of v1:
  Studio does not move extra images aside, and it does not delete a disc image.
  Presence, names, counts, and sizes only.
  Studio cannot tell whether the game is the supported version and says so.
- Free space must be checked when a plan is made and rechecked when a stored
  plan is applied, per volume: card space against staged and final card files,
  PC space against library copies, conversions, journals, and backups kept on
  the PC. Backups and journals are not card costs in the current design. Exact
  file bytes can miss clusters, metadata, quotas, synced-file hydration, and
  other programs writing at the same time, so Studio can say a change will not
  fit on the numbers it can see; it cannot guarantee that a change will fit.
  The one-image unpack warning is kept: when the own-game check finds exactly
  one disc image, Studio warns about space for Encore's own unpacking as a
  labelled heuristic. The records state no unpack space figure, so Studio
  must not invent a requirement or a number, and the warning is never Studio
  unpacking a game.
- Missing-folder repair is bounded to an existing `switch/jsrf-encore/` folder:
  it creates missing folders only, with a preview. It does not create the
  Encore folder or an install, supply or replace an NRO, create, copy, or
  unpack a game, pre-create runtime folders, overwrite options, or delete
  stray files. The records establish only custom_tracks as a Studio-targeted
  subfolder, so the core repairs that folder only, in an existing Encore
  folder with the NRO present; any wider set needs final-tree constants and
  a new call, not a guess.
- One checklist screen, copy-for-support plain text with no personal paths
  beyond drive letter and no game hashes or contents, and safe eject guidance
  that never claims an eject succeeded without checking.

### 3. Track library and staging

- Library on the PC under Documents (approved Dec 17), not on the card.
  In the current core, library tracks are flat files and graffiti sits on
  shelves; there is no per-item folder plus Studio manifest. Disabled items take PC space,
  not card space; sizes are shown per item, and remove from the library is
  separate from disable.
- Cross-volume copies: enabling copies from the PC library to the card,
  staged and hash read back before the journal closes. That is the written
  tier above, not proof against cache, device, or pulled-card loss. Disabling
  removes the card copy only after the PC library copy is present and matching
  at check time. A failed or interrupted copy must leave a blocking record
  where detection can find one and must not be presented as cleanly enabled.
  Automatic finish or roll back is recovery design, not a proven promise.
- Drift: the card is still the truth. Library state is a claim about the
  card, checked on connect; detected hand edits, missing or changed card
  copies are shown as drift and refused rather than silently overwritten.
  Changes made by other programs after the last check cannot be prevented.
- Second computer: a card seen on a PC without the library has no managed
  library to check against. Its tracks stay visible as unmanaged and are not
  targeted by normal plans until the player explicitly adopts or copies them;
  that is a design rule with race and name-collision limits above, not an
  absolute untouched guarantee. Studio never assumes a
  missing library means the card should be emptied.
- Space: PC and card free space are checked and shown separately (section 2).
- Adopt hand-placed tracks without moving a byte until asked. Unmanaged files
  stay visible and marked unmanaged. Normal plans and recorded undo do not
  target them, subject to the same race, collision, and filesystem limits;
  "untouched" and "undo never touches them" are stronger than the evidence.
- Active tracks stage flat into `switch/jsrf-encore/custom_tracks/`. Encore
  scans that folder on menu open: `.adx` case-insensitive, leaf name at most
  95 bytes including the extension, at most 64 listed, then ASCII case-fold
  sort of the survivors for display. Only valid, listable ADX tracks count
  toward the 64. Non-ADX files and invalid or overlong ADX files take no slot;
  invalid ADX files are shown separately as skipped. Studio must count the
  same way and must not call every `.adx` file a track toward the cap. The cap
  is applied in arbitrary FAT directory-reading order before sorting, so past
  64 valid tracks Studio cannot promise the alphabetically first 64 or which
  tracks will be listed. The safe rule is 64 or fewer valid listable tracks if
  every track must be selectable.
- Filename conflicts offer keep, replace, or rename, with the new name shown.
  The banner name is the filename, so naming is the metadata system. Renaming
  a track can orphan a district assignment, which is persisted by leaf name,
  and Studio warns before it does that.

### 4. Track converter

- How FFmpeg is supplied is settled for v1 (Dec 17, 2026): the player's
  own FFmpeg, found on PATH or picked in the app and validated by running
  its `-version`; Studio bundles nothing and downloads nothing. FFmpeg
  Replaced Dec 19, 2026: Studio still bundles nothing, but it can now
  download the pinned FFmpeg (and vgmstream-cli) on the player's own
  yes, into Studio's own tools folder; see `docs/NOTICES.md`, section
  "Tool downloads", and the README section "Tools Studio can
  download". The player's own FFmpeg still works exactly as above.
  does decode and preparation only: WAV, FLAC, MP3, OGG, Opus, AAC,
  and AIFF inputs, first audio stream, resample to 44.1 kHz stereo, trim,
  and fade. Loudness control is out of v1, so there is no loudnorm option or
  loudness target in v1. FFmpeg cannot write looping
  ADX: its encoder hard-codes loop off and writes no loop fields.
- The looping ADX stage, as built on the features branches: Studio writes
  a standard ADX v3 loop header itself over FFmpeg's ADX frames
  (`adx.with_loop`) and checks the result with its own reader only. This
  replaced the earlier VGAudioCli-or-radx plan; it is NOT an independent
  verification. The gate was settled on Dec 19, 2026: **Looping: offered,
  untested, not default; default after readback plus Switch playback.**
  Play once is the default, Loop stays offered and labelled untested, and
  there is no hard block. Looping becomes the default only after both
  proofs: (1) vgmstream or VGAudio reads a Studio-looped file and reports
  the same loop points, and (2) one looping custom track played in Encore
  on a Switch with the seam checked. On `features-wired-fixes` the app
  already enacts that shape: play-once is the default, looping is an
  explicit opt-in radio labelled untested with the untested note
  attached. Never CRI SDK tools, never unknown binaries.
- Strict output profile, stricter than the menu validator, which is a
  disc-error guard and not a conformance check: real ADX, 44.1 kHz, stereo,
  unencrypted, standard encoding, version 3, name at most 95 bytes. Studio
  verifies its own output header and fails loudly on a mismatch.
- Loop shape as built: a loop-back point in seconds on the converted
  track's timeline, rounded down to 32-sample alignment; 0 loops the
  whole track. Lossy sources can shift sample-exact loops, and the tool says
  so. A non-looping track plays once, then the game goes silent until it
  changes music, and the tool says that at export; choosing play-once
  needs the explicit acknowledgement toggle before Review opens.
- No loudness target or match is claimed. Ear calibration would be needed
  before any future loudness control, which is not in v1. The Dec 16 prototype
  placeholder is not a target. That prototype passed host tests on synthetic
  files only, with no looping stage and no console test.

### 5. Joined tracks, gated

Joined tracks are gated until hardware proves a real length bound. No limit
exists in the records and none is invented here, so there is no definable
"longer than the limit" lock and no joined-track export is a v1 ship claim
while the gate stands. The design below is retained so the gate is concrete;
it does not make the feature available.

Refresh note, Dec 18, 2026: the join renderer IS now built in the core on
the features branches (`converter.render_joined_track`, 2 to 40 songs,
real crossfades, whole-join loop), and the code carries provisional caps
of 30 minutes and 40 songs. Those caps are code constants, not proven
bounds, and the 40-song figure is unsourced. Per the Dec 18 verdict the
app surface is switched off (`JOINED_TRACKS_ENABLED = False` in
`common.py`, with the gated wording shown instead); un-gating needs
Brandon to re-open the accepted cut on the record plus the hardware
length flight in "Release gates".

- One plain-text `mix.txt` is the source of truth, version on the first line,
  leaf names only, title and artist and duration as identity, trims, gain,
  crossfades, and cue positions kept for later exports. District choices stay
  out of the shared manifest. A corrupt or missing track refuses the whole
  joined track with a named reason, never a silent shortening.
- If the hardware gate is ever met, the export shape in the records is one
  rendered crossfaded ADX in `custom_tracks/`, plus its sidecar, inside the
  proven bound only. Real offline crossfades, one menu entry, joined-track
  name only, and no skip or exclude inside it, ever. ADX runs about 3 MB per
  minute, and both copies are never bundled by default.
- Sharing in that design is a manifest-only recipe matched against the
  recipient's own library, every match confirmed, nothing fetched, no
  commercial packs. Zip is transport only. Encore has no in-game zip reading.
- Native mix folders wait for Encore playlist stages A to C. Their transitions
  would be the game's fade, not a DJ crossfade.

### 6. Save backups and manual update instructions

Presets are out of v1. Studio does not change options keys for the player in
v1, and no preset values are defined here.

- HUD correction, Dec 17: B-side/Deck or Classic only. Remade is removed from
  options and README and is not the new UI or a default anywhere. Lane D's
  older HUD-default line is superseded. The FPS counter is off in every
  README screenshot.
- Save copies are built on the features branches, corrected Dec 18, 2026
  on `features-wired-fixes` (06b6673) after the Dec 18 census of the
  shipped v0.6.0 freeze source established the complete save-bearing set.
  Studio copies, to `save-copies/` in the PC library with a SHA-256
  manifest (format `encore-studio-save-copy`, version 2) and read-back of
  every file: `settings` and `options.txt` at the title root, `game/UDATA/`,
  `save/TitleData/`, and `save/UserData/`. The rest of `save/` is engine
  scratch the game empties at start and is not copied. A copy is taken
  before every card change, before undo, and before a user-chosen
  recovery that touches the card, in each case under the writer lock
  before any write, and a copy that fails stops the change. There is
  also a "Copy my saves now" action. Save restore stays out of v1 and
  out of the app: putting a copy back is by hand, with the steps shown
  on the Backups page, and the steps name the full set above. This is
  branch state, not main: it lands on main only on Brandon's yes, and
  its tests fixture the same set it copies, so the layout rests on the
  freeze-source census, not on a real-card run.
- Manual update is instructions in About only. There is no updater in v1:
  Studio does not check for, download, accept, preview, back up, or replace
  release files, and it does not write an NRO or other app files. The player
  follows the About instructions outside Studio. The confirmed "no NRO
  change" was about generating the package manifest build-side; the About-only
  limit above is the separate Dec 17 v1 cut. Game, saves, options, settings,
  tracks, graffiti, logs, caches, and the PC Studio library stay outside any
  Studio update target set because there is no such write flow.

### 7. Graffiti prep, library only

- Blunt label at the top of the tab: Encore cannot import custom graffiti yet,
  and nothing here will show up in game yet.
- Individual graffiti prep remains: individual PNGs, SS, S, M, L, and XL
  shelves, relative previews only on a checkerboard and plain dark and light
  backgrounds, and transparency checks. Graffiti pack import is out of v1.
  Pack export was not named in the Dec 17 cut and is not claimed as a built
  feature here. Library only in this pass: nothing is staged into the game
  folder.
- Studio does not target originals for writing. Any normalized copy is a second,
  clearly derived file. No guessed canvas dimensions, alpha rules, or editor
  format. No fake in-game mockup and no game art in the tool. Studio never
  writes saves or editor design files.

### 8. Plain language and access

- Full keyboard operation with visible focus, screen reader labels, status
  never by colour alone, text that survives Windows display scaling, large
  targets, and errors that say what happened, what was not changed, and what
  to do next. WCAG 2.2 AA is the design target, claimed only when checked.

## Honest gating table

| Area | Encore today | Studio v1 | Later |
|---|---|---|---|
| Custom tracks | Real. Flat folder, header check, 95-byte names, only valid listable ADX count toward 64 in arbitrary FAT directory order, game decodes, loops from the file header | Staging and conversion under the safety requirements above, headline claims gated below | Playlist awareness if Encore builds it |
| Joined tracks | No mix concept. No auto-advance, skip, exclusion, shuffle bag, or seeking | Gated until hardware proves a real length bound; no invented limit and no export ship claim while the gate stands | One rendered ADX plus `mix.txt` inside a proven bound, if the gate is met; native folders after playlist stages A to C |
| Graffiti | Host-tested plumbing in isolation. Editor format unknown, zero editor saves in 362 logs | Individual prep only, library only, blunt label; pack import out of v1 | Real tab after editor census plus Encore import |
| Loose-file mods | Does not exist. No overlay, no directory merging | Not shown as working. At most a greyed line | After a loose-versus-packed census and an Encore overlay |
| Presets | Options file is the player's. Defaults were still moving in the records | Out of v1 | Only on a later decision, with values from the final tree |
| Package check | Generated build-side manifest approved Dec 17, generator on the JSRF `build.sh` side, no NRO change, exact `switch/jsrf-encore/package-manifest.json` contract (`jsrf-encore-package-manifest`, `format_version` 1) | Core consumer built and synthetic-tested to the exact contract, not yet tested against a real generated manifest; warning-level fallback for packages without one; integrity only, own game never read or hashed | No authenticity or safety claim; exact package approval and the freeze SHA stay JSRF-side and user matters, not consumer blockers |
| Updates | No in-game updater in the records | Manual update instructions in About only; no updater and no release-file writes | Only on a later product call |

## Gates before any headline claim

1. **Looping custom flight.** A looping custom file in current Encore, audible
   loop seam checked, music still working after it. No looping claim before
   this.
2. **Joined-track length flight.** Hardware must prove a real length bound:
   a deliberately long rendered joined track plays past any carrier size or
   duration point, wraps cleanly, and a manual pick partway through and after
   the run both sound. Until that proves a bound, joined tracks stay gated,
   no limit is invented, and no joined-track claim is made.
3. **Loudness ear calibration, future only.** Loudness control is out of v1.
   Measure and listen against the game's own mix before any future target is
   a default or a claim.
4. **Old-path string fix.** ABOUT CUSTOM TRACKS still names the old
   jsrf-unleashed path in capitals in the audit12 record. One string, not done
   here, and a gate before announcing Studio.
5. **Unknown-folder and final-tree constants.** Final folder listing, the
   whether repair should cover more than custom_tracks, options
   keys and defaults, licence filenames, unpack space if one can be stated,
   and whether an unknown folder inside `jsrf-encore/` is ignored. V1 does
   not depend on that last answer, because the library is on the PC, not on
   the card. The package manifest format is exact as of Dec 17 (section 2)
   and is not a gate here.
6. **Graffiti census.** One cooperative editor session, then Encore import
   with its own gates: round-trip, corrupt refusal, main save byte-identical,
   cache invalidation, hands-on visual verdict. No dimensions or format claim
   before this.
7. **Ugly-card tests.** Pulled card, full card, case-collision zip, traversal
   zip, hand-edited drift, conflict, missing-folder repair, and undo, checking saves
   and options byte for byte in synthetic fixtures where Studio should not have
   targeted them. A pulled-card test can record damage; it cannot promise a
   real card will survive one.
8. **Less technical person test.** Someone less technical actually using it
   while someone watches and says nothing.

## V2, Encore-side order

1. Package manifest format: closed Dec 17, not a V2 wait. The exact
   `package-manifest.json` contract is in section 2, the generator stays on
   the JSRF `build.sh` side, and Studio's consumer is built to that contract
   rather than to a proposal. Exact package approval and the freeze SHA are
   JSRF-side and user matters, not consumer blockers. Integrity only, not
   authenticity.
2. Confirmed constants Studio must not guess, read from the final tree and
   written down.
3. Graffiti editor census, then import. Studio's tab becomes real the day that
   ships, with real dimensions from the census.
4. Playlist stage B, banner manual fires. Stage A, shuffle bag, NEXT, and
   exclusions. Stage C, duration capture and auto-advance with precedence and
   a minimum-interval seatbelt. Then native mix folders reusing that machinery,
   not a second music system.
5. Loose-file overlay, census-gated: loose-versus-packed inventory first, then
   a read-only overlay for game-dir opens only, save and cache dirs
   untouchable, one known file replaced end to end as the gate. Flat-merge
   staging in Studio is the recommended shape if the overlay is simple.
6. A general mod manifest Encore reads, only if the above proves runtime
   parsing is worth it. Possibly never.

## What not to promise

- A loader, launcher, game installer, or game data in any form.
- That a player's game is the supported version, that an install is authentic,
  or that a mod will work in game.
- Looping playback before its gate, joined tracks before hardware proves a real
  length bound, or a loudness match. Loudness control is out of v1.
- Skip, exclude, shuffle, auto-advance, or per-song control inside a rendered
  mix or a DJ set stream.
- DJ crossfades from native folders, automatic beat detection, or that a
  recipe lines up perfectly on someone else's sources.
- Graffiti in game, canvas dimensions, alpha rules, or an editor format before
  the census and import.
- Loose-file mods, skins, levels, or texture packs before an overlay exists.
- Frame rate, performance, or docked claims anywhere. Presets are out of v1.
- Save editing, save restore, completion tracking, or unlocks.
- A fresh install, a holding folder, graffiti pack import, or an updater.
  Manual update is instructions in About only.
- Automatic updates, mod downloads, accounts, telemetry, Mac or Linux dates,
  or any date for Studio itself.

## Decisions made, with reasons

- **Python plus PySide6, UI-free tested core, onedir zip shape later, Windows
  first.** Fastest route to a real tool with the depth already around this
  project, cross-platform later without a rewrite, and the dangerous code,
  transactions, journals, and archive safety, stays testable without a UI.
  Onedir, not one-file: faster start, fewer scanner false positives, and no
  self-extracting shape. No account, telemetry, or network in v1.
- **.NET plus WPF rejected for now.** Honest reason: it is the best native
  Windows citizen, and it is Windows-only. Mac or Linux later would mean a
  rewrite or a different framework from the start, and the local skill base is
  smaller. Respectable alternative, not this v1.
- **PC library under Documents (confirmed Dec 17).** Supersedes the earlier
  card library beside the game folder. Disabled items no longer take card
  space. Costs, designed for rather than hidden: enable and disable are
  cross-volume copies, drift between library claim and card truth must be
  checked on connect, a second computer sees card tracks as unmanaged, and
  PC and card space are separate checks.
- **Generated build-side package manifest in the Encore release (confirmed
  Dec 17, contract exact Dec 17).** No NRO change; the generator is on the
  JSRF `build.sh` side. The contract is
  `switch/jsrf-encore/package-manifest.json`,
  `jsrf-encore-package-manifest`, `format_version` 1, explicit `version`,
  `note`, and `entries` sorted by zip path with `path`, `role`, `type`,
  `size`, and `sha256` (full roles and null self-entry and `game/`
  conventions in section 2). The current dry test has 17 entries; Studio
  never hard-codes the count. Integrity only: "files match the package they
  came in", never verified safe or authentic, and the player's own game is
  never read or hashed.
- **MIT, unsigned v1 plus SHA-256, own repo after Encore ships (confirmed
  Dec 17).** See `LICENSE` and `docs/PACKAGING.md`. The repo step has
  happened on the terms above: Encore shipped Dec 18, Brandon approved
  the tree send, and the private `Eladerino/encore-studio` repo is where
  this document lives. Nothing is published or released from it yet, and
  merges from the features branches to main wait for Brandon's yes. The
  local JSRF branch is preservation only and unpushed. Never tell players to disable SmartScreen or antivirus.
- **Graffiti prep-only in v1.** The tab people will open first gets honest
  labelling instead of a guess. Originals not targeted for writing, library only in this
  pass, no guessed dimensions or format, real only after the editor census
  plus Encore import.
- **Presence-based enable and disable.** The card file is there or it is not,
  which is what Encore scans; with a PC library that means cross-volume copies
  with hash read-back and removal after matching checks, not same-volume moves
  and not a verified-on-the-card claim.
- **One manifest, one export at a time, if the joined-track gate is met.** The
  same project could render inside a proven bound and become a native folder
  later, without invalidating work already made. No render is promised while
  the gate stands.
- **V1 cuts and gates accepted Dec 17 at 10:01 NST.** Manual update is About
  instructions only, with no updater. Save restore, presets, loudness control,
  graffiti pack import, and the holding folder are out of v1. The labelled
  one-image unpack warning is kept without an invented space figure. An
  existing Encore folder only, bounded missing-folder repair, and no fresh
  install. Joined tracks are gated until hardware proves a real length bound.
- **Converter stricter than the game.** The menu validator lets mono, wide
  rates, other encodings, encrypted flags, and bad loops through. None of
  those has hardware evidence in the records, so Studio does not emit them.

## Unresolved, not enacted

None of the following was approved by the Dec 17 seven calls or settled by the
Dec 17 v1 cuts and gates. Each needs its own decision or gate; nothing here is
current direction. The v1 cuts themselves are not listed as unresolved.

- **Joined tracks, separate screen versus combined, if the gate is met.** The
  rendered captures combine Tracks + Mixes; a separate editor could imply an
  in-game mix concept Encore does not have, while combined keeps the one-file
  truth close but leaves editor and recipe surfaces missing. This layout call
  does not lift the hardware gate. No joined-track length limit exists, no
  proven maximum exists, and no number is stated here. Synthetic example
  durations in captures or the canvas are examples, not limits.
- **FFmpeg supply: settled Dec 17, 2026, kept here only as history.** The
  player's own FFmpeg (PATH or in-app pick, validated by `-version`) is
  the v1 model; nothing is bundled. A pinned LGPL build as a separate
  replaceable executable stays a possible later shape, with the
  obligations in `docs/NOTICES.md`. See `docs/PACKAGING.md`.
- **Loop verification, not loop shape.** The shape question is answered by
  the build (a loop-back point, or 0 for the whole track). What remains
  open is proof: an independent readback of a Studio-written loop and a
  Switch playback, per section 4. Until both exist, looping is offered,
  untested, and not the default, and never a headline claim.
- **Backups screen.** The window shows change history with exact undo
  review and the fail-closed recovery assessment, and on the features
  branches the save copies of section 6 with their by-hand put-back
  steps. Save restore is out of v1 and needs no screen.
- **Related owed calls.** Journal
  and backup placement for synced or network libraries, the exact
  wider repair set beyond custom_tracks, any stated unpack space
  for the labelled warning, archive partial import, and the recovery model.
  (Mandatory save copy before a card write is no longer owed: it is built
  on the features branches, section 6.)

Cooperative scheduling also remains, only where hands or console time are
required: the graffiti editor census and the looping and joined-track length flights.
Gates, stated once, not nagging. The ABOUT CUSTOM TRACKS old-path string fix
is Encore-side and gated before Studio is announced.

## Future work: user-entered track titles (specced Dec 18, 2026, not built)

Brandon's design, assessed feasible the same day (feasibility record in
the Studio lane checkpoints): the player types a title for a track in
Studio; Studio ships a plain-text dictionary, `titles.txt`, in
`custom_tracks`, keyed by the track's file name with the entered title as
the value, regenerated whole on every apply so it cannot drift far from
the library; at play time the game consults it for the name shown on the
NOW PLAYING banner, and where the table has no entry the fallback is the
file name (today's shipped behaviour derives the banner name from the
cleaned file stem, underscores as spaces). The base game's own tracks
already carry a built-in artist and title table compiled into the game
(55 entries), so this table covers custom tracks only, and a unified
resolver (card table, then compiled table, then file name) is the
scoped shape. What it needs: a Studio writer for the table, and a small
game-side reader in the JSRF lane (roughly 100 to 150 lines beside the
existing banner code, fail-closed to today's behaviour, one hardware
flight). Until that reader ships, a Studio title field only renames the
staged file, which is also how the banner gets its name today. Per-song
titles inside a joined mix are a further step beyond this (a timing
sidecar plus boundary fires) and are not part of this spec.

## Credits note

Credits belong in the tool and its notices from the start, with licence texts
for anything shipped:

- FFmpeg, for decode and resampling. Studio is not an
  FFmpeg product.
- VGAudio by Alex Barney, MIT, and radx by OnVar (Isaac Lozano), MIT, the
  loop-capable ADX encoder candidates from the earlier plan. Neither is
  bundled today: Studio writes its loop header itself (section 4), and
  either tool may still serve as the independent loop readback the gate
  requires. If one ever ships with Studio it is built from pinned
  source with its notice.
- Claude, for the 23-board Encore Studio canvas (verified desk-side Dec 17 as
  a strong shell, not implementation-ready copy, and not redrawn) and for the
  Encore Graffiti and B-side/Deck design direction Studio follows rather than
  redraws, with ideas the boards credit to Duet.
- Inter and Sedgwick Ave Display, bundled unmodified under OFL-1.1 with their
  licence texts, and Python, PySide6 and Qt. Pins and obligations in
  `docs/NOTICES.md`.
- ADX is a CRI Middleware format and mark. Studio writes ADX-format files for
  compatibility, ships no CRI code or binaries, and implies no endorsement or
  affiliation. Unofficial fan project, no game data, players supply their own
  game and their own music.

## Addendum, Dec 18, 2026: mod packs

Brandon asked for graffiti and mod staging ("Build both"). This supersedes
the graffiti cut and the "no loose-file overlay" line above. Encore gained a
read-only `mods` folder on branch `mods-folder` (not on main), and Studio
gained the Mods tab on branch `mods-graffiti`: graffiti from a shelf PNG for
a stock slot, a song in place of a stock song, and packs put on or taken off
the card behind Review with backups and undo. Both are host-tested only and
labelled as not yet played on a Switch. Stock names are read from the
player's game folder by name only. Graffiti pack import from other people
and the holding folder stay out.
