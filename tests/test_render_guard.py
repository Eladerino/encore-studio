"""The render guard: no page builder can trap the window (Dec 28,
2026 full review, Blocker 2 + S10 + S11).

The trap that caught Brandon on the flow Done step was structural:
go() flips the page before render(), render() called the page
builder before setCentralWidget, and the packaged excepthook
answered a builder raise by scheduling the same render again. One
KeyError therefore froze the old page on screen with every exit
leading back into the raise. These tests pin the family closed:

  * a builder that raises substitutes a plain error page; render()
    itself never raises, however often it is called;
  * the excepthook gets one guarded retry at most, then paints the
    static error page directly instead of scheduling forever;
  * the Graffiti shelves ride the scan snapshot, and a design file
    deleted between listing, inspection and stat is a shelf entry
    that says so, in the core reader and in the no-folder fallback;
  * the state-keyed dicts in the page builders (track state, rename
    state, checklist status, package-list state, pack state) fall
    back honestly on a state the core of the future might emit,
    instead of raising KeyError into the render.

Adapted from the review's executed proofs
(work/review-proofs-C/proof_01..03), which all demonstrate the
failures against the pre-fix tree.

Qt tests skip cleanly where PySide6 is absent.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from helpers import make_card

try:
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except Exception:
    HAVE_QT = False


def _wait_for(test, predicate, what, timeout=20.0):
    app = QApplication.instance()
    deadline = time.time() + timeout
    while not predicate() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    test.assertTrue(predicate(), f"timed out waiting for {what}")


class _Excepthook:
    """Record slot exceptions instead of swallowing them, the way
    the packaged app's hook does: a raise inside a click or a timer
    must fail the test, not vanish into a log line."""

    def __enter__(self):
        self.seen = []
        self._old = sys.excepthook
        sys.excepthook = lambda et, v, tb: self.seen.append(
            (et.__name__, str(v)))
        return self

    def __exit__(self, *exc):
        sys.excepthook = self._old
        return False


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class RenderGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _window(self, target=None, library=None):
        from encore_studio import qt_app as qa
        qa.install_app_style(self.app)
        win = qa.StudioWindow(
            card_path=str(target) if target else None,
            library_dir=library or Path(tempfile.mkdtemp()))
        self.addCleanup(win.close)
        win.resize(1440, 900)
        win.show()
        self.app.processEvents()
        return win

    # ------------------------------------------------ proof_01 family
    def test_builder_raise_substitutes_error_page(self):
        from encore_studio.qt_app import StudioWindow
        win = self._window()
        old_central = win.centralWidget()
        real = StudioWindow._tracks

        def boom(self):
            raise KeyError("Card")

        StudioWindow._tracks = boom
        try:
            with _Excepthook() as hook:
                win.go("tracks")  # must not raise, in the click path
                self.app.processEvents()
                win.render()      # nor however often it is retried
                win.render()
                self.app.processEvents()
        finally:
            StudioWindow._tracks = real
        self.assertEqual(hook.seen, [])
        self.assertEqual(win.page, "tracks")
        self.assertTrue(win.error)
        # The old page is gone: the substitute error page was painted.
        self.assertIsNot(win.centralWidget(), old_central)
        # And the window is not trapped: another tab renders fine.
        with _Excepthook() as hook:
            win.go("card")
            self.app.processEvents()
        self.assertEqual(hook.seen, [])
        self.assertEqual(win.page, "card")

    def test_excepthook_retries_once_then_static_page(self):
        from encore_studio import qt_app as qa
        from encore_studio.qt_app import StudioWindow
        win = self._window()
        real = StudioWindow._tracks

        def boom(self):
            raise KeyError("Card")

        StudioWindow._tracks = boom
        old_hook = sys.excepthook
        qa._install_excepthook(win)
        try:
            # First failure: one scheduled re-render, which lands on
            # the substitute error page instead of raising back.
            sys.excepthook(KeyError, KeyError("Card"), None)
            self.app.processEvents()
            self.assertIsNotNone(win.centralWidget())
            self.assertTrue(win.error)
            # Second failure with no successful render between: the
            # hook paints the static page directly and schedules
            # nothing, so the cycle cannot feed itself.
            before = win.centralWidget()
            sys.excepthook(KeyError, KeyError("Card"), None)
            self.app.processEvents()
            self.assertIsNot(win.centralWidget(), before)
        finally:
            sys.excepthook = old_hook
            StudioWindow._tracks = real
        # A successful render clears the strikes for the next error.
        win.go("card")
        self.app.processEvents()
        self.assertEqual(win._hook_strikes, 0)

    # ------------------------------------------------ proof_03 family
    def _seed_scan(self, win, data):
        win._scan_cache = {"key": (win.layout, None), "data": data}

    def test_unknown_track_state_renders_a_row(self):
        base = Path(tempfile.mkdtemp())
        make_card(base / "card")
        win = self._window(base / "card", base / "lib")
        entry = SimpleNamespace(
            name="future-state.adx", path=__file__, active_path=None,
            state="archived", reason="written by a newer Studio",
            size=10)
        row = win._track_row(entry)  # KeyError before the fix
        self.assertIsNotNone(row)

    def test_unknown_states_render_everywhere(self):
        from encore_studio.mods import Pack, PackFile
        base = Path(tempfile.mkdtemp())
        make_card(base / "card")
        win = self._window(base / "card", base / "lib")
        line = SimpleNamespace(id="nro", title="Encore app",
                               status="mystery", detail="a detail")
        summary = SimpleNamespace(state="mystery", version="",
                                  detail="a detail", result=None,
                                  rows=lambda: [])
        entry = SimpleNamespace(name="X - Y.adx", state="archived",
                                reason="")
        pack = Pack(name="made-pack", library=base / "lib",
                    card=None,
                    library_files=(PackFile(
                        rel="Media/Mark/TEX/grf_0_1.prs",
                        path=base / "x.prs", size=3),),
                    card_files=(), state="mystery")
        self._seed_scan(win, {
            "checklist": ("ready", [line]),
            "manifest": ("ready", summary),
            "tracks": ("ready", [entry]),
            "packs": ("ready", [pack]),
            "overlaps": ("ready", {})})
        # Checklist status + package-list state fallbacks.
        win._card_checklist()
        # Rename page state fallback.
        win.rename_for = "X - Y.adx"
        win.rename_name = "X - Y.adx"
        win.rename_title = ""
        win.rename_artist = ""
        win._rename()
        # Pack state fallbacks, Graffiti "made" list and Mods rows.
        win._made_pack_rows()
        win._mods_rows()

    # ------------------------------------------------ proof_02 family
    def _vanishing_png(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        png = folder / "vanishing.png"
        png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 64)
        return png

    def _deleting_inspect(self, graffiti):
        real = graffiti.inspect_png

        def deleting(path):
            result = real(path)
            Path(path).unlink()
            return result

        return deleting

    def test_shelf_reader_survives_a_vanishing_design(self):
        from encore_studio import detect_layout
        import encore_studio.graffiti as graffiti
        base = Path(tempfile.mkdtemp())
        make_card(base / "card")
        layout = detect_layout(base / "card", library_base=base / "lib")
        png = self._vanishing_png(layout.library_dir / "graffiti" / "m")
        real = graffiti.inspect_png
        graffiti.inspect_png = self._deleting_inspect(graffiti)
        try:
            shelves = graffiti.list_graffiti_shelves(layout)
        finally:
            graffiti.inspect_png = real
        entry = next(e for sh in shelves for e in sh.entries
                     if e.name == png.name)
        self.assertFalse(entry.ok)
        self.assertIn("went away", entry.reason)

    def test_no_folder_fallback_survives_a_vanishing_design(self):
        from encore_studio import qt_app as qa
        import encore_studio.graffiti as graffiti
        library = Path(tempfile.mkdtemp())
        self._vanishing_png(library / "graffiti" / "m")
        win = self._window(None, library)
        self.assertIsNone(win.layout)
        deleting = self._deleting_inspect(graffiti)
        real_qa, real_g = qa.inspect_png, graffiti.inspect_png
        qa.inspect_png = deleting
        graffiti.inspect_png = deleting
        try:
            win._graffiti()  # FileNotFoundError before the fix
        finally:
            qa.inspect_png, graffiti.inspect_png = real_qa, real_g

    def test_graffiti_page_renders_from_the_snapshot(self):
        base = Path(tempfile.mkdtemp())
        make_card(base / "card")
        win = self._window(base / "card", base / "lib")
        shelf = win.layout.library_dir / "graffiti" / "s"
        self._vanishing_png(shelf)
        win._scan_cache = None
        with _Excepthook() as hook:
            win.go("graffiti")
            _wait_for(self,
                      lambda: win._scan_get("shelves")[0] == "ready",
                      "the shelves snapshot")
            self.app.processEvents()
        self.assertEqual(hook.seen, [])
        self.assertEqual(win.page, "graffiti")
        state, shelves = win._scan_get("shelves")
        self.assertEqual(state, "ready")
        names = [e.name for sh in shelves for e in sh.entries]
        self.assertIn("vanishing.png", names)


if __name__ == "__main__":
    unittest.main()
