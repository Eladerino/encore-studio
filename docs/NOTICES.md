# Encore Studio notices and credits

Status: pre-release desk record, Dec 17, 2026, updated the same day after
the PySide6 window was built and the board fonts were bundled. Encore Studio
has not been published and no packaged build exists. This file records
credits and licence obligations that are known now, names what is actually
bundled in the tree today, and marks anything that must be pinned at build
time. It does not claim that a candidate tool ships, that a runtime version
has been chosen, or that this list is complete enough for a release zip yet.
The release version of this file is checked against the folder that was
actually zipped, not against this desk record.

Encore Studio itself is licensed under the MIT License. See `LICENSE` in the
project root.

## Design credit

The 23-board Encore Studio canvas and the Encore Graffiti and B-side/Deck
design direction are by Claude, with ideas the boards credit to Duet. Studio
follows that design base rather than redrawing it.

The canvas was verified desk-side Dec 17, 2026 as a strong shell, not
implementation-ready copy. The PySide6 window built from it the same day
adjusts only for the accepted v1 cuts, gates and unbuilt core, with every
deviation named in the project records. The boards themselves may still show
cut or gated features or provisional behaviour, and they are not shipped.

Artwork gate: `src/encore_studio/assets/encore-icon.svg` and
`encore-banner.svg` were copied from the board project for local use.

The licence boundary, written out (audit completed Dec 17, 2026):

- Provenance, cleared at the source Dec 17, 2026: the icon and banner are
  the Encore project's own branding drawings, made in the Encore repo
  under `docs/branding/` by `docs/branding/tools/make_branding.py` and
  lettered in OFL fonts. They are not third-party or game artwork.
- Studio's copies are byte-identical to the board copies: `encore-icon.svg`
  SHA-256 `46d5724c9c14cf0e0578876a93a4e4edf76bcdc3a4c69ce65e0d4797eb05225b`;
  `encore-banner.svg` SHA-256
  `014be62822e6c38cb1f0778c5f24f408068f8d9ef23b3a97906350aa5dcd608c`
  (both verified against the preserved board inventory, Dec 17, 2026).
- Licence split: Studio's code is MIT (above). These two artwork files
  are GPL-3.0, the Encore project's licence for its artwork, and they do
  not become MIT by sitting in this tree. Any zip that ships them carries
  the full GPL-3.0 text beside the MIT text, and the artwork is credited
  to the Encore project. A derived `.ico` made from the icon is GPL-3.0
  artwork on the same terms.
- The one open call is the owner's: keep the artwork GPL-3.0 on those
  terms, or dual-license it from the Encore side. Until the owner decides,
  the files stay local-use only and no release zip includes them. See
  `docs/PACKAGING.md`.

## Bundled fonts, in the tree today

Two faces, bundled Dec 17, 2026 from the official google/fonts repository,
loaded by the app from its own assets folder. The app downloads nothing and
contacts no font service. Both are SIL Open Font License 1.1, and both full
licence texts sit beside the font files and travel in any zip, in the assets
tree and again in the top-level `licences/` folder.

- Inter. Copyright 2020 The Inter Project Authors. OFL-1.1, full text in
  `assets/fonts/Inter-OFL.txt`.
  - `Inter[opsz,wght].ttf`, 876,576 bytes, SHA-256
    `29160a80ff49ddcab2c97711247e08b1fab27a484a329ce8b813d820dc559031`
  - `Inter-Italic[opsz,wght].ttf`, 906,596 bytes, SHA-256
    `acd98e64795781b2058f07b18475e0ecee2a0fe2b42a49e2f9e37d0d6bf66ce6`
  - `Inter-OFL.txt`, SHA-256
    `5b9321a4298cfeb6b34354164a1c3afc3db114569984c502b9b35d988fd58c57`
- Sedgwick Ave Display. Copyright 2017 The Sedgwick Ave Project Authors.
  OFL-1.1, full text in `assets/fonts/SedgwickAveDisplay-OFL.txt`.
  - `SedgwickAveDisplay-Regular.ttf`, 140,148 bytes, SHA-256
    `3b9c295a146bafb93c8a12c1dde38a2fe47512777daf1458825e291752469a38`
  - `SedgwickAveDisplay-OFL.txt`, SHA-256
    `f323edc1e5a6d8fa16120aa15367cdfb15468474cc621f9bda1a2f73c5d08d73`

OFL obligations as they apply here: the fonts are unmodified, they are not
sold on their own, the copyright and licence notices travel with them, and
no reserved font name is used for a modified version because there is no
modified version. A font update is a new pin with new hashes recorded here,
not a silent swap. If a bundled font file is missing or fails to load, the
window falls back to an installed sans and says so in About; that fallback
is a safety net, not a shipping shape.

## FFmpeg: supply model settled for v1 (Dec 17, 2026)

FFmpeg is the tool for audio decode and resampling. Loudness control
is out of v1. Encore Studio is not an FFmpeg product. The v1 supply
model, settled Dec 17, 2026: **the player's own FFmpeg, nothing
bundled**. Studio looks for `ffmpeg` on PATH, or uses a file the
player picks in the app; the pick is validated by running its
`-version` before anything uses it, a pick that fails validation is
refused and not kept, and a pick whose file later disappears is
dropped on the next lookup. Studio downloads nothing. With no FFmpeg
the Convert screen says so plainly, with the picker on the banner.

No FFmpeg binary, and therefore no FFmpeg binary licence bundle, ships
in this shape; the FFmpeg credit still belongs in the tool, and it is
in the About text. No FFmpeg version is pinned, because none ships:
the tool accepts what the player has, after the `-version` check.

The other shape stays on record for a possible later version: ship a
pinned LGPL FFmpeg as a separate, replaceable executable, with the
exact version and commit, the exact build configuration, proof that
the build is LGPL and not nonfree, the full licence texts for FFmpeg
and everything statically included, the exact corresponding source
beside the release, and the binary hash. Nothing in v1 does this.

## Looping ADX encoder candidates: not shipped yet

FFmpeg cannot write looping ADX, so the looping stage needs a separate
encoder. Neither candidate below ships yet, no encoder has been built or
downloaded for this pass, and no looping playback is claimed.

- VGAudio by Alex Barney, MIT. VGAudioCli, built from a pinned MIT commit, is
  the primary candidate in the records.
- radx by OnVar (Isaac Lozano), MIT. radx is the second candidate and the
  fallback in the records.

Neither is in the tree, neither is bundled, and neither was downloaded for
this pass. The code can report whether a name like one of them is on PATH,
and says plainly that presence is not verification: looping output stays
gated until an encoder is configured, hash verified, and proven, and until
the looping hardware flight in `docs/V1-SCOPE.md` passes.

Never CRI SDK tools, never adxencd, and never an unknown binary.

To pin at build, for whichever candidate actually ships:

- The exact source repository, commit, and any local changes.
- A reproducible build and the resulting binary hash.
- The candidate's full MIT licence text and copyright notice, copied from the
  pinned source rather than retyped.
- Notices for anything else that build pulls in.

The candidate that does not ship keeps its credit here as a candidate only. A
release notice must say plainly which one is inside the zip.

## Python, PySide6, Qt, and the rest of the runtime

The confirmed stack is Python plus PySide6, with a UI-free tested core. The
PySide6 window exists as of Dec 17, 2026 and imports QtCore, QtGui, QtSvg
and QtWidgets. That settles nothing about distribution: no packaged build
exists, and no Python, PySide6, Qt or PyInstaller version is pinned for a
release. Desk reference only, Dec 17, 2026: the window ran under Python
3.12.5 with PySide6 6.8.1 on Windows, and the core tests under Python 3.12.3
on Linux. A version that happened to be installed is not a pin.

- Python is under the Python Software Foundation License. A release ships
  that licence text, taken from the pinned interpreter, with the exact
  Python version recorded.
- PySide6 and Qt need LGPL care read properly, not assumed. The boards say
  PySide6 LGPL-3.0, unpinned, and that is the expected route, but Qt is not
  one licence: components differ, some Qt modules are GPL-only or
  commercial-only, and bundled third-party pieces inside Qt carry their own
  notices. So the obligation list is built from the folder that was actually
  zipped, component by component and plugin by plugin, never from the import
  list alone. For every LGPL component that ships, a release must at least:
  say plainly that the component is LGPL and name it here; ship the full
  LGPL text and the component's own notices; keep the libraries as separate,
  replaceable files so a player can swap in their own build, which the
  onedir shape is chosen to allow and which must be checked in the real
  folder rather than assumed from the packaging tool; add no restriction on
  reverse engineering for the purpose of debugging a replacement; and meet
  the corresponding-source obligation for the exact Qt and PySide6 versions
  shipped, including the source of any local modification, of which there
  are none today. If any component in the folder turns out GPL-only, it
  comes out of the folder or the licensing call goes back to the owner. It
  does not ship quietly beside MIT code.
- shiboken6 and whichever PySide6 wheels the pinned build uses are inventoried
  the same way, each with its version and licence text.
- PyInstaller, if it is the packaging tool at release, is a build tool whose
  bootloader ends up in the executable. Record the exact version and check
  its licence and bootloader exception as they stand in that version, rather
  than from memory.
- Everything else in the zip, plugins, data files and all, gets a line here
  with its licence text shipped. Nothing ships until that inventory is
  complete and matches the hashed inventory of the folder that was actually
  zipped.

To pin at build, before any public zip: `packaging/build-pins.example.txt`
is the sheet, and `docs/RELEASE-CHECKLIST.md` is the gate.

## ADX, CRI, and game data

ADX is a CRI Middleware format and mark. Encore Studio writes ADX-format files
for compatibility, ships no CRI code or binaries, and implies no endorsement
or affiliation.

Encore Studio is an unofficial fan project. It is not endorsed by or affiliated
with the owners of the game it works beside. It contains no game data and no
game art, and it never supplies, downloads, links to, or searches for a game.
Players supply their own game and their own music.

## Before this file can ship

This is a working notice, not a finished release notice. Before a public
build, the owner still has outward calls to make, the artwork GPL/MIT
boundary and the FFmpeg supply model must be resolved, the encoder and
runtime pins above must be filled in from the real build, and the full
licence texts for everything inside the zip must sit beside this file in the
zip. The fonts are the one part already pinned, by hash, above.
