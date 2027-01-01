# Encore Studio user guide and troubleshooting

Pre-release draft, Dec 17, 2026. Encore Studio has not been published, has
never been tested on a real card or a console, and this guide describes only
behaviour verified desk-side on synthetic folders. Screens and wording are
still moving, so where this guide and the window disagree, the window is the
newer of the two and this guide needs the correction. Nothing here is a
promise that a change will work in game.

Encore Studio is a mod stager and sound converter for JSRF Encore. It does
not launch the game, inject anything, patch the program, or run mod code. It
has no account and no telemetry. It never supplies,
downloads, or searches for a game. You supply your own game and your own
music. The only thing Studio ever downloads is the two free tools
(FFmpeg and vgmstream-cli), and only when you ask it to, in
Settings > Tools. Unofficial fan project, no game data.

## What it cannot do

Read this first, because the honest list is long.

- It cannot install Encore. It works with an existing `switch/jsrf-encore/`
  folder only. If that folder is not there, it stops and explains.
- It cannot update Encore or itself. Manual update instructions are in
  About, and you follow them outside Studio.
- Looping and long joined tracks have not been played on a Switch yet.
  Studio writes standard ADX loop points and says so in the app; if a loop
  sounds wrong in Encore, convert or join again with Play once. There is no
  loudness control.
- Mod packs (graffiti and songs) need an Encore build with mod support, and
  have not been played on a Switch yet. Packs count from the next time
  Encore starts.
- There are no presets. Studio copies your saves to
  the PC before every change, but it does not put them back for you: that
  is a few steps by hand, written out on the Backups page.
- It cannot tell whether your game is the supported version, that an install
  is authentic or safe, or that a mod will work in game. The package check
  says files match the package they came in, and nothing stronger.
- Undo can refuse. A per-change backup is not a full restore point.

## Starting

The window starts empty and touches no drive or card until you choose a
folder. There is no drive scan. Choose the SD root, `switch/`, or
`switch/jsrf-encore/` itself. A folder that is none of those is refused with
a reason, and nothing is written.

You can also choose an Encore install folder off the Switch: the folder
that holds `game/`, `save/` and `options.txt` together, such as a Windows
install folder, or a phone or Mac install folder you can reach as files.
Studio stages the same tracks and mods into it. The checklist shows the
Windows engine file where there is one; a phone or Mac copy has no program
file for Studio to show, and the checklist says so as a warning, not a
failure.

If only the old `switch/jsrf-unleashed/` folder is present, Studio does not
rename, move, or merge it. Start Encore once so the port brings the game,
saves, and settings over itself, then come back.

Your library lives on this PC, under Documents/Encore Studio by default, not
on the card. The library keeps the master copy and the card holds the active
copy, so disabled tracks take PC space rather than card space. A card seen
on a second computer without the library shows its tracks as unmanaged.
Studio never assumes a missing library means the card should be emptied.

## The checklist

The Card screen shows what Studio found: the Encore folder, the package
check where a manifest is present, your own game by presence, names, counts
and sizes only, and free space on the card and the PC separately. Your game
is never read or hashed. An unknown package hash means a build this Studio
version does not know, not corrupt and not unsafe.

If `custom_tracks` is missing inside an existing Encore folder with the NRO
present, Studio can offer to create that one folder, through Review, with a
preview. That is the whole repair. It does not create an install, supply an
NRO, create or unpack a game, overwrite options, or delete stray files.

When exactly one disc image is found, Studio warns about space for Encore's
own unpacking. That warning is a labelled heuristic with no figure attached,
and Studio itself never unpacks a game.

## Tracks

Active tracks sit flat in `switch/jsrf-encore/custom_tracks/`. Only valid,
listable ADX tracks count toward Encore's 64. Non-ADX files and invalid or
overlong ADX files take no slot, and invalid ones are shown separately as
skipped. Names are at most 95 bytes including the extension, and the banner
name in game is the filename. Past 64 valid tracks, which ones Encore lists
follows arbitrary card directory order, not the alphabet, so 64 or fewer is
the safe rule if every track must be selectable.

Toggling a track queues a change. Nothing is written until Review. Review
shows the exact files, the copies and records involved, space per volume,
and any refusals, before you apply. Enabling copies from the PC library to
the card and reads the hash back. That is written and read back, not verified
on the card: a hash read right after a write may only prove what the
operating system cache returned. Disabling removes the card copy only after
the library copy and the per-change backup match their recorded hashes at
check time.

Hand-placed tracks stay visible and marked unmanaged. Renaming a track, in
Studio or by hand, can orphan a district assignment, which is kept by
filename.

## Convert

Conversion needs FFmpeg. Studio bundles none: it uses `ffmpeg` on PATH,
a file you pick with Choose FFmpeg on the Convert screen (Studio
checks the pick by running it before trusting it), or the pinned copy
Studio can download for you in Settings > Tools when you press the
button there. With no FFmpeg the Convert screen says so plainly, with
a Set up tools button, and conversion stays unavailable.

Converted tracks loop by default. FFmpeg makes the ADX audio, then Studio
writes the loop points into the header itself: from the point you pick
(0 loops the whole song) to the end. Studio rounds the loop point to the
nearest earlier 32 samples. Choose Play once instead and the song plays
once, then the area goes quiet until the next track is picked; Studio asks
you to confirm that choice. Tracks shows Loops or Plays once for every ADX
file, read from its header. There is no loudness control and no loudness
claim. Studio checks its own output header and fails loudly on a mismatch.

## Join songs

Join songs, on the Tracks tab, crossfades 2 to 40 of your songs into one
track, in the order you set, with a crossfade of 0 to 12 seconds. You can
use ADX tracks as well as ordinary audio. The result loops back to the
first song by default, or plays once. It is one entry in Encore's music
menu, named after the file, with no skip inside it. A joined track can be up
to 30 minutes for now, because long ones have not been played on a Switch
yet. It goes into your PC library like a converted song; turn it on to copy
it to the card.

## Mods

An Encore build with mod support reads a `mods` folder beside its game
folder (`switch/jsrf-encore/mods`). Each folder inside is a pack that mirrors
the game's own layout, so `mods/My songs/Media/Z_ADX/BGM/concept.adx` plays
in place of the stock song `concept`. The game folder is never changed, and
taking a pack off brings the stock file back. Where two packs carry the same
file, the later pack in name order wins, and Studio names the winner.
Encore makes the `mods` folder the first time it starts; Studio will not
create it.

This is new. It has not been played on a Switch yet, and packs count from
the next time Encore starts, not mid-game.

- **Make graffiti.** Select a design on a shelf, press Make graffiti and pick
  the stock graffiti it should stand in for. Studio writes the game's
  texture (DXT3) and preview (TGA) for that slot into the pack `My graffiti`
  on your PC. Art that is not the slot's size is scaled to fit, keeping its
  shape, on a clear background. Art with no transparent pixels shows as a
  solid rectangle, and Studio says so. Canvas sizes come from the community
  graffiti tool's documented table, which has not been checked on a Switch
  yet. If your game's own file for a slot is a different size from what
  that table makes, Studio names the slot and will not write graffiti for it.
- **Replace a song.** Pick a stock song, your own audio file, and whether it
  loops the whole song or plays once, then the name and artist for JSRF
  Encore to show when it plays (the name starts as your file's name). Studio
  converts it with FFmpeg into the pack `My songs` and writes the name in a
  small text file beside it, for Encore's NOW PLAYING banner and the Deck
  HUD's tape; showing it has not been checked on a Switch yet. Leave the name
  empty and the file is removed, so Encore shows the pack's name. The tape
  draws capitals, numbers and a little punctuation, and Studio says which of
  your characters it will leave as gaps.
- **Put on card** copies a pack to the card behind Review, with backups and
  undo like every other change. **Take off card** removes it the same way.

Studio lists stock graffiti and songs from your game folder by file name
and size only. Mod files never count toward the 64 custom tracks.

## Character stats

**Character stats**, on Mods, has the numbers behind each character: stamina
and cans, speeds, jump time, how hard they fall, turning, how near a rail has
to be, and what each kind of hit takes. **Advanced** has the finer ones:
slopes, the air, half-pipes, walls, and moving with the invincible item.

Type a number, or empty the box for the game's own. What you changed is
yellow, with the game's number beside it. Numbers you have typed stay while
you look at other pages, until you save them, drop them, choose another folder
or close Studio. **All as in the game** puts one character back.

**Save to my pack** reads the character's file in your game folder and writes
a changed copy into the pack `My characters` on your PC. This is the only
part of Studio that opens your game's files, and it never writes to the game
folder. Put the pack on under Mods, like any other. The copies are files from
your own game, so keep the pack for yourself.

The height of a jump, and how long a boost or a wallride lasts, are in the
game's program and the same for everyone, so they are not here.

This needs an Encore build that lets mod packs change characters. Without it
the game goes on reading its own stored copy of every character it has loaded
before. It has not been tried in the game yet.

## Graffiti shelves

Individual PNGs on SS, S, M, L, and XL shelves that you choose, previews on a
checkerboard and plain dark and light backgrounds, and transparency checks.
Shelves keep your art on the PC; nothing on a shelf reaches the game until
you make it into graffiti. Your originals are never changed.

## Backups and undo

Every applied change keeps per-change backups of files it planned to replace
or remove, and a journal record, on the PC. Undo covers the most recent
undoable recorded change, only the files recorded for that change, and only
when its safety checks still pass. It does not target saves.

## Save copies

Before every change it makes to the card, and before every undo, Studio
copies your saves (`switch/jsrf-encore/game/UDATA`) and Encore's settings
file to the PC, under `save-copies` in your library. It reads every copied
file back, and if the copy fails the change does not start. Copy my saves
now on the Backups page makes one any time. Studio never writes saves to the
card. To put a copy back: turn the Switch off, put the SD card in your PC,
open the copy with Show, and copy its UDATA folder over
`switch/jsrf-encore/game/UDATA` (and its settings file over
`switch/jsrf-encore/settings` if you want your settings back too).
Studio does not delete old save copies; remove ones you no longer want
yourself.

If Studio finds an interrupted or damaged record, it blocks writes and says
so first. It does not offer automatic recovery it cannot do.

## Troubleshooting

**It refuses the folder.** The folder is not an SD root, `switch/`, or an
existing `switch/jsrf-encore/`, or only the old folder is present. Read the
reason in the window. Studio will not create an Encore folder to get around
it, and installing Encore is outside Studio.

**A track does not count, or shows as invalid.** Only valid, listable ADX
counts toward the 64. Check the name is at most 95 bytes including `.adx`,
and that the file is a real ADX and not something renamed. Studio shows
skipped files separately rather than counting them quietly.

**More than 64 tracks and the wrong ones list.** That is the card's directory
order, not the alphabet, and Studio cannot promise which 64 survive. Disable
tracks until 64 or fewer valid ones remain.

**Drift, or a change refuses because files changed.** The card is the truth
and the library is a claim about it. If a card copy was hand-edited, moved,
or removed since Studio last checked, Studio shows the drift and refuses
rather than overwriting it silently. Look at the named files, decide which
copy you want, and make the card and library agree by hand if you meant the
hand edit. Other programs changing files can be detected by checks, not
prevented.

**Undo refuses.** Recorded files or backups are missing or do not match, an
interrupted record blocks it, or the card cannot be accepted as the same
card. Undo refuses before writing in those cases. There is no one-click undo
guarantee, and forcing it is not offered.

**An interrupted or damaged record blocks everything.** A change was cut off,
or a record is torn or missing where Studio can tell. Writes stay blocked
until the record is dealt with. Per-machine records cannot report a change
made on another computer, so a clean record here is not proof about a card
another PC wrote.

**No FFmpeg.** Conversion is unavailable and the rest of Studio still works.
Open Settings > Tools (under About & Help) and press Download and
install, or choose an FFmpeg file you already have. The download offer
pops up on its own only once, the first time Studio starts with a tool
missing; whatever you answer there, the standing place for it is
Settings > Tools. The download is offered on Windows: Studio's pinned
copies are Windows builds, so on a Mac or Linux there is no Download
button and the Tools page says to install the tools with your package
manager or choose your own copies instead.

**The converted track plays once, then silence.** It was converted with Play
once. Tracks says Loops or Plays once for each file. Convert it again with
Loop the song, which is the default.

**It says the change will not fit.** Card and PC space are checked separately,
when the plan is made and again when it is applied. Exact file bytes can miss
clusters, metadata, quotas, and other programs writing at the same time, so
Studio can say a change will not fit on the numbers it can see. It cannot
guarantee that a change will fit.

**The window is taller than the screen, or the footer hides behind the
taskbar.** Seen desk-side at desktop scaling: the design size is 1440 by 900
logical pixels. The window resizes, lists scroll, and the action bar stays
pinned, so resize it smaller. Display scaling behaviour is not yet proven
across real Windows setups.

**The lettering looks plain.** The bundled Inter and Sedgwick Ave Display
fonts failed to load and the window fell back to an installed sans. About
says which fonts are in use. In a packaged build that would mean the folder
was not kept together, or a packaging fault worth reporting with the About
text.

**Windows SmartScreen warns about the download.** V1 is unsigned, so that
warning is expected, and it is also what a tampered copy would show. Check
the SHA-256 published beside the official release before extracting anything,
and never disable SmartScreen or antivirus. The exact walkthrough is in
`docs/PACKAGING.md` and will be in the release notes.

**Removing the card.** Studio does not eject the card and never claims an
eject succeeded. Close Studio, then use the operating system's own safe
removal, and wait for it to say the card can come out. A pulled card can
damage a filesystem no matter what any tool promised, and no wording here
promises saves survive one.

## Reporting a problem

Say what you chose, what the window said word for word, and what you expected.
Counts, file names you are happy to share, and the About text help. Do not
send game files, saves, or personal paths. Studio has no telemetry, so
nothing is reported for you.
