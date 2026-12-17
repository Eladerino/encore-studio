# Encore Studio release checklist

Prepared Dec 17, 2026. Nothing has been packaged, published, or uploaded,
and no PyInstaller build has ever run. Every line must be true before a
public build. This checklist does not enact any of them, does not promise a
date, and is not a standing go for anything. It replaces the checklist that
used to sit in `docs/PACKAGING.md`, so there is one gate list.

## Gates that come first

- [ ] The Switch Encore release has shipped. Studio's first release comes
      after Encore, and Studio work must not block that release.
- [ ] Studio has its own repo, created only after Encore ships and only on
      the owner's go at the time. The local branch holding this prototype
      is preservation only and unpushed; it is not the future Studio repo.
- [ ] The owner has given the go for the outward step in question, at the
      time. Creating the repo, pushing to it, and publishing a release are
      each the owner's call. An earlier decision that Studio gets its own
      repo after Encore ships is not a standing go to create or publish
      anything.
- [ ] The package manifest `type` literals are confirmed with the Encore
      side. The consumer was built to the exact Dec 17, 2026 contract, but
      the record does not spell the `type` values (`file` and `directory`
      are the consumer's reading), and it has never seen a real generated
      manifest. Confirm the literals, then test against a real generated
      manifest from the real Encore package. Exact package approval and the
      freeze SHA stay Encore-side and owner matters.
- [ ] The v1 gates in `docs/V1-SCOPE.md` are met for every claim the release
      makes, and the release claims nothing past them. In particular: no
      looping claim before the looping flight, no joined-track claim before
      hardware proves a real length bound, no loudness control or target in
      v1, and individual graffiti labelled prep-only, bluntly, with pack
      import out of v1 and nothing presented as showing up in game. The
      Dec 17, 2026 v1 cuts also hold: manual update instructions in About
      only with no updater, no save restore, presets, holding folder, or
      fresh install, an existing Encore folder only with bounded
      missing-folder repair, and the labelled one-image unpack warning kept.
- [ ] The Encore-side old-path string is fixed. ABOUT CUSTOM TRACKS still
      named the old folder path in the records, and that is a gate before
      announcing Studio.
- [ ] Final-tree constants Studio must not guess are read from the shipped
      Encore tree and written down: final folder listing, whether repair
      should cover more than `custom_tracks`, licence filenames, unpack
      space if one can be stated, and whether an unknown folder inside the
      Encore folder is ignored.

## Hardware and real-world gates

Synthetic tests and offscreen captures are not any of these.

- [ ] Looping custom flight, before any looping claim: a looping custom
      file in current Encore, audible loop seam checked, music still
      working after it. If v1 ships no-loop only, the release says plays
      once, then silence, plainly.
- [ ] Joined-track length flight, before joined tracks exist at all.
      Hardware proves a real length bound or the feature stays gated, with
      no invented limit.
- [ ] Graffiti editor census and Encore import, before graffiti is anything
      but prep-only. No dimensions or format claim before this.
- [ ] A real card, on real Windows, FAT32 and exFAT: staging, disabling,
      undo, drift, missing-folder repair, a full card, and saves and
      options checked byte for byte where Studio should not have targeted
      them. A pulled-card test can record damage; it cannot promise a real
      card will survive one.
- [ ] Real Windows desktop behaviour: display scaling, a window that fits
      the work area, keyboard operation with visible focus, screen reader
      labels, high contrast, redirected and synced Documents, long paths,
      antivirus and indexer interference. WCAG 2.2 AA is claimed only when
      checked.
- [ ] Someone less technical actually using it while someone watches and
      says nothing.

## Licence and notices

- [ ] The `LICENSE` copyright line has had the owner's outward call. The
      current collective line is a placeholder for that call, not a
      decision. If it changes, `packaging/make_version_info.py` changes
      with it. No personal name or handle in repo content either way.
- [ ] The artwork GPL/MIT boundary is decided and written down: which files
      are GPL-3.0, which are MIT, provenance confirmed, the GPL text shipped
      if the artwork stays GPL, and the repo and zip saying so plainly.
      Until then the icon and banner SVGs are local-use only and no `.ico`
      is generated from them. See `docs/PACKAGING.md`.
- [ ] The FFmpeg supply model is resolved, the player's own FFmpeg or a
      pinned LGPL bundle, and `docs/NOTICES.md` says which one shipped. If
      bundled, the exact corresponding source and notices sit beside the
      release and the build is not nonfree.
- [ ] The looping encoder that ships, if any, is built from pinned MIT
      source with its commit, build hash, and full licence text recorded.
      Never CRI SDK tools, never an unknown binary.
- [ ] PySide6 and Qt LGPL obligations are checked against the real onedir
      folder, component by component, and the full dependency inventory in
      `docs/NOTICES.md` matches the folder that was actually zipped, licence
      texts included. The build script's licence TODO is closed, not
      carried.
- [ ] Credits are in the tool and the notices from the start: Claude for the
      design, Duet for the ideas the boards credit, the bundled fonts,
      Python, PySide6 and Qt, FFmpeg, the encoder candidate that shipped if
      any, and the CRI ADX no-endorsement line. No game data, no game art,
      unofficial fan project.

## The build and the zip

- [ ] `packaging/build-pins.txt` filled from the real build environment:
      Python, PySide6 wheels, Qt components and plugins, PyInstaller,
      FFmpeg shape, Windows versions, exact Studio commit. No line left
      UNPINNED. See `packaging/build-pins.example.txt`.
- [ ] First real PyInstaller run treated as a test of the spec and the build
      script, neither of which has ever run. Fonts and artwork seen loading
      in the frozen app, Qt plugins all present, no console window, the Qt
      window and not the old prototype.
- [ ] A real `packaging/encore-studio.ico`, after the artwork gate, and
      version info generated for the exact release version.
- [ ] Built onedir from a known commit, with the commit recorded. No
      one-file shape, no UPX, no packing, no obfuscation.
- [ ] The exact zip that will be published is the zip that was tested:
      extracted fresh, run from the extracted folder, on a machine shape a
      player would actually have, including one without Python, PySide6 or
      the bundled fonts installed. A build succeeding is not a test.
- [ ] Nothing private is inside: no local paths beyond what the tool itself
      shows, no saves, no game files, no test cards with real data, no
      credentials, no private mockup, no checkpoints or board files. Checked
      against the hashed inventory, file by file.
- [ ] SHA-256 computed from the final zip, after the last change to it, and
      published beside the release on the official release page, never only
      inside the zip.
- [ ] Release notes state plainly: unsigned v1, the hash and how to check
      it, the exact SmartScreen player text from `docs/PACKAGING.md` with no
      advice to disable anything and its button wording checked on real
      Windows, what v1 cannot do, and that updating means extracting the new
      folder while the Documents library stays where it is.

## After publishing, only on the owner's go

- [ ] The published download is fetched back and its SHA-256 checked against
      the published hash, so the page is proven to serve the tested file.
- [ ] Scanner false positives, if any, are reported to the vendor. Players
      are never told to disable SmartScreen or antivirus while waiting.
