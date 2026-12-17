"""Encore Studio desktop window.

This is the view, and only the view. Every real decision (folder
detection, the checklist, ADX and PNG checks, dry-run plans, journalled
changes) lives in the UI-free core beside this file, which is tested on
its own.

Toolkit, stated plainly: the confirmed stack is Python plus PySide6, but
PySide6 is not installed on the machine this first runs on, so today's
view is standard-library Tkinter with no dependencies at all. Because
the core is UI-free, a PySide6 view can replace this file later without
touching the core. Nothing here should grow core logic of its own.

Safety shape of the window:

- It starts empty. No drive, card or folder is guessed, scanned or
  touched until the user picks one in a folder dialog.
- Every write goes through a core dry-run plan first. The review dialog
  shows the plan summary, the exact files and every refusal, and Apply
  exists only when the plan is ok. Undo has no dry-run in the core yet,
  so its button is visibly disabled rather than wired unreviewed.
- Refusals and unexpected errors land in the status bar and a dialog.
  They never close the window.

Design base: Claude's Encore Studio canvas and the Encore Graffiti and
B-side/Deck direction (dark ground, yellow, cyan, pink, slanted tabs).
Tkinter cannot match those boards pixel for pixel; it follows their
colours and shape rather than inventing a different look.
"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from .adx import MAX_ACTIVE_TRACKS, is_listable_adx, verify_adx
from .common import (JOINED_TRACKS_GATED, MANUAL_UPDATE_ABOUT_TEXT,
                     Refusal, human_bytes)
from .detection import checklist, detect_layout
from .graffiti import PREP_LABEL, inspect_png
from .transactions import (apply_missing_folder_repair, apply_plan,
                           list_tracks, plan_disable_tracks,
                           plan_enable_tracks, plan_install_tracks,
                           plan_missing_folder_repair, startup_status)

# ---------------------------------------------------------------- theme
BG = "#101016"
GROUND = "#0a0a0e"
PANEL = "#1c1d25"
PANEL_2 = "#22232c"
PANEL_3 = "#2a2b35"
BORDER = "#3a3c46"
TEXT = "#f8f8f2"
SOFT = "#d4d7e0"
MUTED = "#9a9daa"
FAINT = "#787b88"
YELLOW = "#ffe646"
ORANGE = "#f6ac00"
CYAN = "#7ceeff"
BLUE = "#10ace2"
PINK = "#ff5fa2"
RED = "#ff4d5e"
INK = "#09090c"

FONT = "Segoe UI"
F_TITLE = (FONT, 26, "bold italic")
F_H1 = (FONT, 17, "bold italic")
F_H2 = (FONT, 12, "bold")
F_TAB = (FONT, 12, "bold italic")
F_BODY = (FONT, 11)
F_BODY_B = (FONT, 11, "bold")
F_SMALL = (FONT, 10)
F_SMALL_B = (FONT, 10, "bold")
F_MONO = ("Consolas", 10)

TABS = (("card", "CARD", YELLOW), ("tracks", "TRACKS", CYAN),
        ("graffiti", "GRAFFITI", PINK), ("about", "ABOUT", SOFT))

STATUS_STYLE = {
    "pass": ("PASS", CYAN),
    "warning": ("CHECK", YELLOW),
    "fail": ("STOP", RED),
}

ABOUT_SECTIONS = (
    ("WHAT THIS IS",
     "A friendly mod stager for JSRF Encore. Mod stager first, never "
     "technically a loader: it does not launch the game, inject "
     "anything, patch the program, or run mod code. Offline, no "
     "account, no telemetry. Players supply their own game and their "
     "own music. Unofficial fan project, no game data, not endorsed "
     "by or affiliated with the owners of the game it works beside."),
    ("HONEST STATUS",
     "Experimental and unproven. The core under this window is tested "
     "with synthetic data only. It has not been console tested, and "
     "Windows, FAT32 and exFAT cards, synced or network libraries, "
     "pulled cards, power loss and device caches are unproven. There "
     "is no full restore point and no one-click undo guarantee. Keep "
     "your own backup of anything you care about."),
    ("UPDATING JSRF ENCORE", MANUAL_UPDATE_ABOUT_TEXT),
    ("WHAT V1 DOES NOT DO",
     "No fresh install: Studio works with an existing Encore folder "
     "only, with bounded missing-folder repair inside it, and never "
     "creates an install, an NRO or a game. No save restore. No "
     "presets. No loudness control. No graffiti pack import. No "
     "holding folder. No updater, and no release-file writes: the "
     "update note above is instructions only. Custom graffiti is "
     "prep only, because Encore cannot import it yet. Loose-file mods "
     "do not exist yet. A non-looping track plays once, then silence."),
    ("JOINED TRACKS", JOINED_TRACKS_GATED),
    ("THIS WINDOW",
     "The confirmed stack is Python plus PySide6 with a UI-free tested "
     "core. PySide6 is not installed on this machine yet, so today's "
     "window is a standard-library Tkinter view over that same core, "
     "with no extra dependencies. The PySide6 view can replace it "
     "later without changing the core. Audio conversion, undo and "
     "keeping graffiti originals in the PC library exist in the core "
     "in various states but are not wired into this window yet; "
     "anything not wired is labelled, never faked."),
    ("CREDITS",
     "Claude, for the Encore Studio canvas and the Encore Graffiti "
     "and B-side/Deck design direction this window follows. FFmpeg, "
     "for audio decode and resampling in the planned converter; "
     "Studio is not an FFmpeg product. VGAudio by Alex Barney (MIT) "
     "and radx by OnVar, Isaac Lozano (MIT), the loop-capable ADX "
     "encoder candidates; FFmpeg cannot write looping ADX, and "
     "whichever encoder ships will be built from pinned source with "
     "its notice. ADX is a CRI Middleware format and mark: Studio "
     "works with ADX-format files for compatibility, ships no CRI "
     "code or binaries, and implies no endorsement or affiliation."),
)


# ------------------------------------------------- pure formatting helpers
# Kept free of Tk widgets so they can be smoke-tested without a display.

def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    total = int(round(seconds))
    return f"{total // 60}:{total % 60:02d}"


def track_where(entry) -> str:
    """Plain where-column text for a core TrackEntry state."""
    return {
        "active": "Card + PC library",
        "disabled": "PC library only",
        "unmanaged": "Card only",
        "drift": "Card + library, differ",
    }.get(entry.state, entry.state)


def track_status_label(entry, listable: bool) -> str:
    """Slot truth first: only valid listable card ADX take one of the 64."""
    if entry.state == "drift":
        return "Drift, hands off"
    if entry.active_path is not None:
        if not listable:
            return "Invalid, takes no slot"
        return "OK" if entry.ok else "Listed, health issue"
    return "OK" if entry.ok else "Invalid"


def active_slot_count(entries, listable_by_name: dict) -> int:
    return sum(1 for e in entries
               if e.active_path is not None and listable_by_name.get(e.name))


def png_report_lines(result, path: str | Path) -> list[tuple[str, str]]:
    """(label, value) rows for a core PngResult. Facts only, no claims."""
    rows = [("File", str(path)),
            ("Result", ("Checks out: " if result.ok else "Not usable: ")
             + result.reason)]
    info = result.info
    if info is not None:
        rows += [
            ("Size", f"{human_bytes(info.size)} ({info.size} bytes)"),
            ("Dimensions", f"{info.width} by {info.height} pixels in the file"),
            ("Colour", f"type {info.color_type}, {info.bit_depth} bits"
             + (", interlaced" if info.interlaced else "")),
            ("Transparency",
             "alpha channel" if info.has_alpha_channel else
             "transparency chunk" if info.has_transparency_chunk else "none"),
        ]
        rows += [("Note", w) for w in info.warnings]
    return rows


def plan_review_text(layout, plan) -> str:
    """The full review body: core summary, exact files, every blocker."""
    parts = [plan.summary(layout), "", "EXACT FILES"]
    files = plan.exact_files(layout)
    parts += [f"  {line}" for line in files] or ["  (none)"]
    if plan.conflicts:
        parts += ["", "CONFLICTS"] + [f"  {c}" for c in plan.conflicts]
    if plan.refusals:
        parts += ["", "REFUSED"] + [f"  {r}" for r in plan.refusals]
    if plan.warnings:
        parts += ["", "NOTES"] + [f"  {w}" for w in plan.warnings]
    if not plan.ok:
        parts += ["", "Nothing can be applied from this preview. "
                      "Nothing has been written."]
    elif not plan.operations:
        parts += ["", "This preview changes nothing, so there is "
                      "nothing to apply."]
    return "\n".join(parts)


# ---------------------------------------------------------------- widgets

def label(parent, text, font=F_BODY, fg=TEXT, bg=BG, **kw):
    return tk.Label(parent, text=text, font=font, fg=fg, bg=bg,
                    anchor="w", justify="left", **kw)


def button(parent, text, command, accent=CYAN, filled=False, **kw):
    """Flat Deck button. Filled = accent ground, dark text."""
    if filled:
        style = dict(bg=accent, fg=INK, activebackground=TEXT,
                     activeforeground=INK)
    else:
        style = dict(bg=PANEL_3, fg=TEXT, activebackground=BORDER,
                     activeforeground=accent)
    return tk.Button(parent, text=text, command=command, font=F_BODY_B,
                     relief="flat", borderwidth=0, padx=16, pady=7,
                     cursor="hand2", disabledforeground=FAINT,
                     highlightthickness=0, **style, **kw)


def panel(parent, bg=PANEL, **kw):
    return tk.Frame(parent, bg=bg, highlightbackground=BORDER,
                    highlightthickness=1, **kw)


def dark_scrollbar(parent, command):
    """Classic Tk scrollbar: the ttk clam one rendered light grey on
    Windows Tk 9 despite the style, seen in the Dec 17 capture."""
    return tk.Scrollbar(parent, orient="vertical", command=command,
                        bg=PANEL_3, troughcolor=GROUND,
                        activebackground=BORDER, highlightthickness=0,
                        borderwidth=0, relief="flat", width=12)


class ScrollPanel(tk.Frame):
    """Vertically scrolling dark panel; children go in .inner."""

    def __init__(self, parent, bg=BG):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0,
                                borderwidth=0, scrollregion=(0, 0, 1, 1))
        bar = dark_scrollbar(self, self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window(0, 0, window=self.inner,
                                              anchor="nw")
        self.inner.bind("<Configure>", lambda _e: self._sync())
        self.canvas.bind("<Configure>", self._canvas_sized)
        self.canvas.bind_all("<MouseWheel>", self._wheel, add="+")

    def _canvas_sized(self, event):
        self.canvas.itemconfigure(self._win, width=event.width)
        self.canvas.coords(self._win, 0, 0)
        self._sync()

    def _sync(self):
        # An explicit region anchored at 0,0, never bbox("all"): on
        # Windows Tk 9 the first paint otherwise kept a stale view
        # offset and floated the empty-state panel far down the page
        # (seen in the Dec 17 capture). Content that fits stays pinned
        # to the top.
        width = max(self.canvas.winfo_width(), 1)
        height = max(self.inner.winfo_reqheight(), 1)
        self.canvas.configure(scrollregion=(0, 0, width, height))
        if height <= self.canvas.winfo_height():
            self.canvas.yview_moveto(0)

    def _wheel(self, event):
        # Only the panel under the pointer scrolls.
        if self.winfo_ismapped() and str(event.widget).startswith(str(self)):
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def clear(self):
        for child in self.inner.winfo_children():
            child.destroy()
        self.canvas.yview_moveto(0)


def read_only_text(parent, height=10, font=F_BODY, bg=PANEL):
    box = tk.Text(parent, height=height, font=font, bg=bg, fg=SOFT,
                  wrap="word", relief="flat", borderwidth=0, padx=14,
                  pady=10, highlightbackground=BORDER,
                  highlightthickness=1, insertbackground=CYAN)
    box.configure(state="disabled")
    return box


def set_text(box, text):
    box.configure(state="normal")
    box.delete("1.0", "end")
    box.insert("1.0", text)
    box.configure(state="disabled")


class StudioApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.layout = None          # nothing chosen, nothing touched
        self.entries = []
        self.listable = {}
        self.row_entries = {}
        self.current = "card"
        root.title("Encore Studio")
        root.configure(bg=BG)
        # Fit the actual screen, taskbar and title bar included: a fixed
        # 1280x800 slid its status bar behind the taskbar on a scaled
        # 1080p laptop screen (Dec 17 capture).
        screen_w, screen_h = root.winfo_screenwidth(), root.winfo_screenheight()
        width = min(1280, max(screen_w - 60, 640))
        height = min(800, max(screen_h - 130, 480))
        root.geometry(f"{width}x{height}"
                      f"+{max((screen_w - width) // 2, 0)}+12")
        root.minsize(min(1024, width), min(640, height))
        self._ttk_style()

        self.header = tk.Canvas(root, height=96, bg=GROUND,
                                highlightthickness=0, borderwidth=0)
        self.header.pack(fill="x")
        self.header.bind("<Configure>", lambda e: self._draw_header(e.width))
        self.tab_bar = tk.Canvas(root, height=50, bg=GROUND,
                                 highlightthickness=0, borderwidth=0)
        self.tab_bar.pack(fill="x")
        self.tab_bar.bind("<Configure>", lambda e: self._draw_tabs())

        # Status bar packs before the expanding body, so it always
        # keeps its row.
        status = tk.Frame(root, bg=GROUND, highlightbackground=BORDER,
                          highlightthickness=1)
        status.pack(fill="x", side="bottom")
        self.status_dot = label(status, "●", F_BODY_B, CYAN, GROUND)
        self.status_dot.pack(side="left", padx=(14, 6), pady=7)
        self.status_text = label(status, "", F_SMALL, SOFT, GROUND,
                                 wraplength=740)
        self.status_text.pack(side="left", fill="x", expand=True)
        label(status, "Nothing is written until you review a plan and "
                      "apply it.", F_SMALL, FAINT, GROUND).pack(
                          side="right", padx=14)

        self.body = tk.Frame(root, bg=BG)
        self.body.pack(fill="both", expand=True)
        self.pages = {}
        for name, _text, _accent in TABS:
            page = tk.Frame(self.body, bg=BG)
            page.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.pages[name] = page

        self._build_card_page()
        self._build_tracks_page()
        self._build_graffiti_page()
        self._build_about_page()
        self._draw_header(1280)
        self._draw_tabs()
        self.show("card")
        self.set_status("No folder chosen yet. Studio has not touched "
                        "any drive or card.")

    # ------------------------------------------------------------ chrome
    def _ttk_style(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Encore.Treeview", background=PANEL,
                        fieldbackground=PANEL, foreground=SOFT,
                        font=F_BODY, rowheight=34, borderwidth=0)
        style.configure("Encore.Treeview.Heading", background=PANEL_3,
                        foreground=CYAN, font=F_SMALL_B, relief="flat",
                        borderwidth=0, padding=(10, 8))
        style.map("Encore.Treeview",
                  background=[("selected", "#164f61")],
                  foreground=[("selected", TEXT)])
        style.map("Encore.Treeview.Heading",
                  background=[("active", BORDER)])
        style.configure("Encore.Vertical.TScrollbar", background=PANEL_3,
                        troughcolor=GROUND, borderwidth=0, arrowsize=12,
                        darkcolor=PANEL_3, lightcolor=PANEL_3)

    def _draw_header(self, width):
        c = self.header
        c.delete("all")
        c.create_rectangle(0, 0, width, 96, fill=GROUND, outline="")
        # Deck slashes, right side, behind nothing the user must read.
        for i, colour in enumerate((YELLOW, ORANGE, CYAN, BLUE, PINK)):
            x = width - 330 + i * 46
            c.create_polygon(x + 34, 0, x + 58, 0, x + 24, 96, x, 96,
                             fill=colour, outline="")
        c.create_rectangle(width - 92, 0, width, 96, fill=GROUND, outline="")
        c.create_polygon(28, 18, 40, 18, 34, 78, 22, 78, fill=YELLOW,
                         outline="")
        c.create_text(56, 16, anchor="nw", text="ENCORE STUDIO",
                      font=F_TITLE, fill=TEXT)
        c.create_text(59, 64, anchor="nw",
                      text="MOD STAGER FOR JSRF ENCORE  ·  EXPERIMENTAL",
                      font=(FONT, 10, "bold"), fill=MUTED)
        # SIDE B badge, slanted like the boards.
        x = 452
        c.create_polygon(x + 12, 22, x + 108, 22, x + 96, 52, x, 52,
                         fill=YELLOW, outline="")
        c.create_text(x + 54, 37, text="SIDE B",
                      font=(FONT, 13, "bold italic"), fill=INK)
        c.create_rectangle(0, 94, width, 96, fill=ORANGE, outline="")

    def _draw_tabs(self):
        c = self.tab_bar
        c.delete("all")
        c.create_rectangle(0, 48, max(c.winfo_width(), 1280), 50,
                           fill=BORDER, outline="")
        x = 24
        for name, text, accent in TABS:
            active = name == self.current
            w = 172
            tag = f"tab-{name}"
            c.create_polygon(x + 14, 6, x + w, 6, x + w - 14, 48, x, 48,
                             fill=accent if active else PANEL_2,
                             outline="" if active else BORDER, tags=tag)
            c.create_text(x + w // 2, 27, text=text, font=F_TAB,
                          fill=INK if active else MUTED, tags=tag)
            c.tag_bind(tag, "<Button-1>",
                       lambda _e, n=name: self.show(n))
            c.tag_bind(tag, "<Enter>",
                       lambda _e: c.configure(cursor="hand2"))
            x += w + 10

    def show(self, name):
        self.current = name
        self.pages[name].tkraise()
        self._draw_tabs()

    def set_status(self, text, colour=CYAN):
        self.status_text.configure(text=text)
        self.status_dot.configure(fg=colour)

    def fail(self, exc, title="Studio stopped there"):
        """Refusal or surprise: plain words, window stays open."""
        message = exc.message if isinstance(exc, Refusal) else (
            f"{type(exc).__name__}: {exc}. Nothing further was attempted "
            "from this click; check the folder, then try again.")
        self.set_status(message, RED)
        self._dialog(title, message, accent=RED)

    def _dialog(self, title, body, accent=CYAN, apply_text=None,
                on_apply=None):
        """Dark modal. Apply button only when a caller passes one."""
        win = tk.Toplevel(self.root, bg=BG)
        win.title(title)
        win.transient(self.root)
        win.geometry("720x520")
        win.minsize(560, 380)
        head = tk.Frame(win, bg=GROUND)
        head.pack(fill="x")
        tk.Frame(head, bg=accent, width=8).pack(side="left", fill="y")
        label(head, title.upper(), F_H1, TEXT, GROUND).pack(
            side="left", padx=16, pady=14)
        box = read_only_text(win, height=16)
        box.pack(fill="both", expand=True, padx=18, pady=16)
        set_text(box, body)
        row = tk.Frame(win, bg=BG)
        row.pack(fill="x", padx=18, pady=(0, 18))
        button(row, "Close" if on_apply is None else "Cancel",
               win.destroy).pack(side="right")
        if on_apply is not None:
            def go():
                win.destroy()
                on_apply()
            button(row, apply_text or "Apply", go, accent=accent,
                   filled=True).pack(side="right", padx=(0, 10))
        win.update_idletasks()
        win.grab_set()
        win.focus_set()
        return win

    # -------------------------------------------------------------- card
    def _page_head(self, page, title, sub, accent):
        head = tk.Frame(page, bg=BG)
        head.pack(fill="x", padx=28, pady=(22, 6))
        tk.Frame(head, bg=accent, width=7).pack(side="left", fill="y")
        words = tk.Frame(head, bg=BG)
        words.pack(side="left", padx=14)
        label(words, title, F_H1).pack(anchor="w")
        label(words, sub, F_SMALL, MUTED).pack(anchor="w", pady=(2, 0))
        return head

    def _build_card_page(self):
        page = self.pages["card"]
        self._page_head(page, "YOUR CARD",
                        "Detection and the setup checklist. Reading only, "
                        "until you review and apply a repair.", YELLOW)
        self.card_scroll = ScrollPanel(page)
        self.card_scroll.pack(fill="both", expand=True, padx=28, pady=14)
        self.refresh_card()

    def choose_folder(self):
        chosen = filedialog.askdirectory(
            title="Choose your SD card or Encore folder",
            mustexist=True)
        if not chosen:
            self.set_status("No folder chosen. Nothing was touched.")
            return
        try:
            self.layout = detect_layout(chosen)
        except Exception as exc:  # Refusal included; window stays open
            self.layout = None
            self.refresh_card()
            self.refresh_tracks()
            self.fail(exc, "That folder will not work")
            return
        self.set_status(f"{self.layout.understood_text}  "
                        f"{self.layout.game_dir}", YELLOW)
        self.refresh_card()
        self.refresh_tracks()

    def refresh_card(self):
        if not hasattr(self, "card_scroll"):
            return
        self.card_scroll.clear()
        inner = self.card_scroll.inner
        if self.layout is None:
            hero = panel(inner)
            hero.pack(fill="x", pady=(6, 0))
            tk.Frame(hero, bg=YELLOW, height=6).pack(fill="x")
            pad = tk.Frame(hero, bg=PANEL)
            pad.pack(fill="x", padx=34, pady=34)
            label(pad, "CHOOSE YOUR SD CARD OR ENCORE FOLDER",
                  (FONT, 19, "bold italic"), TEXT, PANEL).pack(anchor="w")
            label(pad, "Pick the card itself, its switch folder, or "
                       "switch/jsrf-encore. Studio never guesses a drive "
                       "and has not touched any card. Detection writes "
                       "nothing, and Studio works with an existing Encore "
                       "folder only: no fresh install.",
                  F_BODY, MUTED, PANEL, wraplength=820).pack(
                      anchor="w", pady=(12, 22))
            button(pad, "Choose folder...", self.choose_folder,
                   accent=YELLOW, filled=True).pack(anchor="w")
            label(pad, "Graffiti prep and About work without a card. "
                       "Tracks need a folder first.",
                  F_SMALL, FAINT, PANEL).pack(anchor="w", pady=(18, 0))
            return

        layout = self.layout
        top = panel(inner)
        top.pack(fill="x", pady=(6, 14))
        tk.Frame(top, bg=YELLOW, height=5).pack(fill="x")
        pad = tk.Frame(top, bg=PANEL)
        pad.pack(fill="x", padx=20, pady=16)
        label(pad, layout.understood_text, F_H2, YELLOW, PANEL).pack(anchor="w")
        for name, path in (("Encore folder", layout.game_dir),
                           ("Custom tracks", layout.custom_tracks),
                           ("PC library", layout.library_dir)):
            row = tk.Frame(pad, bg=PANEL)
            row.pack(fill="x", pady=(6, 0))
            label(row, name.upper(), F_SMALL_B, FAINT, PANEL,
                  width=16).pack(side="left")
            label(row, str(path), F_MONO, SOFT, PANEL).pack(side="left")
        label(pad, "The PC library path is shown, not created. The first "
                   "journalled change that needs it creates it.",
              F_SMALL, FAINT, PANEL).pack(anchor="w", pady=(10, 0))
        row = tk.Frame(pad, bg=PANEL)
        row.pack(fill="x", pady=(16, 0))
        button(row, "Refresh checklist", self.refresh_all,
               accent=YELLOW).pack(side="left")
        button(row, "Choose a different folder...", self.choose_folder,
               accent=YELLOW).pack(side="left", padx=10)
        button(row, "Preview missing-folder repair", self.preview_repair,
               accent=YELLOW).pack(side="left")

        try:
            attention = startup_status(layout)
            if attention["needs_attention"]:
                warn = panel(inner, bg="#1d0f14")
                warn.pack(fill="x", pady=(0, 14))
                label(warn, "AN EARLIER STUDIO CHANGE NEEDS ATTENTION",
                      F_H2, RED, "#1d0f14").pack(anchor="w", padx=20,
                                                 pady=(14, 4))
                for item in attention["unclosed"]:
                    label(warn, str(item.get("message", item)), F_BODY,
                          SOFT, "#1d0f14", wraplength=1080).pack(
                              anchor="w", padx=20, pady=(0, 8))
                label(warn, "Writes stay blocked by the core until this "
                            "is sorted out. Recovery is not wired into "
                            "this window yet.",
                      F_SMALL, MUTED, "#1d0f14").pack(anchor="w", padx=20,
                                                      pady=(0, 14))
        except Exception as exc:
            self.set_status(f"Journal check could not run: {exc}", RED)

        try:
            lines = checklist(layout)
        except Exception as exc:
            self.fail(exc, "The checklist could not run")
            return
        for line in lines:
            badge, colour = STATUS_STYLE.get(line.status,
                                             (line.status.upper(), MUTED))
            card = panel(inner)
            card.pack(fill="x", pady=(0, 10))
            tk.Frame(card, bg=colour, width=7).pack(side="left", fill="y")
            body = tk.Frame(card, bg=PANEL)
            body.pack(side="left", fill="both", expand=True,
                      padx=18, pady=13)
            head = tk.Frame(body, bg=PANEL)
            head.pack(fill="x")
            label(head, line.title.upper(), F_H2, TEXT, PANEL).pack(side="left")
            label(head, f"  {badge}  ", F_SMALL_B, INK, colour).pack(
                side="left", padx=12)
            label(body, line.detail, F_BODY, MUTED, PANEL,
                  wraplength=1060).pack(anchor="w", pady=(6, 0))

    def refresh_all(self):
        self.refresh_card()
        self.refresh_tracks()
        if self.layout is not None:
            self.set_status("Checked again. Reading only; nothing was "
                            "written.", YELLOW)

    def preview_repair(self):
        if self.layout is None:
            return
        try:
            plan = plan_missing_folder_repair(self.layout)
        except Exception as exc:
            self.fail(exc)
            return
        if not plan.ok or not plan.folders:
            self._dialog("Missing-folder repair", plan.summary(),
                         accent=YELLOW if plan.ok else RED)
            self.set_status(plan.summary(), YELLOW if plan.ok else RED)
            return

        def apply():
            try:
                made = apply_missing_folder_repair(self.layout, plan)
            except Exception as exc:
                self.fail(exc)
                return
            self.refresh_all()
            self.set_status("Created " + ", ".join(made) +
                            " inside your existing Encore folder. "
                            "Nothing else was changed.", YELLOW)
        self._dialog("Review: missing-folder repair",
                     plan.summary() + "\n\nEXACT FOLDERS\n" +
                     "\n".join(f"  {self.layout.game_dir / name}"
                               for name in plan.folders) +
                     "\n\nNo file is written, so there is no backup and "
                     "no undo for an empty folder.",
                     accent=YELLOW, apply_text="Create the folder",
                     on_apply=apply)

    # ------------------------------------------------------------ tracks
    def _build_tracks_page(self):
        page = self.pages["tracks"]
        head = self._page_head(
            page, "CUSTOM TRACKS",
            "The PC library keeps the master. The card holds the active "
            "copy. Every change is previewed first.", CYAN)
        self.slot_label = label(head, "", (FONT, 20, "bold italic"),
                                CYAN, BG)
        self.slot_label.pack(side="right", padx=6)

        bar = tk.Frame(page, bg=BG)
        bar.pack(fill="x", padx=28, pady=(12, 10))
        self.track_buttons = {}
        specs = (
            ("add_card", "Add ADX to card...",
             lambda: self.add_tracks("active"), True),
            ("add_library", "Add ADX to PC library...",
             lambda: self.add_tracks("library"), False),
            ("enable", "Enable selected", self.enable_selected, False),
            ("disable", "Disable selected", self.disable_selected, False),
            ("refresh", "Refresh", self.refresh_tracks, False),
        )
        for key, text, command, filled in specs:
            btn = button(bar, text, command, accent=CYAN, filled=filled)
            btn.pack(side="left", padx=(0, 10))
            self.track_buttons[key] = btn
        undo = button(bar, "Undo (not wired yet)", lambda: None)
        undo.configure(state="disabled", cursor="arrow")
        undo.pack(side="left")

        frame = panel(page)
        frame.pack(fill="both", expand=True, padx=28)
        columns = ("track", "where", "status", "length", "size")
        self.tree = ttk.Treeview(frame, columns=columns, show="headings",
                                 style="Encore.Treeview", selectmode="browse")
        for col, text, width in (("track", "TRACK", 430),
                                 ("where", "WHERE", 220),
                                 ("status", "STATUS", 230),
                                 ("length", "LENGTH", 110),
                                 ("size", "SIZE", 130)):
            self.tree.heading(col, text=text, anchor="w")
            self.tree.column(col, width=width, anchor="w",
                             stretch=col == "track")
        self.tree.tag_configure("bad", foreground=RED)
        self.tree.tag_configure("warn", foreground=YELLOW)
        self.tree.tag_configure("library", foreground=MUTED)
        bar_y = dark_scrollbar(frame, self.tree.yview)
        self.tree.configure(yscrollcommand=bar_y.set)
        bar_y.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._track_picked())

        self.track_detail = read_only_text(page, height=4, font=F_SMALL)
        self.track_detail.pack(fill="x", padx=28, pady=(12, 6))
        label(page, JOINED_TRACKS_GATED + "  Undo is not wired into this "
                    "window yet, because the core has no dry-run undo "
                    "preview to review. Audio conversion is not wired "
                    "here yet either: this page stages finished ADX files.",
              F_SMALL, FAINT, BG, wraplength=1200).pack(
                  anchor="w", padx=28, pady=(0, 14))
        self.refresh_tracks()

    def refresh_tracks(self):
        if not hasattr(self, "tree"):
            return
        self.tree.delete(*self.tree.get_children())
        self.entries, self.listable, self.row_entries = [], {}, {}
        if self.layout is None:
            self.slot_label.configure(text="")
            set_text(self.track_detail,
                     "No folder chosen yet, so there is nothing to list "
                     "and no card has been touched. Choose your SD card "
                     "or Encore folder on the Card tab first.")
            self._sync_track_buttons()
            return
        try:
            self.entries = list_tracks(self.layout)
        except Exception as exc:
            self.fail(exc, "The track list could not be read")
            self._sync_track_buttons()
            return
        for index, entry in enumerate(self.entries):
            listable = bool(entry.active_path is not None
                            and is_listable_adx(entry.active_path))
            self.listable[entry.name] = listable
            checked = verify_adx(entry.path)
            seconds = (checked.info.duration_seconds
                       if checked.info is not None else None)
            status = track_status_label(entry, listable)
            tag = ("bad" if status.startswith(("Invalid", "Drift"))
                   else "warn" if "health" in status
                   else "library" if entry.active_path is None else "")
            self.row_entries[f"row-{index}"] = entry
            self.tree.insert("", "end", iid=f"row-{index}", tags=(tag,),
                             values=(entry.name, track_where(entry), status,
                                     format_duration(seconds),
                                     human_bytes(entry.size)))
        count = active_slot_count(self.entries, self.listable)
        self.slot_label.configure(
            text=f"{count} / {MAX_ACTIVE_TRACKS}",
            fg=RED if count > MAX_ACTIVE_TRACKS
            else YELLOW if count == MAX_ACTIVE_TRACKS else CYAN)
        invalid = sum(1 for e in self.entries
                      if e.active_path is not None
                      and not self.listable[e.name])
        set_text(self.track_detail,
                 f"{count} of {MAX_ACTIVE_TRACKS} valid tracks on the card"
                 + (f", plus {invalid} invalid .adx file(s) Encore skips "
                    "and which take no slot" if invalid else "")
                 + ". Select a track for its full check. Only valid, "
                   "listable ADX counts toward the 64.")
        self._sync_track_buttons()

    def _selected(self):
        picked = self.tree.selection()
        if not picked:
            return None
        return self.row_entries.get(picked[0])

    def _sync_track_buttons(self):
        entry = self._selected() if hasattr(self, "tree") else None
        have = self.layout is not None
        states = {
            "add_card": have, "add_library": have, "refresh": have,
            "enable": bool(entry and entry.state == "disabled"),
            "disable": bool(entry and entry.state in ("active",
                                                      "unmanaged")),
        }
        for key, on in states.items():
            self.track_buttons[key].configure(
                state="normal" if on else "disabled",
                cursor="hand2" if on else "arrow")
        # A disabled filled button must not still look live.
        self.track_buttons["add_card"].configure(
            bg=CYAN if have else PANEL_3, fg=INK if have else TEXT)

    def _track_picked(self):
        entry = self._selected()
        self._sync_track_buttons()
        if entry is not None:
            set_text(self.track_detail,
                     f"{entry.name}  ·  {track_where(entry)}  ·  "
                     f"{track_status_label(entry, self.listable.get(entry.name, False))}"
                     f"\n{entry.reason}")

    def _review_plan(self, plan, accent=CYAN):
        """Show the core plan whole. Apply only when it is ok and real."""
        layout = self.layout
        can_apply = plan.ok and bool(plan.operations)

        def apply():
            try:
                result = apply_plan(layout, plan)
            except Exception as exc:
                self.refresh_all()
                self.fail(exc, "The change was not applied")
                return
            self.refresh_all()
            done = (f"Done: {result.description}. "
                    f"{len(result.files)} file(s), journalled as "
                    f"{result.id}.")
            self.set_status(done, accent)
            self._dialog("Done", done + "\n\nFILES\n" +
                         "\n".join(f"  {f}" for f in result.files),
                         accent=accent)
        self._dialog("Review: " + plan.description,
                     plan_review_text(layout, plan), accent=accent,
                     apply_text="Apply this change" if can_apply else None,
                     on_apply=apply if can_apply else None)

    def add_tracks(self, destination):
        if self.layout is None:
            return
        picked = filedialog.askopenfilenames(
            title="Choose finished ADX tracks",
            filetypes=(("ADX tracks", "*.adx"), ("All files", "*.*")))
        if not picked:
            self.set_status("No tracks chosen. Nothing was written.")
            return
        try:
            plan = plan_install_tracks(self.layout, list(picked),
                                       destination=destination)
        except Exception as exc:
            self.fail(exc)
            return
        self._review_plan(plan)

    def enable_selected(self):
        entry = self._selected()
        if entry is None or self.layout is None:
            return
        try:
            self._review_plan(plan_enable_tracks(self.layout, [entry.name]))
        except Exception as exc:
            self.fail(exc)

    def disable_selected(self):
        entry = self._selected()
        if entry is None or self.layout is None:
            return
        try:
            self._review_plan(plan_disable_tracks(self.layout, [entry.name]))
        except Exception as exc:
            self.fail(exc)

    # ---------------------------------------------------------- graffiti
    def _build_graffiti_page(self):
        page = self.pages["graffiti"]
        self._page_head(page, "GRAFFITI PREP",
                        "Check PNG art now so it is ready later. Prep only.",
                        PINK)
        warn = panel(page, bg="#1d0f14")
        warn.pack(fill="x", padx=28, pady=(14, 14))
        tk.Frame(warn, bg=PINK, width=7).pack(side="left", fill="y")
        label(warn, PREP_LABEL + "  This window only inspects the file "
                    "you pick: it imports nothing, writes nothing to a "
                    "card, and does not even copy the art into the PC "
                    "library yet. Pixels are not decoded, so a pass does "
                    "not prove the art looks right, and Studio does not "
                    "know the in-game canvas size for any graffiti size "
                    "yet.",
              F_BODY, SOFT, "#1d0f14", wraplength=1100).pack(
                  anchor="w", padx=20, pady=16)
        row = tk.Frame(page, bg=BG)
        row.pack(fill="x", padx=28, pady=(0, 12))
        button(row, "Check a PNG...", self.check_png, accent=PINK,
               filled=True).pack(side="left")
        label(row, "No card needed. The file is read, never changed.",
              F_SMALL, FAINT, BG).pack(side="left", padx=16)
        self.png_scroll = ScrollPanel(page)
        self.png_scroll.pack(fill="both", expand=True, padx=28, pady=(0, 18))
        label(self.png_scroll.inner,
              "Nothing checked yet. Pick a PNG and its real header facts, "
              "CRCs and problems land here.",
              F_BODY, MUTED).pack(anchor="w", pady=10)

    def check_png(self):
        picked = filedialog.askopenfilename(
            title="Choose a PNG to check",
            filetypes=(("PNG art", "*.png"), ("All files", "*.*")))
        if not picked:
            self.set_status("No PNG chosen. Nothing was read or written.",
                            PINK)
            return
        try:
            result = inspect_png(picked)
        except Exception as exc:
            self.fail(exc, "That PNG could not be checked")
            return
        self.png_scroll.clear()
        inner = self.png_scroll.inner
        colour = CYAN if result.ok else RED
        card = panel(inner)
        card.pack(fill="x", pady=(4, 0))
        tk.Frame(card, bg=colour, height=6).pack(fill="x")
        pad = tk.Frame(card, bg=PANEL)
        pad.pack(fill="x", padx=24, pady=20)
        label(pad, Path(picked).name.upper(), F_H1, TEXT, PANEL).pack(
            anchor="w")
        label(pad, "  PNG CHECKS OUT  " if result.ok else "  NOT USABLE  ",
              F_SMALL_B, INK, colour).pack(anchor="w", pady=(8, 14))
        for name, value in png_report_lines(result, picked):
            row = tk.Frame(pad, bg=PANEL)
            row.pack(fill="x", pady=4)
            label(row, name.upper(), F_SMALL_B, PINK, PANEL,
                  width=15).pack(side="left", anchor="n")
            label(row, value, F_BODY, SOFT, PANEL,
                  wraplength=920).pack(side="left", fill="x", expand=True)
        self.set_status(("PNG checks out: " if result.ok else
                         "PNG not usable: ") + result.reason +
                        ". Nothing was imported or written.",
                        PINK if result.ok else RED)

    # ------------------------------------------------------------- about
    def _build_about_page(self):
        page = self.pages["about"]
        self._page_head(page, "ABOUT",
                        "What Studio is, what it refuses to pretend, and "
                        "who gets the credit.", SOFT)
        scroll = ScrollPanel(page)
        scroll.pack(fill="both", expand=True, padx=28, pady=14)
        accents = (YELLOW, RED, CYAN, ORANGE, PINK, BLUE, YELLOW)
        for (title, body), accent in zip(ABOUT_SECTIONS, accents):
            card = panel(scroll.inner)
            card.pack(fill="x", pady=(0, 12))
            tk.Frame(card, bg=accent, width=7).pack(side="left", fill="y")
            pad = tk.Frame(card, bg=PANEL)
            pad.pack(side="left", fill="both", expand=True,
                     padx=20, pady=15)
            label(pad, title, F_H2, accent, PANEL).pack(anchor="w")
            label(pad, body, F_BODY, SOFT, PANEL,
                  wraplength=1080).pack(anchor="w", pady=(7, 0))


def main() -> int:
    """Open the window and stay open until the user closes it."""
    root = tk.Tk()
    StudioApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
