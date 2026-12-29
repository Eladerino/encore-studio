"""Track titles (spec sections 2, 3 and 7.1): the jsrf-titles 1
format, the library master, staged regeneration inside the track
transactions, orphan pruning, and the title entry UI points.

Synthetic fixtures only, like the rest of the suite.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from helpers import has_ffmpeg, make_card, tone_adx_bytes

from encore_studio import Refusal
from encore_studio import titles
from encore_studio.titles import (
    ARTIST_NOTE, HONESTY_ENTRY, MASTER_NAME, STAGED_NAME, TRACKS_PAGE_LINE,
    TitlesTable, banner_preview, find_orphans, guess_title_artist,
    load_master, parse_titles_bytes, render_titles, save_master,
    set_entry, stale_sha_warnings, title_problem)

try:
    from PySide6.QtWidgets import QApplication, QLabel, QLineEdit
    HAVE_QT = True
except Exception:
    HAVE_QT = False


def table_with(*rows):
    table = TitlesTable()
    for row in rows:
        set_entry(table, *row)
    return table


class FormatTests(unittest.TestCase):
    def test_round_trip_byte_stable_all_fields(self):
        table = table_with(
            ("midnight_run.adx", "Midnight Run (City Mix)",
             "The Night Bus", "a" * 64),
            ("track01.adx", "Basement Dub"))
        raw = render_titles(table)
        back = parse_titles_bytes(raw)
        self.assertEqual(render_titles(back), raw)
        self.assertEqual(back.entries[0].title, "Midnight Run (City Mix)")
        self.assertEqual(back.entries[0].artist, "The Night Bus")
        self.assertEqual(back.entries[0].sha256, "a" * 64)
        self.assertEqual(back.entries[1].title, "Basement Dub")
        self.assertTrue(raw.startswith(b"jsrf-titles 1\n"))
        self.assertNotIn(b"\r", raw)
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))

    def test_unknown_keys_preserved_round_trip(self):
        raw = (b"jsrf-titles 1\n\n[track]\nfile=a.adx\ntitle=A\n"
               b"mood=late night\nrating=5\n")
        table = parse_titles_bytes(raw)
        self.assertEqual(table.entries[0].extra,
                         {"mood": "late night", "rating": "5"})
        out = render_titles(table)
        self.assertIn(b"mood=late night\n", out)
        self.assertIn(b"rating=5\n", out)
        self.assertEqual(render_titles(parse_titles_bytes(out)), out)

    def test_missing_version_refused(self):
        with self.assertRaises(Refusal):
            parse_titles_bytes(b"[track]\nfile=a.adx\ntitle=A\n")
        with self.assertRaises(Refusal):
            parse_titles_bytes(b"")

    def test_newer_version_refused_with_newer_studio_message(self):
        with self.assertRaises(Refusal) as ctx:
            parse_titles_bytes(b"jsrf-titles 2\n")
        self.assertIn("newer Encore Studio", str(ctx.exception))
        self.assertEqual(ctx.exception.code, "titles_version")

    def test_grammar_refusals_named_by_line(self):
        cases = [
            (b"jsrf-titles 1\nfile=a.adx\n", "line 2"),          # key first
            (b"jsrf-titles 1\n\n[track]\ntitle=A\n", "line 3"),  # no file=
            (b"jsrf-titles 1\n\n[track]\nfile=a.adx\n", "line 3"),  # no title=
            (b"jsrf-titles 1\n\n[track]\nfile=a.adx\ntitle=\n",
             "line 5"),                                          # empty title
            (b"jsrf-titles 1\n\n[track]\nfile=sub/a.adx\ntitle=A\n",
             "line 4"),                                          # separator
            (b"jsrf-titles 1\n\n[track]\nfile=noext\ntitle=A\n",
             "line 4"),                                          # name rules
        ]
        for raw, marker in cases:
            with self.subTest(marker=marker):
                with self.assertRaises(Refusal) as ctx:
                    parse_titles_bytes(raw)
                self.assertIn(marker, str(ctx.exception))

    def test_duplicate_folded_keys_refused_by_line(self):
        raw = (b"jsrf-titles 1\n\n[track]\nfile=Song.adx\ntitle=A\n"
               b"\n[track]\nfile=song.ADX\ntitle=B\n")
        with self.assertRaises(Refusal) as ctx:
            parse_titles_bytes(raw)
        self.assertIn("line 8", str(ctx.exception))

    def test_caps_at_the_boundaries(self):
        table = TitlesTable()
        for i in range(titles.MAX_ENTRIES):
            set_entry(table, f"t{i:02d}.adx", f"Title {i}")
        with self.assertRaises(Refusal):
            set_entry(table, "one-more.adx", "One More")
        # Replacing an existing entry at the cap is fine.
        set_entry(table, "t00.adx", "Renamed")
        self.assertEqual(len(table.entries), 64)

    def test_title_and_artist_byte_caps(self):
        self.assertIsNone(title_problem("x" * 191))
        self.assertIsNotNone(title_problem("x" * 192))
        # Multibyte counts bytes, not characters.
        self.assertIsNone(title_problem("é" * 95))       # 190 bytes
        self.assertIsNotNone(title_problem("é" * 96))    # 192 bytes
        self.assertIsNone(titles.artist_problem("x" * 95))
        self.assertIsNotNone(titles.artist_problem("x" * 96))
        raw = b"jsrf-titles 1\n\n[track]\nfile=a.adx\ntitle=" + b"x" * 192 + b"\n"
        with self.assertRaises(Refusal):
            parse_titles_bytes(raw)

    def test_over_256kb_table_refused_whole(self):
        big = b"jsrf-titles 1\n" + b"# pad\n" * (300 * 1024 // 6 + 1)
        self.assertGreater(len(big), titles.MAX_TABLE_BYTES)
        with self.assertRaises(Refusal):
            parse_titles_bytes(big)

    def test_crlf_parses_identically_to_lf(self):
        table = table_with(("a.adx", "Café Del Mar", "Art Ist", "b" * 64))
        lf = render_titles(table)
        crlf = lf.replace(b"\n", b"\r\n")
        self.assertEqual(render_titles(parse_titles_bytes(crlf)), lf)

    def test_utf8_non_ascii_round_trip_byte_exact(self):
        table = table_with(("a.adx", "Björk — Bachelorette (Íslensk)",
                            "Sigur Rós"))
        raw = render_titles(table)
        back = parse_titles_bytes(raw)
        self.assertEqual(back.entries[0].title,
                         "Björk — Bachelorette (Íslensk)")
        self.assertEqual(render_titles(back), raw)

    def test_preview_rules(self):
        # Entered title wins; fallback is the full filename verbatim,
        # .adx and underscores included (spec section 5).
        self.assertEqual(banner_preview("midnight_run.adx", "My Title"),
                         ("My Title", False))
        self.assertEqual(banner_preview("midnight_run.adx", ""),
                         ("midnight_run.adx", False))
        text, fallback = banner_preview("a.adx", "Café")
        self.assertEqual(text, "Café")
        self.assertTrue(fallback)

    def test_preview_composes_artist_dash_title(self):
        # The banner composition is "Artist - Title" (the game's own
        # publish form); an artist typed beside a title is part of
        # the shown name, never dropped from the preview.
        self.assertEqual(
            banner_preview("x.adx", "Test Song", "Test Artist"),
            ("Test Artist - Test Song", False))
        self.assertEqual(banner_preview("x.adx", "Test Song", ""),
                         ("Test Song", False))
        # An artist with no title is not stored (the table requires
        # a title), so the preview stays the filename fallback.
        self.assertEqual(banner_preview("x.adx", "", "Test Artist"),
                         ("x.adx", False))
        text, fallback = banner_preview("x.adx", "Song", "Björk")
        self.assertEqual(text, "Björk - Song")
        self.assertTrue(fallback)

    def test_guess_title_artist_splits_at_first_delimiter(self):
        # Brandon's four import names, Dec 28, 2026: every one is
        # "Title - Artist" form and every one splits.
        cases = {
            "AGUA - Bx'treme.adx": ("AGUA", "Bx'treme"),
            "Hair Dun Nails Dun - Color Plus.adx":
                ("Hair Dun Nails Dun", "Color Plus"),
            "Last Hoorah - KiloWatts.adx": ("Last Hoorah", "KiloWatts"),
            "Operator - GRRL.adx": ("Operator", "GRRL"),
            # First delimiter only: the rest belongs to the artist.
            "A - B - C.adx": ("A", "B - C"),
            # The extension never takes part, whatever its case.
            "Song - Artist.ADX": ("Song", "Artist"),
        }
        for leaf, expected in cases.items():
            with self.subTest(leaf=leaf):
                self.assertEqual(guess_title_artist(leaf), expected)

    def test_guess_title_artist_no_delimiter_no_split(self):
        self.assertEqual(guess_title_artist("Plain.adx"), ("Plain", ""))
        self.assertEqual(guess_title_artist("midnight_run.adx"),
                         ("midnight_run", ""))
        # A delimiter with an empty side is not a split.
        self.assertEqual(guess_title_artist("Song -.adx"), ("Song -", ""))
        self.assertEqual(guess_title_artist("- Artist.adx"),
                         ("- Artist", ""))

    def test_titles_copy_no_longer_denies_in_game_display(self):
        # Brandon, Dec 28, 2026: Encore reads the titles file and
        # shows title and artist in game (Android build). No Studio
        # surface may keep claiming the opposite.
        for copy in (HONESTY_ENTRY, ARTIST_NOTE, TRACKS_PAGE_LINE):
            with self.subTest(copy=copy[:30]):
                self.assertNotIn("title only", copy)
                self.assertNotIn("not shown in game", copy)
                self.assertNotIn("No released version", copy)
                self.assertNotIn("until the Encore update", copy)
                self.assertNotIn("won't appear in game", copy)
        self.assertIn("Artist - Title", ARTIST_NOTE)

    def test_stale_sha_warns_never_refuses(self):
        table = table_with(("a.adx", "A Title", "", "0" * 64))
        warnings = stale_sha_warnings(
            table, {titles.conflict_key("a.adx"): "f" * 64})
        self.assertEqual(len(warnings), 1)
        self.assertIn("title stays", warnings[0])
        self.assertEqual(table.entries[0].title, "A Title")
        self.assertEqual(stale_sha_warnings(
            table, {titles.conflict_key("a.adx"): "0" * 64}), [])

    def test_master_round_trip_and_empty_removes(self):
        with tempfile.TemporaryDirectory() as td:
            library = Path(td)
            table = table_with(("a.adx", "A"))
            save_master(library, table)
            self.assertTrue((library / MASTER_NAME).is_file())
            self.assertEqual(load_master(library).entries[0].title, "A")
            save_master(library, TitlesTable())
            self.assertFalse((library / MASTER_NAME).exists())


@unittest.skipUnless(has_ffmpeg(), "ffmpeg needed for synthetic ADX")
class StagingTests(unittest.TestCase):
    def setUp(self):
        from encore_studio import detect_layout
        self.td = tempfile.TemporaryDirectory()
        base = Path(self.td.name)
        self.root = base / "card"
        self.encore = make_card(self.root)
        self.library = base / "Documents" / "Encore Studio"
        self.layout = detect_layout(self.root, library_base=self.library)
        self.src = base / "incoming"
        self.src.mkdir()
        self.a = tone_adx_bytes(440, 1.0)
        self.b = tone_adx_bytes(660, 1.0)

    def tearDown(self):
        self.td.cleanup()

    def incoming(self, name, data):
        p = self.src / name
        p.write_bytes(data)
        return p

    @property
    def master_file(self):
        return self.library / MASTER_NAME

    @property
    def staged_file(self):
        return self.encore / "custom_tracks" / STAGED_NAME

    def install_with_title(self):
        from encore_studio import apply_plan, plan_install_tracks
        one = self.incoming("One.adx", self.a)
        plan = plan_install_tracks(
            self.layout, [one], titles={"One.adx": ("My Song", "Me")})
        self.assertTrue(plan.ok, plan.summary(self.layout))
        apply_plan(self.layout, plan)
        return plan

    def test_install_writes_master_and_staged_copy(self):
        self.install_with_title()
        master = load_master(self.library)
        self.assertEqual(master.entries[0].title, "My Song")
        self.assertEqual(master.entries[0].artist, "Me")
        self.assertTrue(self.staged_file.is_file())
        staged = titles.parse_titles_file(self.staged_file)
        self.assertEqual(staged.entries[0].title, "My Song")
        # The advisory hash was refreshed at restage to the card copy.
        import hashlib
        self.assertEqual(staged.entries[0].sha256,
                         hashlib.sha256(self.a).hexdigest())

    def test_no_titles_no_file_and_stale_copy_removed_in_transaction(self):
        from encore_studio import (apply_plan, plan_install_tracks,
                                    undo_last)
        # A stale staged copy from some earlier state.
        self.staged_file.write_bytes(
            render_titles(table_with(("ghost.adx", "Ghost"))))
        one = self.incoming("One.adx", self.a)
        plan = plan_install_tracks(self.layout, [one])
        self.assertTrue(plan.ok, plan.summary(self.layout))
        apply_plan(self.layout, plan)
        self.assertFalse(self.staged_file.exists())
        self.assertFalse(self.master_file.exists())
        # Undo restores the stale copy with the prior shape.
        undo_last(self.layout)
        self.assertTrue(self.staged_file.is_file())
        self.assertFalse((self.encore / "custom_tracks" / "One.adx").exists())

    def test_disable_keeps_master_enable_restages(self):
        from encore_studio import (apply_plan, plan_disable_tracks,
                                    plan_enable_tracks, plan_track_changes)
        self.install_with_title()
        apply_plan(self.layout, plan_disable_tracks(self.layout, ["One.adx"]))
        self.assertFalse(self.staged_file.exists())
        self.assertEqual(load_master(self.library).entries[0].title,
                         "My Song")
        apply_plan(self.layout, plan_track_changes(
            self.layout, enable=["One.adx"]))
        staged = titles.parse_titles_file(self.staged_file)
        self.assertEqual(staged.entries[0].title, "My Song")

    def test_reconvert_keeps_title_and_refreshes_sha(self):
        from encore_studio import apply_plan, plan_install_tracks
        self.install_with_title()
        two = self.incoming("One.adx", self.b)
        plan = plan_install_tracks(
            self.layout, [two], on_conflict="replace")
        self.assertTrue(plan.ok, plan.summary(self.layout))
        apply_plan(self.layout, plan)
        master = load_master(self.library)
        self.assertEqual(master.entries[0].title, "My Song")
        import hashlib
        self.assertEqual(master.entries[0].sha256,
                         hashlib.sha256(self.b).hexdigest())

    def test_rename_updates_file_atomically_and_undo_restores_both(self):
        from encore_studio import (apply_plan, plan_rename_track,
                                    undo_last)
        self.install_with_title()
        plan = plan_rename_track(self.layout, "One.adx", "Uno.adx")
        self.assertTrue(plan.ok, plan.summary(self.layout))
        files = plan.exact_files(self.layout)
        self.assertTrue(any(STAGED_NAME in f for f in files), files)
        self.assertTrue(any(MASTER_NAME in f for f in files), files)
        apply_plan(self.layout, plan)
        master = load_master(self.library)
        self.assertEqual(master.entries[0].file, "Uno.adx")
        self.assertEqual(master.entries[0].title, "My Song")
        staged = titles.parse_titles_file(self.staged_file)
        self.assertEqual(staged.entries[0].file, "Uno.adx")
        undo_last(self.layout)
        master = load_master(self.library)
        self.assertEqual(master.entries[0].file, "One.adx")
        self.assertTrue((self.encore / "custom_tracks" / "One.adx").exists())

    def test_rename_with_new_title_and_clear(self):
        from encore_studio import apply_plan, plan_rename_track
        self.install_with_title()
        plan = plan_rename_track(self.layout, "One.adx", "Uno.adx",
                                 title="New Name", artist="New Artist")
        self.assertTrue(plan.ok, plan.summary(self.layout))
        apply_plan(self.layout, plan)
        entry = load_master(self.library).entries[0]
        self.assertEqual((entry.file, entry.title, entry.artist),
                         ("Uno.adx", "New Name", "New Artist"))
        plan = plan_rename_track(self.layout, "Uno.adx", "One.adx",
                                 title="")
        self.assertTrue(plan.ok, plan.summary(self.layout))
        apply_plan(self.layout, plan)
        self.assertEqual(load_master(self.library).entries, [])
        self.assertFalse(self.staged_file.exists())
        self.assertFalse(self.master_file.exists())

    def test_remove_library_track_removes_entry_same_operation(self):
        from encore_studio import (apply_plan, plan_disable_tracks,
                                    plan_remove_library_tracks)
        self.install_with_title()
        apply_plan(self.layout, plan_disable_tracks(self.layout, ["One.adx"]))
        plan = plan_remove_library_tracks(self.layout, ["One.adx"])
        self.assertTrue(plan.ok, plan.summary(self.layout))
        apply_plan(self.layout, plan)
        self.assertFalse(self.master_file.exists())

    def test_orphan_listed_on_scan_pruned_at_apply_with_review(self):
        from encore_studio import (apply_plan, plan_install_tracks,
                                    titles_scan)
        self.install_with_title()
        # An orphan appears in the master (hand edit of the master).
        table = load_master(self.library)
        set_entry(table, "ghost.adx", "Ghost")
        titles.write_titles_file(table, self.master_file)
        scan = titles_scan(self.layout)
        self.assertEqual([e.file for e in scan["orphans"]], ["ghost.adx"])
        # The scan itself pruned nothing.
        self.assertEqual(len(load_master(self.library).entries), 2)
        two = self.incoming("Two.adx", self.b)
        plan = plan_install_tracks(self.layout, [two])
        self.assertTrue(any("ghost.adx" in w for w in plan.warnings),
                        plan.warnings)
        apply_plan(self.layout, plan)
        self.assertEqual([e.file for e in load_master(self.library).entries],
                         ["One.adx"])

    def test_hand_edited_card_copy_is_drift_and_next_apply_overwrites(self):
        from encore_studio import (apply_plan, plan_install_tracks,
                                    titles_scan)
        self.install_with_title()
        self.staged_file.write_bytes(
            render_titles(table_with(("One.adx", "Hand Edit"))))
        scan = titles_scan(self.layout)
        self.assertTrue(scan["drift"])
        two = self.incoming("Two.adx", self.b)
        plan = plan_install_tracks(
            self.layout, [two], titles={"Two.adx": ("Second", "")})
        self.assertTrue(any("edited by hand" in w for w in plan.warnings),
                        plan.warnings)
        apply_plan(self.layout, plan)
        staged = titles.parse_titles_file(self.staged_file)
        by_file = {e.file: e.title for e in staged.entries}
        self.assertEqual(by_file, {"One.adx": "My Song",
                                   "Two.adx": "Second"})

    def test_stale_sha_on_scan_warns_and_title_stays(self):
        from encore_studio import titles_scan
        self.install_with_title()
        table = load_master(self.library)
        table.entries[0].sha256 = "0" * 64
        titles.write_titles_file(table, self.master_file)
        scan = titles_scan(self.layout)
        self.assertEqual(len(scan["warnings"]), 1)
        self.assertEqual(scan["entries"][0].title, "My Song")

    def test_titles_never_touch_saves_options_or_nro(self):
        from helpers import tree_snapshot
        before = {k: v for k, v in tree_snapshot(self.encore).items()
                  if k.startswith("save") or k in
                  ("options.txt", "jsrf-encore.nro")}
        self.install_with_title()
        after = {k: v for k, v in tree_snapshot(self.encore).items()
                 if k.startswith("save") or k in
                 ("options.txt", "jsrf-encore.nro")}
        self.assertEqual(before, after)


@unittest.skipUnless(HAVE_QT, "PySide6 absent")
class TitleUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self):
        from encore_studio import qt_app as qa
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return qa, qa.StudioWindow(library_dir=Path(tmp.name))

    def test_tracks_page_carries_the_settled_line_verbatim(self):
        qa, win = self.window()
        win.go("tracks")
        texts = [w.text() for w in win.findChildren(QLabel)]
        self.assertIn(titles.TRACKS_PAGE_LINE, texts)

    def test_rename_page_has_title_artist_preview_and_honesty(self):
        qa, win = self.window()
        from encore_studio.titles import TitlesTable, save_master
        # A layout with one library track and an entered title.
        import tempfile as tf
        base = Path(tf.mkdtemp())
        self.addCleanup(lambda: None)
        encore = make_card(base / "card")
        library = base / "lib"
        (library / "tracks").mkdir(parents=True)
        (library / "tracks" / "One.adx").write_bytes(
            tone_adx_bytes(440, 1.0) if has_ffmpeg() else b"\x00" * 200)
        table = TitlesTable()
        set_entry(table, "One.adx", "Entered Title", "Some Artist")
        save_master(library, table)
        win2 = qa.StudioWindow(card_path=base / "card", library_dir=library)
        self.addCleanup(win2.close)
        import time
        deadline = time.time() + 10
        while time.time() < deadline:
            self.app.processEvents()
            if win2._scan_get("tracks")[0] == "ready":
                break
            time.sleep(0.01)
        entry = next(e for e in win2._entries() if e.name == "One.adx")
        win2._open_rename(entry)
        self.assertEqual(win2._f_title.text(), "Entered Title")
        self.assertEqual(win2._f_artist.text(), "Some Artist")
        texts = [w.text() for w in win2.findChildren(QLabel)]
        self.assertIn(titles.HONESTY_ENTRY, texts)
        self.assertTrue(any("Entered Title" in t for t in texts))
        # Editing the title does not rename the file field.
        win2._f_title.setText("Other Title")
        self.assertEqual(win2._f_rename.text(), "One.adx")
        win2._f_title.setText("Café")
        texts = [w.text() for w in win2.findChildren(QLabel)]
        self.assertTrue(any(titles.FALLBACK_FONT_NOTE in t for t in texts),
                        texts)

    def test_convert_page_has_title_artist_preview_and_honesty(self):
        qa, win = self.window()
        win.go("convert")
        self.assertTrue(hasattr(win, "_f_convert_title"))
        self.assertTrue(hasattr(win, "_f_convert_artist"))
        texts = [w.text() for w in win.findChildren(QLabel)]
        self.assertIn(titles.HONESTY_ENTRY, texts)
        win._f_convert_title.setText("")
        texts = [w.text() for w in win.findChildren(QLabel)]
        self.assertTrue(any(t.endswith(".adx") or ".adx" in t
                            for t in texts if t), texts)


if __name__ == "__main__":
    unittest.main()
