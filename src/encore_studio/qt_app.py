"""Encore Studio desktop UI (PySide6), built from Claude's 23 boards.

Authority: checkpoints/claude-base-ui-spec-2026-12-17.md. Visual shell and
copy follow the boards; section 6 (accepted v1 cuts + unbuilt core) wins
where they disagree. Nothing here fakes a core feature: no drive scan, no
save backup or restore (the core gate is shown in words), no eject, no
Checked tier, no joined tracks, no partial zip import, and progress is
only what the core really reports: recorded step counts for a journalled
change, the encoded timeline for a conversion, indeterminate otherwise.

Fonts: Inter + Sedgwick Ave Display are bundled under assets/fonts/
(OFL-1.1, licence texts beside them; downloaded Dec 17, 2026 from the
official google/fonts repository, hashes in the checkpoint) and loaded with
QFontDatabase.addApplicationFont. The app downloads no fonts; the only
downloads anywhere in Studio are the two free tools (FFmpeg and
vgmstream-cli), fetched only when the player asks, in Settings > Tools
or the first-launch prompt (plan Dec 19, 2026). If a
bundled file is missing or fails to load it falls back to the closest
installed sans (heavy italic wordmark, never a system cursive, per spec
section 7) and records that in ``FONT_VERDICT``.

Artwork: assets/encore-icon.svg and encore-banner.svg are copied from the
board project. They are GPL-3.0, the Encore project's artwork licence, and
Studio's code is GPL-3.0-only, so one licence text covers both.

Shell: startup clamped to the logical work area, keyboard order and
focus restoration, accessible names on the painted widgets, and real
worker-thread progress (real counts or an honest indeterminate bar;
cancel exists only for conversion, where the core has a safe stop).
The main window is frameless (Brandon's call, Dec 21, 2026): the
app's own painted frame is the window border, with a hand-built title
bar (system move/resize, so Windows snap survives) and painted
minimise, maximise and close buttons. High contrast keeps the native
Windows frame instead: no custom paint means no custom chrome.
Dialogs keep their own OS frames in both modes.

Windows high contrast (board F3) is a real no-custom-paint mode, not a
recolour: when Windows high contrast is on at startup (or the
``ENCORE_STUDIO_HIGH_CONTRAST=1`` environment variable or the
``--high-contrast`` flag asks for it), every colour token is replaced
in place by the system palette, the system font replaces the bundled
faces, and the painted widgets draw plain rectangles: no gradients,
halftone, slants, drips, shadows or wordmark artwork, and every status
keeps its word. Detection and the mode are covered in the finish-pass
checkpoint; a live theme change after startup needs a restart, which
About says in words.
"""
from __future__ import annotations

import gc
import html
import math
import os
import random
import shutil
import sys
import threading
import weakref
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import (QByteArray, QEvent, QObject, QRectF, QSize, Qt, Slot,
                            QTimer, QUrl, Signal)
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontDatabase,
                           QFontMetrics, QIcon, QLinearGradient, QPainter,
                           QPalette, QPainterPath, QPen, QPixmap, QPolygonF,
                           QShortcut, QKeySequence, QCursor)
from PySide6.QtCore import QPointF
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox,
                               QDialog,
                               QFileDialog, QInputDialog, QMessageBox,
                               QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QMainWindow, QProgressBar, QProxyStyle,
                               QRadioButton, QScrollArea,
                               QSizePolicy, QStyle,
                               QVBoxLayout, QWidget)

from . import settings as studio_settings
from . import tools as studio_tools
from . import updates as studio_updates
from .adx import (MAX_ACTIVE_TRACKS, is_listable_adx, track_name_problem,
                  verify_adx)
from .common import (JOINED_TRACKS_ENABLED, JOINED_TRACKS_GATED, MANUAL_UPDATE_ABOUT_TEXT, Refusal,
                     human_bytes, sha256_file)
from .converter import (LOOP_UNTESTED_NOTE, MAX_JOINED_SECONDS,
                        ConvertOptions, LoopRequest, convert_track,
                        ffmpeg_override, ffmpeg_status, probe_audio, FfmpegStatus,
                        render_joined_track, set_ffmpeg_path)
from .detection import checklist, detect_layout, target_words, unpack_note
from .graffiti import (PREP_LABEL, SLOTS, GraffitiEntry, inspect_png,
                       list_graffiti_shelves, plan_graffiti_import)
from .mods import (GRAFFITI_DIR, NO_GAME_NAMES, UNTESTED_NOTE, list_packs,
                   make_graffiti,
                   make_song, pack_overlaps, pack_summary, plan_pack_off_card,
                   plan_pack_on_card, song_target, stock_graffiti, stock_songs,
                   clean_song_name, default_song_title, tape_unshown,
                   graffiti_target)
from .stats import (ADVANCED_GROUPS, GROUPS, MAIN_GROUPS, STATS, STATS_NOTE,
                    edited_block, get_stat, list_characters, parse_value,
                    same_shown, save_characters, show)
from .library import default_library_dir, nearest_existing
from .titles import (ARTIST_NOTE, FALLBACK_FONT_NOTE, HONESTY_ENTRY,
                     TRACKS_PAGE_LINE, artist_problem, banner_preview,
                     guess_title_artist, load_master, save_master,
                     set_entry as set_title_entry, title_problem)

from .saves import copy_saves, put_back_steps
from .manifest import manifest_summary
from .transactions import (apply_missing_folder_repair, apply_plan,
                           apply_recovery, apply_undo_plan, assess_recovery,
                           card_fingerprint, copy_recovery_evidence, display_path, list_tracks,
                           plan_adopt_unmanaged, plan_install_tracks,
                           plan_missing_folder_repair,
                           plan_remove_library_tracks, plan_rename_track,
                           plan_track_changes, plan_undo_last, titles_scan,
                           prepare_zip_track_import, recovery_options,
                           save_backup_status, set_aside_orphaned_journal,
                           source_problem, transaction_history)
from . import __version__

# ------------------------------------------------------------------ tokens
INK = QColor("#0c0c12"); W = QColor("#f8f8f2"); DIM = QColor("#b9bdcc")
DIM2 = QColor("#9a9daa"); Y1 = QColor("#ffe646"); Y2 = QColor("#f6ac00")
C1 = QColor("#7ceeff"); C2 = QColor("#10ace2"); RED = QColor("#ff4d5e")
PINK = QColor("#ff5fa2"); PANEL = QColor("#0f0f14"); LINE = QColor("#24252e")
WELL = QColor("#0a0a0e"); WELL2 = QColor("#09090c"); BLACK = QColor("#060609")
RAIL = QColor("#0a0a0d"); RAILTX = QColor("#d4d7e0"); DIV = QColor("#1c1d25")
TBORD = QColor("#2a2b33"); FBORD = QColor("#3a3c46"); CARD = QColor("#121218")
DIMROW = QColor("#787b88"); DISBG = QColor("#16161c"); DISTX = QColor("#7d808c")
SEL_SUB = QColor("#3b3000"); TRACK = QColor("#22232c"); KBD = QColor("#2a2b35")
BTNTX = QColor("#f8f8f2"); TX = QColor("#f8f8f2")
ASSETS = Path(__file__).resolve().parent / "assets"

# ------------------------------------------------------- high contrast
# Board F3: system colours and font, custom paint off. The tokens above
# are module-level QColor objects shared by reference (default arguments,
# class tables, stylesheets built at call time), so high contrast mutates
# them in place from the live system palette instead of rebinding names.
HC = False
HC_FONT_FAMILY = ""
HC_VERDICT = "off; board colours and bundled fonts"


def windows_high_contrast() -> bool:
    """True when Windows reports a high contrast theme (SPI flag)."""
    try:
        import ctypes

        class _HIGHCONTRAST(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint),
                        ("dwFlags", ctypes.c_ulong),
                        ("lpszDefaultScheme", ctypes.c_wchar_p)]

        hc = _HIGHCONTRAST()
        hc.cbSize = ctypes.sizeof(_HIGHCONTRAST)
        ok = ctypes.windll.user32.SystemParametersInfoW(
            0x0042, hc.cbSize, ctypes.byref(hc), 0)  # SPI_GETHIGHCONTRAST
        return bool(ok and (hc.dwFlags & 0x00000001))  # HCF_HIGHCONTRASTON
    except Exception:
        return False


def high_contrast_requested(argv=()) -> bool:
    if os.environ.get("ENCORE_STUDIO_HIGH_CONTRAST") == "1":
        return True
    if "--high-contrast" in list(argv):
        return True
    return windows_high_contrast()


def apply_high_contrast(palette, font_family) -> str:
    """Replace every board token with a system palette colour, in place.

    Must run before any window is visible: painted widgets read tokens
    at paint time, but stylesheets and fonts bake token values in at
    construction, so applying this late would silently half-convert the
    UI. Pairs are kept inside their palette role pairs (Button with
    ButtonText, Base with Text, Highlight with HighlightedText), which
    is where the system contrast guarantee lives."""
    app = QApplication.instance()
    if app is not None and any(w.isVisible() for w in app.topLevelWidgets()):
        raise RuntimeError(
            "high contrast must be applied before any window is shown")
    global HC, HC_FONT_FAMILY, HC_VERDICT
    HC = True
    HC_FONT_FAMILY = font_family or ""

    def role(r, fallback, group=QPalette.ColorGroup.Active):
        c = palette.color(group, r)
        return c if c.isValid() else fallback

    R = QPalette.ColorRole
    D = QPalette.ColorGroup.Disabled
    win = role(R.Window, QColor("#ffffff"))
    wtext = role(R.WindowText, QColor("#000000"))
    base = role(R.Base, win)
    text = role(R.Text, wtext)
    button = role(R.Button, win)
    btext = role(R.ButtonText, wtext)
    hi = role(R.Highlight, QColor("#0000ff"))
    hitext = role(R.HighlightedText, QColor("#ffffff"))
    mid = role(R.Mid, wtext)
    dim = role(R.WindowText, wtext, D)
    disbg = role(R.Button, button, D)
    distx = role(R.ButtonText, dim, D)
    mapping = ((INK, hitext), (W, wtext), (DIM, wtext), (DIM2, dim),
               (Y1, hi), (Y2, hi), (C1, hi), (C2, hi), (RED, hi),
               (PINK, hi), (PANEL, win), (LINE, mid), (WELL, base),
               (WELL2, win), (BLACK, win), (RAIL, win), (RAILTX, wtext),
               (DIV, mid), (TBORD, mid), (FBORD, mid), (CARD, win),
               (DIMROW, dim), (DISBG, disbg), (DISTX, distx),
               (SEL_SUB, hitext), (TRACK, base), (KBD, button),
               (BTNTX, btext), (TX, text))
    for token, value in mapping:
        token.setRgb(value.rgb())
    HC_VERDICT = ("on; system palette and system font, custom paint off "
                  "(board F3). Restart Studio after changing the Windows "
                  "theme.")
    return HC_VERDICT


FONT = "Segoe UI"
DISPLAY = "Segoe UI"
FONT_VERDICT = "not checked yet"
_WEIGHTS = {400: QFont.Weight.Normal, 500: QFont.Weight.Medium,
            600: QFont.Weight.DemiBold, 700: QFont.Weight.Bold,
            800: QFont.Weight.ExtraBold, 900: QFont.Weight.Black}


def init_fonts() -> str:
    """Load the bundled board faces; never download. Returns the verdict."""
    global FONT, DISPLAY, FONT_VERDICT
    loaded = []
    fonts_dir = ASSETS / "fonts"
    if fonts_dir.is_dir():
        for path in sorted(fonts_dir.glob("*.ttf")):
            font_id = QFontDatabase.addApplicationFont(str(path))
            if font_id >= 0:
                loaded.extend(QFontDatabase.applicationFontFamilies(font_id))
    fams = set(QFontDatabase.families()) | set(loaded)
    FONT = next((f for f in ("Inter", "Segoe UI", "Arial") if f in fams),
                "Sans Serif")
    DISPLAY = "Sedgwick Ave Display" if "Sedgwick Ave Display" in fams else FONT
    missing = [f for f in ("Inter", "Sedgwick Ave Display") if f not in fams]
    FONT_VERDICT = ("Inter + Sedgwick Ave Display bundled (OFL-1.1)"
                    if not missing else
                    f"missing {', '.join(missing)}; using {FONT} "
                    "(heavy italic wordmark).")
    return FONT_VERDICT


def F(size=14, weight=500, italic=False, ls=0.0, mono=False, display=False):
    if HC:  # board F3: the system font, no bundled or mono faces
        f = QFont(HC_FONT_FAMILY or FONT)
        f.setPixelSize(int(round(size)))
        f.setWeight(_WEIGHTS.get(weight, QFont.Weight.Normal))
        f.setItalic(italic)
        return f
    f = QFont("Consolas" if mono else DISPLAY if display else FONT)
    f.setPixelSize(int(round(size)))
    f.setWeight(_WEIGHTS.get(weight, QFont.Weight.Normal))
    f.setItalic(italic)
    if ls:
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100 + ls * 100)
    return f


def L(text, size=14, color=W, weight=500, italic=False, wrap=False, ls=0.0,
      mono=False, align=None):
    lab = QLabel(str(text))
    # Plain unless a caller opts into rich text: a file name or core
    # refusal must never be read as markup.
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setFont(F(size, weight, italic, ls, mono))
    lab.setStyleSheet(f"color:{color.name()};background:transparent;border:0;")
    lab.setWordWrap(wrap)
    if align is not None:
        lab.setAlignment(align)
    return lab


# Icon path data copied from the board kit (kit.py ICONS, 24 viewBox).
ICONS = {
 "ok": '<path d="M5 12.5l4 4 10-10"/>',
 "bad": '<path d="M6 6l12 12M18 6L6 18"/>',
 "warn": '<path d="M12 3l10 18H2z"/><path d="M12 10v5M12 18h.01"/>',
 "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5h.01"/>',
 "lock": '<rect x="5" y="11" width="14" height="9" rx="1"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
 "card": '<path d="M7 3h8l4 4v14H7z"/><path d="M10 7v3M13 7v3M16 9v1"/>',
 "pc": '<rect x="3" y="4" width="18" height="12" rx="1"/><path d="M8 20h8M12 16v4"/>',
 "loop": '<path d="M4 12a6 6 0 0 1 6-6h8l-3-3M20 12a6 6 0 0 1-6 6H6l3 3"/>',
 "once": '<path d="M4 12h12M12 8l4 4-4 4"/><path d="M20 6v12"/>',
 "join": '<path d="M4 7h6l4 5-4 5H4M14 12h6"/>',
 "dot": '<circle cx="12" cy="12" r="4" fill="COLOR"/>',
 "copy": '<rect x="8" y="8" width="12" height="12" rx="1"/><path d="M4 16V4h12"/>',
 "folder": '<path d="M3 6h6l2 2h10v11H3z"/>',
 "undo": '<path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>',
 "help": '<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .9-1 1.7M12 17h.01"/>',
 "search": '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
 "plus": '<path d="M12 5v14M5 12h14"/>',
 "arrow": '<path d="M5 12h14M13 6l6 6-6 6"/>',
 "pulse": '<path d="M3 12h4l2-5 4 10 2-5h6"/>',
}
_ICON_CACHE = {}


def icon_pm(name, color, size=16):
    key = (name, color.name(), size)
    if key not in _ICON_CACHE:
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" '
               f'height="{size}" viewBox="0 0 24 24" fill="none" '
               f'stroke="{color.name()}" stroke-width="2.2" '
               f'stroke-linecap="round" stroke-linejoin="round">'
               + ICONS[name].replace("COLOR", color.name()) + "</svg>")
        pm = QPixmap(size * 2, size * 2)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        QSvgRenderer(QByteArray(svg.encode())).render(p)
        p.end()
        pm.setDevicePixelRatio(2)
        _ICON_CACHE[key] = pm
    return _ICON_CACHE[key]


def svg_pm(path, width, height):
    pm = QPixmap(width * 2, height * 2)
    pm.fill(Qt.GlobalColor.transparent)
    if Path(path).is_file():
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        QSvgRenderer(str(path)).render(p, QRectF(0, 0, width * 2, height * 2))
        p.end()
    pm.setDevicePixelRatio(2)
    return pm


def app_icon() -> QIcon:
    """The Encore icon as a multi-size QIcon, rendered from the bundled
    SVG. Set on the QApplication in main() so every window and dialog
    (including the first-launch tools prompt) inherits it instead of
    Qt's generic default."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(svg_pm(ASSETS / "encore-icon.svg", size, size))
    return icon


def grad(x0, y0, x1, y1, a, b):
    g = QLinearGradient(x0, y0, x1, y1)
    g.setColorAt(0, a); g.setColorAt(1, a if HC else b)  # F3: no gradients
    return g


def skew_poly(w, h, deg):
    """CSS skewX(-deg) silhouette: top edge shifted right."""
    s = math.tan(math.radians(deg)) * h
    return QPolygonF([QPointF(s, 0), QPointF(w, 0),
                      QPointF(w - s, h), QPointF(0, h)]), s


def focus_ring(p, rect):
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(W, 3)); p.drawRect(rect.adjusted(1, 1, -1, -1))
    p.setPen(QPen(INK, 2)); p.drawRect(rect.adjusted(4, 4, -4, -4))


# ------------------------------------------------- keyboard / focus bases
_KB_REASONS = (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason,
               Qt.FocusReason.ShortcutFocusReason)


class _Button(QAbstractButton):
    """Custom-painted button base: Enter selects (the footer promise;
    QAbstractButton alone answers Space only), and the painted focus ring
    shows for keyboard focus, not after a mouse click.

    Hover and pressed are tracked here so every painted subclass can
    show the standard states (the title-bar buttons proved the shape
    first). The states are paints, not animation: the boards' one
    motion rule is no animation except the progress bar, so a state
    appears the moment it is true and is gone the moment it is not."""

    _kb_focus = False
    _hover = False

    def focusInEvent(self, e):
        self._kb_focus = e.reason() in _KB_REASONS
        super().focusInEvent(e); self.update()

    def focusOutEvent(self, e):
        self._kb_focus = False
        super().focusOutEvent(e); self.update()

    def show_focus(self):
        return self.hasFocus() and self._kb_focus

    def enterEvent(self, e):
        self._hover = True
        super().enterEvent(e); self.update()

    def leaveEvent(self, e):
        self._hover = False
        super().leaveEvent(e); self.update()

    def mousePressEvent(self, e):
        super().mousePressEvent(e); self.update()

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e); self.update()

    def show_hover(self):
        return self._hover and self.isEnabled()

    def show_pressed(self):
        return self.isDown() and self.isEnabled()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.isEnabled():
            self.click(); e.accept(); return
        super().keyPressEvent(e)


class _Focusable(QWidget):
    """Clickable custom widget base (rows, previews): Tab reaches it,
    Enter or Space activates it, Up and Down move within its kind.

    Mouse activation follows the native button shape: a press arms the
    widget and paints it pressed, the release fires only while the
    pointer is still inside, and a release outside cancels. (Rows and
    previews used to fire on the press itself, so a press could never
    be taken back.) Hover is tracked for the same state paints the
    button base offers; both are instant paints, never animation."""

    _kb_focus = False
    _hover = False
    _armed = False
    _space_armed = False

    def focusInEvent(self, e):
        self._kb_focus = e.reason() in _KB_REASONS
        super().focusInEvent(e); self.update()

    def focusOutEvent(self, e):
        self._kb_focus = False
        self._space_armed = False
        super().focusOutEvent(e); self.update()

    def show_focus(self):
        return self.hasFocus() and self._kb_focus

    def _clickable(self):
        return False

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key.Key_Space and self._space_armed \
                and not e.isAutoRepeat():
            self._space_armed = False
            if self.isEnabled():
                self._activate()
            e.accept(); return
        super().keyReleaseEvent(e)

    def enterEvent(self, e):
        self._hover = True
        super().enterEvent(e); self.update()

    def leaveEvent(self, e):
        self._hover = False
        super().leaveEvent(e); self.update()

    def mouseMoveEvent(self, e):
        # While armed, show_pressed() reads the live pointer position,
        # so a drag off the widget has to repaint or the pressed look
        # sticks until something else happens to paint (Claude, row
        # 1879: 0 repaints on drag-out before this).
        if self._armed:
            self.update()
        super().mouseMoveEvent(e)

    def show_hover(self):
        return self._hover and self.isEnabled() and self._clickable()

    def show_pressed(self):
        return (self._armed and self.isEnabled()
                and self.rect().contains(self.mapFromGlobal(QCursor.pos())))

    def mousePressEvent(self, e):
        if (self._clickable() and self.isEnabled()
                and e.button() == Qt.MouseButton.LeftButton):
            self._armed = True; self.update(); e.accept(); return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if self._armed and e.button() == Qt.MouseButton.LeftButton:
            inside = self.rect().contains(e.position().toPoint())
            self._armed = False; self.update()
            if inside and self.isEnabled():
                self._activate(); e.accept(); return
        super().mouseReleaseEvent(e)

    def _activate(self):
        pass

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._activate(); e.accept(); return
        if e.key() == Qt.Key.Key_Space:
            # Native shape, as on the button base: Space arms on the
            # press and fires on the release, so it can be taken back.
            if not e.isAutoRepeat():
                self._space_armed = True
            e.accept(); return
        if e.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            peers = [w for w in self.window().findChildren(type(self))
                     if w.focusPolicy() != Qt.FocusPolicy.NoFocus
                     and w.isVisible() and w.isEnabled()]
            if self in peers and len(peers) > 1:
                step = 1 if e.key() == Qt.Key.Key_Down else -1
                peers[(peers.index(self) + step) % len(peers)].setFocus(
                    Qt.FocusReason.TabFocusReason)
                e.accept(); return
        super().keyPressEvent(e)


class NoFocusRectStyle(QProxyStyle):
    """Drops the platform style's dotted focus rectangle on Studio's
    own painted controls.

    Every control Studio paints itself (the tabs, the buttons, the
    rows) carries a focus_id property and paints its own keyboard
    focus ring (focus_ring: solid white and ink) when focus arrives
    by keyboard. On a real desktop the platform style ALSO draws its
    dotted focus rectangle (PE_FrameFocusRect) around the focused
    control, which reads as a stray dotted box over the design
    (Brandon, Dec 28, 2026). That one primitive is all this proxy
    touches, and only for widgets carrying a focus_id: focus itself,
    the Tab order and Enter behave exactly as before, and stock Qt
    widgets (the dialogs' radio buttons and combo boxes, which have
    no painted ring of their own) keep the native rectangle as their
    focus cue."""

    def drawPrimitive(self, element, option, painter, widget=None):
        if (element == QStyle.PrimitiveElement.PE_FrameFocusRect
                and widget is not None
                and widget.property("focus_id") is not None):
            return
        super().drawPrimitive(element, option, painter, widget)


def install_app_style(app):
    """Wrap the application's style in NoFocusRectStyle. Called once
    by _main_inner when the real app starts; the tests call it too."""
    app.setStyle(NoFocusRectStyle(app.style()))


class ElideLabel(QLabel):
    """Board F2: long names elide in the middle, full name in the tooltip
    and the screen-reader description, never hard-clipped."""

    def __init__(self, text):
        super().__init__(str(text))
        self.full = str(text)
        self.setToolTip(self.full)
        self.setAccessibleName(self.full)
        self.setAccessibleDescription(self.full)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Preferred)

    def minimumSizeHint(self):
        return QSize(48, self.fontMetrics().height())

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.full) + 4,
                     self.fontMetrics().height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        shown = self.fontMetrics().elidedText(
            self.full, Qt.TextElideMode.ElideMiddle, max(self.width(), 24))
        if shown != self.text():
            self.setText(shown)


def elide(text, size=14, color=W, weight=500):
    lab = ElideLabel(text)
    lab.setFont(F(size, weight))
    lab.setStyleSheet(f"color:{color.name()};background:transparent;border:0;")
    return lab


class ScaledSvg(QWidget):
    """Board banner at up to its design width, shrinking with the window
    instead of forcing a sideways scroll at desktop scaling."""

    def __init__(self, path, design_w=620, design_h=171):
        super().__init__()
        self.path, self.design_w, self.design_h = path, design_w, design_h
        self._cache = {}
        self.setAccessibleName("JSRF Encore banner")
        policy = QSizePolicy(QSizePolicy.Policy.Expanding,
                             QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setMaximumWidth(design_w)

    def heightForWidth(self, w):
        return round(min(w, self.design_w) * self.design_h / self.design_w)

    def sizeHint(self):
        return QSize(self.design_w, self.design_h)

    def minimumSizeHint(self):
        return QSize(220, self.heightForWidth(220))

    def paintEvent(self, _):
        w = max(min(self.width(), self.design_w), 1)
        h = max(self.heightForWidth(w), 1)
        if (w, h) not in self._cache:
            self._cache = {(w, h): svg_pm(self.path, w, h)}
        QPainter(self).drawPixmap(0, 0, self._cache[(w, h)])


# ------------------------------------------------------------ paint widgets
class Chip(QWidget):
    KINDS = {"ok": (C1, "ok"), "bad": (RED, "bad"), "warn": (Y1, "warn"),
             "info": (C1, "info"), "mute": (DIM, "dot"), "y": (Y1, "dot"),
             "pink": (PINK, "info")}

    def __init__(self, text, kind="mute", icon=None):
        super().__init__()
        self.text = text.upper()
        self.color, default = self.KINDS[kind]
        self.icon = icon or default
        self.setAccessibleName(text)
        self.setFixedHeight(23)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(QFontMetrics(F(11, 800, ls=.04)).horizontalAdvance(self.text) + 38, 23)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), WELL)
        p.drawPixmap(7, 5, icon_pm(self.icon, self.color, 14))
        p.setFont(F(11, 800, ls=.04)); p.setPen(self.color)
        p.drawText(QRectF(25, 0, self.width() - 28, 23),
                   Qt.AlignmentFlag.AlignVCenter, self.text)


class Btn(_Button):
    """Board button: gradient, italic 900, primary = yellow, 13px cut, shadow."""

    def __init__(self, text, kind="", icon=None, small=False, on_click=None,
                 focus_id=None, desc=None):
        super().__init__()
        self.setText(text if kind in ("ghost","raw") else text.upper())
        self.kind = kind; self.icon = icon
        self.small = small
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(34 if small else 44)
        self.setAccessibleName(text)
        if desc:
            self.setAccessibleDescription(desc); self.setToolTip(desc)
        self.setProperty("focus_id", focus_id or f"btn:{text}")
        if on_click:
            self.clicked.connect(lambda _checked=False, f=on_click: f())

    def _font(self):
        return F(11.5 if self.small else 13, 900, italic=True, ls=.06)

    def sizeHint(self):
        w = QFontMetrics(self._font()).horizontalAdvance(self.text())
        return QSize(w + (24 if self.small else 36) + (24 if self.icon else 0)
                     + (3 if self.kind == "primary" else 0),
                     34 if self.small else 44)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        on = self.isEnabled()
        if self.kind == "hlink":
            p.setFont(F(13, 900, True, .06))
            p.setPen(DIM if self.show_pressed() else W)
            p.drawText(QRectF(4, 0, w - 4, h), Qt.AlignmentFlag.AlignVCenter, self.text())
            if self.show_hover():  # a link underlines, like links do
                tw = QFontMetrics(F(13, 900, True, .06)).horizontalAdvance(self.text())
                p.setPen(QPen(W, 1))
                p.drawLine(QPointF(4, h / 2 + 10), QPointF(4 + tw, h / 2 + 10))
            if self.show_focus():
                focus_ring(p, QRectF(0, 2, w, h - 4))
            return
        if self.kind == "ghost":
            color = C1 if on else DISTX
            if self.show_pressed():
                color = C1.darker(115)
            elif self.show_hover():
                color = C1.lighter(125)
            p.setFont(F(13, 700)); p.setPen(color)
            p.drawText(QRectF(4, 0, w - 4, h), Qt.AlignmentFlag.AlignVCenter, self.text())
            if self.show_focus():
                focus_ring(p, QRectF(0, 2, w, h - 4))
            return
        if HC:  # F3: plain system rectangles, no cut, shadow or gradient
            primary = self.kind == "primary" and on
            p.setBrush(Y1 if primary else DISBG if not on else KBD)
            p.setPen(QPen(LINE, 1)); p.drawRect(QRectF(1, 1, w - 2, h - 2))
            color = INK if primary else BTNTX if on else DISTX
            x = 12 if self.small else 18
            if self.icon:
                p.drawPixmap(x, (h - 16) // 2, icon_pm(self.icon, color, 16))
                x += 24
            p.setFont(self._font()); p.setPen(color)
            p.drawText(QRectF(x, 0, w - x - 6, h),
                       Qt.AlignmentFlag.AlignVCenter, self.text())
            if self.show_focus():
                focus_ring(p, QRectF(0, 0, self.width(), self.height()))
            return
        if self.kind == "primary" and on:
            w -= 3; h -= 3
            cut = 13
            poly = QPolygonF([QPointF(0, 0), QPointF(w - cut, 0), QPointF(w, cut),
                              QPointF(w, h), QPointF(0, h)])
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(INK)
            p.drawPolygon(poly.translated(3, 3))
            if self.show_pressed():  # the button sinks onto its shadow
                poly = poly.translated(2, 2)
            top, bot = ((Y1.lighter(108), Y2.lighter(108)) if self.show_hover()
                        else (Y1, Y2))
            p.setBrush(grad(0, 0, 0, h, top, bot)); p.setPen(QPen(INK, 2))
            p.drawPolygon(poly)
            if self.show_pressed():  # keep the label with the sunken face
                p.translate(2, 2)
            color = INK
        elif not on:
            p.setBrush(DISBG); p.setPen(QPen(TBORD, 2))
            p.drawRect(QRectF(1, 1, w - 2, h - 2)); color = DISTX
        else:
            top, bot, bord = QColor("#262631"), QColor("#16161e"), FBORD
            if self.show_pressed():
                top, bot = QColor("#191922"), QColor("#0e0e13")
            elif self.show_hover():
                top, bot = QColor("#2e2e3a"), QColor("#1c1c26")
                bord = FBORD.lighter(150)
            p.setBrush(grad(0, 0, 0, h, top, bot))
            p.setPen(QPen(bord, 2)); p.drawRect(QRectF(1, 1, w - 2, h - 2))
            color = W
        x = 12 if self.small else 18
        if self.icon:
            p.drawPixmap(x, (h - 16) // 2, icon_pm(self.icon, color, 16)); x += 24
        p.setFont(self._font()); p.setPen(color)
        p.drawText(QRectF(x, 0, w - x - 6, h), Qt.AlignmentFlag.AlignVCenter, self.text())
        if self.kind == "primary" and on and self.show_pressed():
            p.translate(-2, -2)  # the ring belongs on the widget, not the sink
        if self.show_focus():
            focus_ring(p, QRectF(0, 0, self.width(), self.height()))


class TabBtn(_Button):
    def __init__(self, text, on=False, mini=None, att=False, on_click=None):
        super().__init__()
        self.setText(text.upper()); self.on = on; self.mini = mini; self.att = att
        self.setFixedHeight(43); self.setCursor(Qt.CursorShape.PointingHandCursor)
        said = [text] + (["prep only"] if mini else []) \
            + (["needs you"] if att else []) + (["selected"] if on else [])
        self.setAccessibleName(", ".join(said))
        self.setProperty("focus_id", f"tab:{text}")
        if on_click:
            self.clicked.connect(lambda _checked=False, f=on_click: f())

    def sizeHint(self):
        w = QFontMetrics(F(15, 900, True, .08)).horizontalAdvance(self.text()) + 54
        if self.mini:
            w += QFontMetrics(F(10, 800, True, .06)).horizontalAdvance(self.mini) + 22
        if self.att:
            w += 96
        return QSize(w, 43)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if HC:  # F3: rectangular tabs, system colours, state in words too
            p.setBrush(Y1 if self.on else KBD if self.isEnabled() else DISBG)
            p.setPen(QPen(LINE, 1))
            p.drawRect(QRectF(1, 1, self.width() - 2, 38))
            p.setFont(F(15, 900, True, .08))
            p.setPen(INK if self.on else BTNTX if self.isEnabled() else DISTX)
            p.drawText(QRectF(20, 0, self.width() - 24, 40),
                       Qt.AlignmentFlag.AlignVCenter, self.text())
            if self.show_focus():
                focus_ring(p, QRectF(0, 0, self.width(), 40))
            return
        poly, s = skew_poly(self.width() - 3, 40, 14)
        if self.on:
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(INK)
            p.drawPolygon(poly.translated(3, 3))
            top, bot = ((Y1.darker(104), Y2.darker(110)) if self.show_pressed()
                        else (Y1, Y2))
            p.setBrush(grad(0, 0, 0, 40, top, bot)); p.setPen(Qt.PenStyle.NoPen)
        elif not self.isEnabled():  # busy disables the tabs; say so in paint
            p.setBrush(WELL); p.setPen(QPen(TBORD, 1))
        elif self.show_pressed():
            p.setBrush(BLACK); p.setPen(QPen(TBORD, 1))
        elif self.show_hover():
            p.setBrush(QColor("#16161f")); p.setPen(QPen(TBORD, 1))
        else:
            p.setBrush(WELL2); p.setPen(QPen(TBORD, 1))
        p.drawPolygon(poly)
        color = INK if self.on else W if self.isEnabled() else DIM2
        x = s / 2 + 20
        p.setFont(F(15, 900, True, .08)); p.setPen(color)
        p.drawText(QRectF(x, 0, self.width(), 40), Qt.AlignmentFlag.AlignVCenter, self.text())
        x += QFontMetrics(F(15, 900, True, .08)).horizontalAdvance(self.text()) + 9
        tag, bg, fg = ((self.mini, INK if self.on else KBD, Y1 if self.on else DIM)
                       if self.mini else ("NEEDS YOU", RED, INK) if self.att else (None, None, None))
        if tag:
            tw = QFontMetrics(F(10, 800, True, .06)).horizontalAdvance(tag) + 12
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(bg)
            p.drawRect(QRectF(x, 12, tw, 16))
            p.setFont(F(10, 800, True, .06)); p.setPen(fg)
            p.drawText(QRectF(x, 12, tw, 16), Qt.AlignmentFlag.AlignCenter, tag)
        if self.show_focus():
            focus_ring(p, QRectF(0, 0, self.width(), 40))


class Pill(QWidget):
    def __init__(self, icon, segments, alert=False):
        super().__init__()
        self.icon, self.segments, self.alert = icon, segments, alert
        self.setAccessibleName("".join(t for t, _b in segments).strip())
        self.setFixedHeight(36)

    def sizeHint(self):
        w = sum(QFontMetrics(F(12.5, 700 if b else 500)).horizontalAdvance(t)
                for t, b in self.segments)
        return QSize(w + 52, 36)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        poly, s = skew_poly(self.width(), 36, 6)
        p.setBrush(WELL); p.setPen(QPen(RED if self.alert else QColor("#2c2d36"), 1))
        if HC:
            p.setPen(QPen(LINE, 1)); p.drawRect(QRectF(1, 1, self.width() - 2, 34))
            s = 0
        else:
            p.drawPolygon(poly)
        p.drawPixmap(int(s / 2 + 11), 10,
                     icon_pm(self.icon, RED if self.alert else C1, 16))
        x = s / 2 + 35
        for text, bold in self.segments:
            f = F(12.5, 700 if bold else 500)
            p.setFont(f); p.setPen(TX if bold else DIM)
            p.drawText(QRectF(x, 0, self.width(), 36), Qt.AlignmentFlag.AlignVCenter, text)
            x += QFontMetrics(f).horizontalAdvance(text)


class Strip(QWidget):
    """Section label with the 12px top-right slant."""

    def __init__(self, text):
        super().__init__()
        self.text = text.upper(); self.setFixedHeight(26)
        self.setAccessibleName(text)

    def sizeHint(self):
        return QSize(QFontMetrics(F(12.5, 900, True, .1)).horizontalAdvance(self.text) + 36, 26)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), 26
        if HC:  # F3: a plain labelled strip, no slashes or slant
            p.fillRect(self.rect(), WELL)
            p.setFont(F(12.5, 900, True, .1)); p.setPen(W)
            p.drawText(QRectF(8, 0, w - 8, h), Qt.AlignmentFlag.AlignVCenter,
                       self.text)
            return
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(BLACK)
        p.drawPolygon(QPolygonF([QPointF(0, 0), QPointF(w - 12, 0),
                                 QPointF(w, h), QPointF(0, h)]))
        p.setBrush(W)
        p.setFont(F(12.5, 900, True, .1)); p.setPen(W)
        p.drawText(QRectF(10, 0, w - 10, h), Qt.AlignmentFlag.AlignVCenter, self.text)


class DripRule(QWidget):
    """kit.py drip_rule(), same seed and points, recomputed per width."""

    def __init__(self):
        super().__init__(); self.setFixedHeight(32); self._cache = {}

    def paintEvent(self, _):
        w = self.width()
        if HC:  # F3: one plain system-highlight rule, no drips
            QPainter(self).fillRect(QRectF(0, 14, w, 3), C1)
            return
        if w not in self._cache:
            pm = QPixmap(max(w, 1) * 2, 64); pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm); p.scale(2, 2)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            r = random.Random(7); top, bot, x = [], [], 0
            while x <= w:
                top.append(QPointF(x, 5 + r.uniform(-1.6, 1.6)))
                bot.append(QPointF(x, 12 + r.uniform(-1.8, 1.8))); x += 6
            poly = QPolygonF(top + bot[::-1])
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(C1); p.drawPolygon(poly)
            deep = QColor(C2); deep.setAlphaF(.35); p.setBrush(deep)
            p.drawPolygon(poly.translated(0, 3))
            for dx in (92, 430, 455, 810, 1140, 1290):
                if dx > w:
                    continue
                length = r.randint(8, 16)
                pen = QPen(C2, 2.4); pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen); p.drawLine(QPointF(dx, 10), QPointF(dx, 12 + length))
                p.setPen(Qt.PenStyle.NoPen); p.setBrush(C2)
                p.drawEllipse(QPointF(dx, 13 + length), 2.4, 2.4)
            p.end(); pm.setDevicePixelRatio(2); self._cache = {w: pm}
        QPainter(self).drawPixmap(0, 0, self._cache[w])


class Row(_Focusable):
    """List row; selected = graffiti yellow bar only (no outline box,
    Dec 17), plus drips and the spray can."""

    def __init__(self, sel=False, seed=3, on_click=None, min_h=42,
                 name="", desc=""):
        super().__init__()
        self.sel, self.seed, self.on_click = sel, seed, on_click
        self.box = QHBoxLayout(self)
        self.box.setContentsMargins(22 if sel else 12, 6, 12, 16 if sel else 6)
        self.box.setSpacing(12)
        self.setMinimumHeight(min_h + (12 if sel else 0))
        if name:
            self.setAccessibleName(name + (", selected" if sel else ""))
            self.setProperty("focus_id", f"row:{name}")
        if desc:
            self.setAccessibleDescription(desc)
        if on_click:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _clickable(self):
        return self.on_click is not None

    def _activate(self):
        if self.on_click:
            self.on_click()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.sel:
            if self.show_hover():  # a wash, never a box (Dec 17 selection rule)
                wash = QColor(W)
                wash.setAlpha(30 if self.show_pressed() else 16)
                p.fillRect(self.rect(), wash)
            p.setPen(QPen(DIV, 1))
            p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
            if self.show_focus():  # keyboard focus ring, not selection
                focus_ring(p, QRectF(0, 0, self.width(), self.height()))
            return
        if HC:  # F3: selection is the system highlight, word kept in name
            p.fillRect(self.rect(), Y1)
            if self.show_focus():
                focus_ring(p, QRectF(0, 0, self.width(), self.height()))
            return
        x, w, h = 10, self.width() - 10, self.height() - 12
        p.setBrush(grad(x, 0, x + w, 0, Y1, Y2))
        p.setPen(Qt.PenStyle.NoPen)  # just the graffiti yellow bar, no box
        p.drawRect(QRectF(x, 1, w, h - 1))
        r = random.Random(self.seed)  # kit.py sel_drips()
        for dx in (40, 150, 260, 420, 560, 700):
            if dx > w - 10:
                continue
            length = r.randint(4, 10)
            pen = QPen(Y2, 2.6); pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen); p.drawLine(QPointF(x + dx, h), QPointF(x + dx, h + length))
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(Y2)
            p.drawEllipse(QPointF(x + dx, h + length + 1), 2.6, 2.6)
        cy = h / 2  # spray can, 14x30 at the left edge
        p.setBrush(Y1); p.setPen(QPen(INK, 2))
        p.drawRect(QRectF(2, cy - 21, 10, 5))
        p.setBrush(grad(0, cy - 15, 0, cy + 15, Y1, Y2))
        p.drawRect(QRectF(0, cy - 15, 14, 30))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(INK)
        p.drawRect(QRectF(2, cy - 6, 10, 4))
        if self.show_focus():  # keyboard focus only; selection is the bar
            focus_ring(p, QRectF(0, 0, self.width(), self.height()))


class Meter(QWidget):
    def __init__(self, frac, yellow=False, h=10, label=""):
        super().__init__(); self.frac = max(0.0, min(1.0, frac))
        self.yellow = yellow; self.setFixedHeight(h)
        if label:
            self.setAccessibleName(label)

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), TRACK)
        a, b = (Y1, Y2) if self.yellow else (C1, C2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad(0, 0, self.width(), 0, a, b))
        p.drawRect(QRectF(0, 0, self.width() * self.frac, self.height()))


class SegBar(QWidget):
    """32 slanted cells for 64 places; lights round(count/2), never the
    board's wrong 9-of-32-for-9-of-64 proportion."""

    def __init__(self, count):
        super().__init__(); self.count = count; self.setFixedSize(32 * 12, 30)
        self.setAccessibleName(f"{count} of {MAX_ACTIVE_TRACKS} places used")

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        lit = round(self.count / 2)
        for i in range(32):
            x = i * 12
            if HC:  # F3: plain cells with a system border
                p.setBrush(Y1 if i < lit else KBD); p.setPen(QPen(LINE, 1))
                p.drawRect(QRectF(x + 1, 1, 9, 12))
                continue
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad(0, 0, 0, 14, Y1, Y2) if i < lit else KBD)
            p.drawPolygon(QPolygonF([QPointF(x + 3.5, 0), QPointF(x + 12.5, 0),
                                     QPointF(x + 9, 14), QPointF(x, 14)]))
        p.setFont(F(12.5, 700)); p.setPen(Y1)
        p.drawText(QRectF(0, 15, 30, 15), Qt.AlignmentFlag.AlignVCenter, str(self.count))
        p.setFont(F(12.5, 500)); p.setPen(DIM2)
        w = QFontMetrics(F(12.5, 700)).horizontalAdvance(str(self.count))
        p.drawText(QRectF(w + 4, 15, 200, 15), Qt.AlignmentFlag.AlignVCenter,
                   f"of {MAX_ACTIVE_TRACKS} places used")


class Toggle(_Button):
    def __init__(self, on, sel=False, on_click=None, label="", desc=""):
        super().__init__(); self.on, self.sel = on, sel
        self.setFixedSize(68, 26); self.setCursor(Qt.CursorShape.PointingHandCursor)
        state = "on" if on else "off"
        self.setAccessibleName(f"{label}: {state}" if label else state.title())
        if desc:
            self.setAccessibleDescription(desc)
        self.setProperty("focus_id", f"toggle:{label}")
        if on_click:
            self.clicked.connect(lambda _checked=False, f=on_click: f())

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setBrush(DISBG); p.setPen(QPen(TBORD, 1))
            p.drawRect(QRectF(0, 2, 22, 22))
            if self.on:
                p.drawPixmap(4, 6, icon_pm("ok", DISTX, 14))
            p.setFont(F(12, 800, ls=.06)); p.setPen(DISTX)
            p.drawText(QRectF(30, 0, 38, 26), Qt.AlignmentFlag.AlignVCenter,
                       "ON" if self.on else "OFF")
            return
        bord = INK if self.sel else C1 if self.on else FBORD
        if self.show_hover() and not self.sel:
            bord = bord.lighter(150)
        fill = C1 if self.on else KBD
        if self.show_pressed():
            fill = fill.darker(112)
        p.setBrush(fill)
        p.setPen(QPen(bord, 1))
        p.drawRect(QRectF(0, 2, 22, 22))
        if self.on:
            p.drawPixmap(4, 6, icon_pm("ok", INK, 14))
        p.setFont(F(12, 800, ls=.06))
        p.setPen(INK if self.sel else W if self.on else DIM)
        p.drawText(QRectF(30, 0, 38, 26), Qt.AlignmentFlag.AlignVCenter,
                   "ON" if self.on else "OFF")
        if self.show_focus():
            focus_ring(p, QRectF(0, 0, 68, 26))


class RadioCard(_Button):
    """A whole-card choice: Tab reaches it, Enter or Space picks it."""

    def __init__(self, on, on_click=None):
        super().__init__(); self.on = on
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if on_click:
            self.clicked.connect(lambda _checked=False, f=on_click: f())

    def sizeHint(self):
        return self.layout().sizeHint() if self.layout() else super().sizeHint()

    def minimumSizeHint(self):
        return self.sizeHint()

    def hasHeightForWidth(self):
        return bool(self.layout()) and self.layout().hasHeightForWidth()

    def heightForWidth(self, w):
        return self.layout().totalHeightForWidth(w) if self.layout() else -1

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), PANEL)
        if not self.isEnabled():
            bord = TBORD
        elif self.on or self.show_pressed():
            bord = Y1
        elif self.show_hover():
            bord = FBORD.lighter(170)
        else:
            bord = TBORD
        p.setPen(QPen(bord, 1))
        p.drawRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1))
        if self.show_focus():
            focus_ring(p, QRectF(0, 0, self.width(), self.height()))


class SkewChip(_Button):
    """Jump / step chips."""

    def __init__(self, text, on=False, done=False, on_click=None, focus_id=None):
        super().__init__(); self.setText(text.upper()); self.on = on; self.done = done
        self.clickable = on_click is not None
        self.setFixedHeight(24)
        self.setAccessibleName(text + (", selected" if on and on_click else
                                       ", current step" if on else
                                       ", done" if done else ""))
        self.setProperty("focus_id", focus_id or f"chip:{text}")
        if on_click:
            self.clicked.connect(lambda _checked=False, f=on_click: f())
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:  # a label or step marker is not a control; keep it out of Tab
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def sizeHint(self):
        return QSize(QFontMetrics(F(10.5, 800, True, .08)).horizontalAdvance(self.text()) + 26, 24)

    def show_hover(self):
        return self.clickable and super().show_hover()

    def show_pressed(self):
        return self.clickable and super().show_pressed()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        poly, s = skew_poly(self.width(), 24, 12)
        fill = C1 if self.on else WELL2
        if self.clickable and not self.isEnabled():
            fill = WELL
        elif self.clickable and self.show_pressed():
            fill = fill.darker(115)
        elif self.clickable and self.show_hover():
            fill = fill.lighter(125)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(fill)
        if HC:
            p.setPen(QPen(LINE, 1))
            p.drawRect(QRectF(1, 1, self.width() - 2, 22)); s = 0
        else:
            p.drawPolygon(poly)
        p.setFont(F(10.5, 800, True, .08))
        p.setPen(INK if self.on else C1 if self.done else W
                 if self.isEnabled() or not self.clickable else DISTX)
        p.drawText(QRectF(s / 2, 0, self.width() - s, 24),
                   Qt.AlignmentFlag.AlignCenter, self.text())
        if self.show_focus():  # slanted paint, rectangular ring (board F2)
            focus_ring(p, QRectF(0, 0, self.width(), 24))


class Mark(QWidget):
    """Icon (rotated -4) + wordmark with the two hard shadows + STUDIO chip."""

    def __init__(self):
        super().__init__(); self.setFixedSize(330, 58)
        self.setAccessibleName("Encore Studio")
        self.icon = svg_pm(ASSETS / "encore-icon.svg", 48, 48)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if HC:  # F3: plain system text, no artwork, shadows or rotation
            p.setFont(F(26, 700)); p.setPen(W)
            p.drawText(QRectF(4, 0, self.width() - 8, self.height()),
                       Qt.AlignmentFlag.AlignVCenter, "Encore STUDIO")
            return
        p.save(); p.translate(24, 30); p.rotate(-4)
        p.drawPixmap(-24, -24, self.icon); p.restore()
        real = DISPLAY == "Sedgwick Ave Display"
        word = "Encore" if real else "ENCORE"
        font = F(44, 400 if real else 900, italic=not real, display=True,
                 ls=0 if real else -0.02)
        p.setFont(font)
        for dx, dy, color in ((4, 4, INK), (2, 2, C2), (0, 0, Y1)):
            p.setPen(color)
            p.drawText(QRectF(58 + dx, 4 + dy, 210, 52),
                       Qt.AlignmentFlag.AlignVCenter, word)
        x = 62 + QFontMetrics(font).horizontalAdvance(word)
        p.save(); p.translate(x, 30)
        poly, _s = skew_poly(82, 22, 10)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(C1); p.drawPolygon(poly)
        p.setFont(F(13, 900, True, .16)); p.setPen(INK)
        p.drawText(QRectF(2, 0, 82, 22), Qt.AlignmentFlag.AlignCenter, "STUDIO")
        p.restore()


# ------------------------------------------------------------------- layout
def vbox(parent=None, margins=(0, 0, 0, 0), spacing=6):
    b = QVBoxLayout(parent); b.setContentsMargins(*margins); b.setSpacing(spacing)
    return b


def hbox(parent=None, margins=(0, 0, 0, 0), spacing=10):
    b = QHBoxLayout(parent); b.setContentsMargins(*margins); b.setSpacing(spacing)
    return b


def panel(bg=PANEL, border=LINE):
    f = QFrame()
    f.setStyleSheet(f"QFrame{{background:{bg.name()};border:1px solid {border.name()};}}")
    return f


def _page_name(page):
    """The tab name a page is shown under (the target page is Folder:
    it holds an SD card or an install folder, and calling it Card
    named only one of them). Graffiti and Mods are separate tabs
    since the Dec 28 split, so their keys title-case to their names."""
    return {"card": "Folder"}.get(page, str(page).title())


def section(title, right=None, right_widget=None):
    w = QWidget(); b = hbox(w, spacing=10); b.setContentsMargins(0, 8, 0, 2)
    b.addWidget(Strip(title), 0, Qt.AlignmentFlag.AlignVCenter); b.addStretch(1)
    if right_widget is not None:
        b.addWidget(right_widget)
    elif right:
        b.addWidget(L(right, 12.5, DIM2), 0, Qt.AlignmentFlag.AlignVCenter)
    return w


def note(text, size=12.5, color=DIM2):
    return L(text, size, color, wrap=True)


def card_box(title, body, title_color=DIM2):
    f = panel(CARD); b = vbox(f, (16, 12, 16, 12), 5)
    if title:
        b.addWidget(L(title.upper(), 11, title_color, 800, True, ls=.08))
    b.addWidget(L(body, 14, W, wrap=True) if isinstance(body, str) else body)
    return f


def banner(kind, title, body):
    colors = {"red": ("#1d0f14", RED, "warn"), "y": ("#1f1a0b", Y1, "warn"),
              "c": ("#0b1a1f", C1, "info")}
    bg, accent, icon = colors[kind]
    if HC:  # F3: no hard-coded dark ground; system Base with Highlight edge
        bg = WELL.name()
    f = QFrame()
    f.setStyleSheet(f"QFrame{{background:{bg};border:1px solid {accent.name()};"
                    f"border-left:6px solid {accent.name()};}}")
    b = hbox(f, (14, 10, 14, 10), 14)
    ic = QLabel(); ic.setPixmap(icon_pm(icon, accent, 22)); ic.setFixedSize(22, 22)
    ic.setStyleSheet("background:transparent;border:0;")
    b.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
    col = vbox(spacing=2)
    col.addWidget(L(title.upper(), 14, accent, 900, True, ls=.03))
    col.addWidget(L(body, 13.5, TX, wrap=True))
    b.addLayout(col, 1)
    return f


def help_rail(title, paras, extra=None):
    # 372 is the board width at design size; below it the rail gives room
    # back instead of squeezing the list off a scaled desktop.
    f = panel(RAIL); f.setMinimumWidth(260); f.setMaximumWidth(372)
    b = vbox(f, (18, 16, 18, 16), 10)
    chip = SkewChip("Help", on=True); chip.setFixedWidth(58)
    b.addWidget(chip, 0, Qt.AlignmentFlag.AlignLeft)
    b.addWidget(L(title.upper(), 16, Y1, 900, True, wrap=True, ls=.06))
    # Text scrolls, actions stay pinned: at short/narrow sizes the
    # paragraphs otherwise squeeze the buttons off the rail.
    scroll = QScrollArea(); scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(
        Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setStyleSheet(
        "QScrollArea{background:transparent;border:0;}"
        f"QScrollBar:vertical{{background:{WELL.name()};width:10px;}}"
        f"QScrollBar::handle:vertical{{background:{FBORD.name()};}}"
        "QScrollBar::add-line,QScrollBar::sub-line{height:0;}")
    inner = QWidget(); inner.setStyleSheet("background:transparent;")
    ib = vbox(inner, (0, 0, 12, 0), 10)
    for text in paras:
        lab = L(text, 13.5, RAILTX, wrap=True)
        lab.setTextFormat(Qt.TextFormat.RichText)
        ib.addWidget(lab)
    ib.addStretch(1); scroll.setWidget(inner); b.addWidget(scroll, 1)
    if extra is not None:
        b.addWidget(extra)
    return f


def actionbar(*items):
    f = panel(WELL, TBORD); b = hbox(f, (12, 10, 12, 10), 12)
    for it in items:
        if it is None:
            b.addStretch(1)
        elif isinstance(it, str):
            b.addWidget(note(it), 1)
        else:
            b.addWidget(it, 0, Qt.AlignmentFlag.AlignVCenter)
    return f


def field(text="", placeholder="", width=None, mono=False, name=""):
    e = QLineEdit(text); e.setPlaceholderText(placeholder)
    e.setFont(F(13 if mono else 14, 500, mono=mono)); e.setMinimumHeight(38)
    e.setStyleSheet(f"QLineEdit{{background:{WELL.name()};border:1px solid "
                    f"{FBORD.name()};color:{TX.name()};padding:0 10px;}}"
                    f"QLineEdit:focus{{border:2px solid {TX.name()};}}")
    if width:  # a ceiling, not a hard width that clips a narrow window
        e.setMinimumWidth(min(150, width)); e.setMaximumWidth(width)
    if name:
        e.setAccessibleName(name); e.setProperty("focus_id", f"field:{name}")
    return e


def empty_box(title, body):
    """One honest empty state: what is not here, and the real next step."""
    f = panel(CARD); b = vbox(f, (16, 14, 16, 14), 5)
    b.addWidget(L(title, 14.5, W, 700, wrap=True))
    b.addWidget(L(body, 13.5, DIM, wrap=True))
    return f


def busy_bar():
    """Indeterminate, and only while a worker thread is really running,
    for core calls that report no counts. Never a time remaining."""
    bar = QProgressBar()
    bar.setRange(0, 0); bar.setTextVisible(False); bar.setFixedHeight(14)
    bar.setAccessibleName("Working. Studio does not know a percentage.")
    bar.setStyleSheet(
        f"QProgressBar{{background:{TRACK.name()};border:0;}}"
        "QProgressBar::chunk{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,"
        f"stop:0 {Y1.name()},stop:1 {Y2.name()});}}")
    return bar


def lbl(text):
    return L(text.upper(), 11, DIM2, 800, True, ls=.08)


def dur(seconds):
    if seconds is None:
        return "-"
    t = int(round(seconds)); return f"{t // 60}:{t % 60:02d}"


def free_of(path):
    """(free, total) in bytes, or (None, None) when the space cannot
    be read (audit M10): unknown is not zero, and no caller may turn
    an unreadable volume into a claim of "0 bytes free"."""
    try:
        u = shutil.disk_usage(nearest_existing(Path(path)))
        return u.free, u.total
    except OSError:
        return None, None


def esc(text):
    """Dynamic names and core text inside the help rail's rich text."""
    return html.escape(str(text))


def when_text(created_utc):
    """A real record time in local time, or the record's own text."""
    if not created_utc:
        return "Time not recorded"
    try:
        return datetime.fromisoformat(
            str(created_utc).replace("Z", "+00:00")).astimezone().strftime(
                "%Y-%m-%d %H:%M")
    except ValueError:
        return str(created_utc)


def progress_bar(name):
    """Determinate bar, 0 to 1000, driven only by a core callback."""
    bar = busy_bar()
    bar.setRange(0, 1000); bar.setValue(0); bar.setAccessibleName(name)
    return bar


class Ground(QWidget):
    def paintEvent(self, _):
        p = QPainter(self)
        if HC:  # F3: flat system window colour, no halftone
            p.fillRect(self.rect(), PANEL)
            return
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad(0, 0, self.width(), self.height(),
                        QColor("#1a1b23"), QColor("#0b0b10")))
        p.drawRect(self.rect())


FRAME_CUT = 22  # the board's frame cut: a 22px leg off the top-right
                # corner, and off the bottom-left (Brandon, Dec 28, 2026)


def frame_cut_polygon(w, h, bottom_left=True):
    """The frame's outline for a w x h rect: the top-right corner is
    cut on the diagonal and so is the bottom-left (kit.py .frame
    clip-path, 22px legs); the other two corners stay square.
    Anything painted inside the frame, the title strip and the footer
    included, must stay inside this outline or it fills a cut back in
    and the corner reads square. The title strip passes
    bottom_left=False: it sits at the top of the window, so the
    bottom-left cut is no part of its own rect's outline, and its
    paint stays exactly what it was before the second cut."""
    pts = [QPointF(0, 0), QPointF(w - FRAME_CUT, 0),
           QPointF(w, FRAME_CUT), QPointF(w, h)]
    if bottom_left:
        pts += [QPointF(FRAME_CUT, h), QPointF(0, h - FRAME_CUT)]
    else:
        pts += [QPointF(0, h)]
    return QPolygonF(pts)


class Frame(QWidget):
    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        if HC:  # F3: a plain rectangle in the system window colour
            p.setBrush(PANEL); p.setPen(QPen(LINE, 1))
            p.drawRect(QRectF(1, 1, w - 2, h - 2))
            return
        p.setBrush(QColor("#141419")); p.setPen(QPen(QColor("#2c2d36"), 1))
        p.drawPolygon(frame_cut_polygon(w, h))


def _still_alive(obj):
    """True while the C++ side of a Qt object still exists. A worker
    callback can be delivered after its window has been torn down;
    touching the widgets then raises "Internal C++ object already
    deleted" and, on the pinned PySide6, killed the test process in
    teardown (0.1.1 release gate, Dec 21, 2026)."""
    try:
        from shiboken6 import isValid
        return isValid(obj)
    except Exception:
        return True


def _log_line(text):
    """One line in Studio's own log (studio.log in the settings
    folder), so a swallowed failure can still be diagnosed later.
    Best effort by design: logging must never break the thing it is
    reporting on, so every failure here is dropped."""
    try:
        folder = studio_settings.settings_dir()
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(folder / "studio.log", "a", encoding="utf-8") as fh:
            fh.write(f"{stamp} {text}\n")
    except Exception:
        pass


def _call_work(fn, emit):
    """The one work contract: the work function always receives the
    emit callable, whether or not it reports progress. A callable
    that takes no emit broke two shipped buttons before this was made
    uniform (audit C1, Dec 21, 2026)."""
    return fn(emit)


class _Worker(QObject):
    """The work contract as a QObject, kept for callers and tests that
    run a work function in place. Studio's own background work does
    not use it: it runs through _Job (see below), which keeps every Qt
    object on the GUI thread."""

    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(object)

    def __init__(self, fn):
        super().__init__(); self._fn = fn

    def run(self):
        try:
            self.finished.emit(_call_work(self._fn, self.progress.emit))
        except Exception as exc:  # reported in words on the GUI thread
            self.failed.emit(str(exc) or type(exc).__name__)


# Background work (suite crash class, Dec 21, 2026).
#
# Every background call runs in a plain Python thread, and nothing Qt
# is created, touched, parented, moved or deleted in that thread. The
# thread only calls the work function and posts plain Python tuples to
# one dispatcher QObject that lives on the GUI thread; the dispatcher
# runs every callback there, in order (progress before the result).
#
# The QThread + moveToThread pattern this replaces crashed the test
# suite on all three systems (exit 139 on macOS and Linux, a crash or
# a 30-minute hang on Windows). Its hazards were: lambda slots on
# worker signals ran in the worker thread (rendering off the GUI
# thread); the Python-owned worker QObject could be freed from the GUI
# thread while its own thread was still unwinding, and was then also
# handed to deleteLater; the invoker was freed in the worker thread
# by the thread.finished lambda; closeEvent waited only on threads
# whose attribute had not yet been cleared by their settle, so a
# window could be destroyed with a QThread still running; and
# QThread.wait() in closeEvent could block the GUI thread on a worker
# that needed the GIL to finish.
#
# A job is registered in _LIVE_JOBS, not on the window, so a running
# job is always reachable; the window is only weakly referenced. The
# dispatcher joins the thread before it drops the job, so the last
# reference to the job (and so to the window, through its callbacks)
# is always released on the GUI thread, and the job's callbacks are
# cleared once run so a finished job holds nothing of the window.

_LIVE_JOBS = set()
_LIVE_JOBS_LOCK = threading.Lock()
_DISPATCHER = None


class _Dispatcher(QObject):
    """Lives on the GUI thread for the life of the application and
    runs posted job events there. Posting is a queued signal, so it is
    safe from any thread and always delivered later, never inline."""

    post = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.post.connect(self._deliver,
                          Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _deliver(self, item):
        job, kind, payload = item
        if kind == "progress":
            if job.on_progress is not None:
                job.on_progress(payload)
            return
        # The thread posted this as its last act; wait for it to
        # unwind so its own references go first, then let go here.
        job.thread.join()
        with _LIVE_JOBS_LOCK:
            _LIVE_JOBS.discard(job)
        callback = job.on_ok if kind == "ok" else job.on_fail
        try:
            if callback is not None:
                callback(payload)
        finally:
            job.fn = job.on_ok = job.on_fail = job.on_progress = None


def _dispatcher():
    """The GUI-thread dispatcher, made on first use. Call this on the
    GUI thread only. Parented to the QApplication so it goes with it;
    remade if a later QApplication replaced the first."""
    global _DISPATCHER
    d = _DISPATCHER
    if d is None or not _still_alive(d):
        d = _Dispatcher(QApplication.instance())
        _DISPATCHER = d
    return d


class _Job:
    """One background call. isRunning() mirrors the QThread method the
    window used to keep, so callers read it the same way."""

    __slots__ = ("fn", "on_ok", "on_fail", "on_progress", "thread",
                 "owner", "dispatcher", "__weakref__")

    def __init__(self, owner, fn, on_ok, on_fail, on_progress):
        self.owner = weakref.ref(owner)
        self.fn = fn; self.on_ok = on_ok; self.on_fail = on_fail
        self.on_progress = on_progress
        self.dispatcher = _dispatcher()
        self.thread = threading.Thread(target=_job_main, args=(self,),
                                       name="encore-studio-work",
                                       daemon=True)

    def isRunning(self):
        return self.thread.is_alive()

    def _post(self, kind, payload):
        try:
            self.dispatcher.post.emit((self, kind, payload))
        except RuntimeError:
            pass  # the application is gone; nothing is left to tell

    def _emit_progress(self, payload):
        self._post("progress", payload)


def _job_main(job):
    """Runs in the worker thread. Touches no Qt object except the
    dispatcher's thread-safe signal."""
    try:
        item = ("ok", _call_work(job.fn, job._emit_progress))
    except Exception as exc:  # reported in words on the GUI thread
        item = ("fail", str(exc) or type(exc).__name__)
    job._post(*item)


def _jobs_of(owner):
    with _LIVE_JOBS_LOCK:
        return [j for j in _LIVE_JOBS if j.owner() is owner]


# Garbage collection on the GUI thread only (suite crash class, Dec 21,
# 2026). Python's cyclic collector runs in whichever thread happens to
# trip its allocation threshold, at whatever point that thread is at.
# When a collection frees Qt objects (an old window or dialog caught in
# a reference cycle) while the GUI thread is in the middle of building
# a page, or from a worker thread, PySide6 can crash: the CI crashes
# were the GUI thread collecting old windows from inside render(),
# while the snapshot workers were allocating. With automatic
# collection off and the same collection run from a GUI-thread timer,
# it only ever happens between events. CI proof: the whole suite
# crashed on its first pass on Linux as it was, and passed 8 of 8
# both with automatic collection off and with a full collection forced
# on the GUI thread after every test.

_GC_TIMER = None


def _collect_garbage():
    """Collect the generations whose thresholds are exceeded, as the
    automatic collector would have, but here, on the GUI thread."""
    t0, t1, t2 = gc.get_threshold()
    c0, c1, c2 = gc.get_count()
    if c0 > t0:
        generation = 0
        if c1 > t1:
            generation = 1
            if c2 > t2:
                generation = 2
        gc.collect(generation)


def _take_over_gc():
    """Turn automatic collection off and run it from a timer on the GUI
    thread instead. Call on the GUI thread; once per QApplication."""
    global _GC_TIMER
    app = QApplication.instance()
    if app is None:
        return
    if _GC_TIMER is not None and _still_alive(_GC_TIMER):
        return
    gc.disable()
    timer = QTimer(app)
    timer.setInterval(1000)
    timer.timeout.connect(_collect_garbage)
    timer.start()
    _GC_TIMER = timer


class _ToolsDialog(QDialog):
    """The first-launch tools offer (plan Dec 19, 2026, section 5).

    Shown once, after the main window is up, only while a tool is
    missing. One row per tool: found or not, what it is for, and for a
    download its size, source release and licence. Any answer marks
    the prompt as seen; Studio never downloads without the button
    press, and never needs the network to start."""

    _PURPOSE = {
        "ffmpeg": "Converts your own songs into ADX tracks (Convert).",
        "vgmstream": "Reads every looped track back after conversion "
                     "and checks the loop points Studio wrote.",
    }
    _LABEL = {"ffmpeg": "FFmpeg", "vgmstream": "vgmstream-cli"}

    def __init__(self, window, statuses):
        super().__init__(window)
        self.window = window
        self.statuses = statuses
        self.setWindowTitle("Two free tools Studio uses")
        self.setModal(True)
        self.pins_error = None
        try:
            pins = studio_tools.load_pins()
        except Exception as exc:
            pins = None
            self.pins_error = str(exc) or type(exc).__name__
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(10)
        lay.addWidget(L("Two free tools Studio uses", 18, W, 900, True))
        lay.addWidget(L(
            "Studio does not bundle either tool. It can download each "
            "one for you, from its own release, checked against a "
            "pinned checksum before it is opened, into Studio's own "
            "tools folder on this PC. Nothing is installed system-wide "
            "and nothing else is downloaded. Or choose a copy you "
            "already have, or do nothing and set this up later in "
            "Settings > Tools.", 13.5, W, wrap=True))
        if self.pins_error:
            lay.addWidget(L(
                "Studio's download list could not be loaded, so the "
                "download offer is not shown: " + self.pins_error
                + " Choosing your own copy and Not now still work.",
                13, Y1, wrap=True))
        for name in ("ffmpeg", "vgmstream"):
            status = statuses[name]
            pin = pins.get(name) if pins else None
            if status.ok:
                found = (f"Found: version {status.version}, from "
                         f"{status.source}.")
            else:
                found = "Not found on this PC."
            body = self._PURPOSE[name] + " " + found
            if not status.ok and pin is not None:
                body += (f" Download: {pin['asset']}, "
                         f"{human_bytes(pin['size'])}, from the "
                         f"release named in Studio's pins. Licence: "
                         f"{pin['licence']}.")
            lay.addWidget(L(self._LABEL[name], 14.5, W, 800))
            lay.addWidget(L(body, 13, DIM, wrap=True))
        buttons = QWidget(); bb = hbox(buttons, spacing=10)
        missing = [n for n in ("ffmpeg", "vgmstream")
                   if not statuses[n].ok]
        if not sys.platform.startswith("win"):
            lay.addWidget(L(
                "On this system Studio cannot download the tools. "
                "Install each one with your package manager, or choose "
                "your own copy.", 13, DIM2, wrap=True))
        elif pins is not None and missing:
            bb.addWidget(Btn("Download and install", "primary",
                             on_click=self._download,
                             desc="Download the missing tools from "
                                  "their own releases, with the "
                                  "checksum checked before anything "
                                  "is opened."))
        bb.addWidget(Btn("I have my own copy…", on_click=self._own_copy,
                         desc="Choose a tool file you already have. "
                              "Studio checks it before using it."))
        bb.addWidget(Btn("Not now", "ghost", on_click=self._not_now))
        bb.addStretch(1)
        lay.addWidget(buttons)

    def _answer(self):
        try:
            studio_settings.mark_setup_prompt_seen()
        except Exception:
            pass  # the prompt may reappear; Studio must still start

    def _download(self):
        self._answer()
        missing = [n for n in ("ffmpeg", "vgmstream")
                   if not self.statuses[n].ok]
        self.accept()
        self.window._install_tools(missing)

    def _own_copy(self):
        self._answer()
        self.accept()
        # Deferred: the pickers (and a possible return to this dialog)
        # run after this dialog's exec has unwound, not inside its
        # click handler.
        QTimer.singleShot(0, self.window._own_copy_tools)

    def _not_now(self):
        self._answer()
        self.reject()


class _ReplaceSongDialog(QDialog):
    """Replace a song, in one Studio-owned dialog (audit M5, Claude's
    ruled shape, Dec 21, 2026). Every field lives here: the stock song,
    your song file, loop or play once, the name and the artist, and the
    tape-character note. Cancelling keeps the choices on the window, so
    reopening Replace a song in the same session brings them back; they
    are forgotten only when the window closes."""

    def __init__(self, window, songs, choices=None):
        super().__init__(window)
        self.window = window
        self.setWindowTitle("Replace a song")
        self.setModal(True)
        choices = choices or {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(10)
        lay.addWidget(L("Replace a song", 18, W, 900, True))
        lay.addWidget(L(
            "Your song is converted and put in your song pack on this "
            "PC, in place of the stock song you pick. Your chosen folder "
            "is not changed until you put the pack on it.", 13.5, W,
            wrap=True))
        lay.addWidget(L("Which stock song should yours play in place of?",
                        13.5, W, 700))
        self.song = QComboBox(self)
        self.song.addItems(list(songs))
        if choices.get("stem") in list(songs):
            self.song.setCurrentText(choices["stem"])
        lay.addWidget(self.song)
        lay.addWidget(L("Your song file", 13.5, W, 700))
        file_row = QWidget(); fb = hbox(file_row, spacing=10)
        self.file_label = L(choices.get("picked") or "No file chosen yet",
                            13, DIM, wrap=True)
        fb.addWidget(self.file_label, 1)
        fb.addWidget(Btn("Choose your song…", on_click=self._choose_file,
                         desc="Choose the audio file to convert."))
        lay.addWidget(file_row)
        self._picked = choices.get("picked") or ""
        lay.addWidget(L("How should it play?", 13.5, W, 700))
        self.mode_loop = QRadioButton(
            "Loop the whole song. Looping has not been played on a "
            "Switch yet.", self)
        self.mode_once = QRadioButton(
            "Play once, then silence. The area stays quiet until the "
            "next song is picked.", self)
        if choices.get("play_once") is False:
            self.mode_loop.setChecked(True)
        else:
            self.mode_once.setChecked(True)
        lay.addWidget(self.mode_loop)
        lay.addWidget(self.mode_once)
        lay.addWidget(L("The name for JSRF Encore to show when your song "
                        "plays (leave it empty for none). Not yet checked "
                        "on a Switch:", 13.5, W, wrap=True))
        self.title = QLineEdit(choices.get("title") or "", self)
        lay.addWidget(self.title)
        lay.addWidget(L("The artist, shown with the name (you can leave "
                        "this empty):", 13.5, W, wrap=True))
        self.artist = QLineEdit(choices.get("artist") or "", self)
        lay.addWidget(self.artist)
        self.tape_note = L("", 13, Y1, wrap=True)
        lay.addWidget(self.tape_note)
        self._refresh_tape_note()
        self.title.textChanged.connect(lambda _t: self._refresh_tape_note())
        self.artist.textChanged.connect(lambda _t: self._refresh_tape_note())
        buttons = QWidget(); bb = hbox(buttons, spacing=10)
        bb.addWidget(Btn("Replace the song", "primary",
                         on_click=self._replace,
                         desc="Convert your song and put it in the "
                              "song pack, in place of the stock song."))
        bb.addWidget(Btn("Cancel", "ghost", on_click=self.reject,
                         desc="Close this dialog. Your choices stay "
                              "here if you open Replace a song again "
                              "before closing Studio."))
        bb.addStretch(1)
        lay.addWidget(buttons)

    def _choose_file(self):
        picked, _ = QFileDialog.getOpenFileName(
            self, "Choose your song", "",
            "Audio (*.mp3 *.wav *.flac *.ogg *.m4a *.aac *.opus *.wma);;"
            "All files (*)")
        if not picked:
            return
        self._picked = picked
        self.file_label.setText(picked)
        if not self.title.text():
            self.title.setText(default_song_title(picked))

    def _refresh_tape_note(self):
        unshown = tape_unshown(self.title.text() + self.artist.text())
        if unshown:
            self.tape_note.setText(
                "Some characters will not show on the Deck tape: "
                f"{unshown}  The Deck HUD's tape draws capitals, numbers "
                "and a little punctuation, and accented letters as plain "
                "ones. The name file keeps them as you typed.")
        else:
            self.tape_note.setText("")

    def choices(self):
        return {"stem": self.song.currentText(),
                "picked": self._picked,
                "play_once": not self.mode_loop.isChecked(),
                "title": self.title.text(),
                "artist": self.artist.text()}

    def _replace(self):
        if not self._picked:
            self.tape_note.setText(
                "Choose your song file first. Nothing has been made yet.")
            return
        self.accept()



class _ImportTitlesDialog(QDialog):
    """Titles for imported ADX files (spec 3.1): one Title and Artist
    per file. Prefill, per file: the stored master entry when the
    library already holds one for that leaf (entered names are the
    record, keyed by leaf); otherwise the name the file name itself
    suggests, split at the first " - " into Title and Artist
    (titles.guess_title_artist). The preview under each title shows
    the exact string the banner will show, artist included.
    Cancelling imports nothing."""

    def __init__(self, window, names, stored=None):
        super().__init__(window)
        self.setWindowTitle("Titles for the imported tracks")
        self.setModal(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(10)
        lay.addWidget(L("Titles for the imported tracks", 18, W, 900, True))
        lay.addWidget(L(HONESTY_ENTRY, 13.5, W, wrap=True))
        self._rows = []
        # The per-file rows scroll; the Import and Cancel buttons stay
        # outside the scroll so they are always on screen, however many
        # files were picked.
        holder = QWidget()
        outer, lay = lay, QVBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:0;}")
        holder.setStyleSheet("background:transparent;")
        scroll.setWidget(holder)
        outer.addWidget(scroll, 1)
        for name in names:
            lay.addWidget(L(name, 13.5, W, 700))
            entry = (stored or {}).get(name)
            if entry is not None:
                title_text, artist_text = entry.title, entry.artist
            else:
                title_text, artist_text = guess_title_artist(name)
            title = QLineEdit(title_text, holder)
            artist = QLineEdit(artist_text, holder)
            preview = L("", 12.5, DIM2, wrap=True)

            def _refresh(_text="", t=title, a=artist, leaf=name,
                         pv=preview):
                text, fallback = banner_preview(leaf, t.text(), a.text())
                pv.setText("In game it will show: " + text
                           + (". It " + FALLBACK_FONT_NOTE + "."
                              if fallback else "."))
            title.textChanged.connect(_refresh)
            artist.textChanged.connect(_refresh)
            _refresh()
            lay.addWidget(title)
            lay.addWidget(preview)
            lay.addWidget(L("Artist", 12.5, DIM2))
            lay.addWidget(artist)
            lay.addWidget(L(ARTIST_NOTE, 12.5, DIM2, wrap=True))
            self._rows.append((name, title, artist))
        lay.addStretch(1)
        buttons = QWidget(); bb = hbox(buttons, spacing=10)
        bb.addWidget(Btn("Import", "primary", on_click=self.accept,
                         desc="Import the files with these titles."))
        bb.addWidget(Btn("Cancel", "ghost", on_click=self.reject,
                         desc="Import nothing."))
        bb.addStretch(1)
        outer.addWidget(buttons)
        screen = (window.screen() if window is not None else None) \
            or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            self.resize(min(640, avail.width() - 40),
                        min(max(360, 200 + 190 * len(names)),
                            avail.height() - 60))

    def titles(self):
        out = {}
        for name, title, artist in self._rows:
            if title.text().strip():
                out[name] = (title.text(), artist.text())
        return out


# ------------------------------------------------------- window frame
# Frameless main window (Brandon's call, Dec 21, 2026; feasibility in
# checkpoints/icon-and-download-2026-12-20.md, item 4). The geometry
# helpers are pure so the hit logic is testable headless; the widget
# side only maps their answers onto Qt.
RESIZE_MARGIN = 8  # window-edge band that starts a system resize


def frame_mode(high_contrast=False):
    """'native' in high contrast (board F3: no custom paint, so no
    custom chrome either), 'frameless' otherwise."""
    return "native" if high_contrast else "frameless"


# The frameless window's drop shadow (Phase 6, sheet rows 518/566).
# A frameless window gets no OS shadow. On Windows the fix is DWM:
# extending the frame into the client area by one pixel brings the
# shadow back (and keeps Snap working) without bringing the frame
# back. A painted margin on other platforms is deferred until a
# second platform ships the frameless window, so elsewhere the
# answer is 'none' for now. High contrast never reaches here: it
# uses the native frame, shadow included.
DWM_SHADOW_MARGIN = 1  # px of DWM frame that brings the shadow back


def shadow_mode(platform=None, frameless=True):
    """'dwm' where the DWM extension applies, else 'none'."""
    if platform is None:
        platform = sys.platform
    return "dwm" if platform == "win32" and frameless else "none"


def dwm_margins():
    """(left, right, top, bottom) for the DWM frame extension."""
    m = DWM_SHADOW_MARGIN
    return (m, m, m, m)


def extend_frame_for_shadow(window, platform=None, frameless=True):
    """Ask DWM for the frame extension that restores the shadow.

    Best effort by design: True when the call succeeded, False on
    any other platform or on any failure, and never raises. A
    missing shadow is a look, not a function.
    """
    if shadow_mode(platform, frameless) != "dwm":
        return False
    try:
        import ctypes

        class _Margins(ctypes.Structure):
            _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int),
                        ("top", ctypes.c_int), ("bottom", ctypes.c_int)]

        margins = _Margins(*dwm_margins())
        hwnd = int(window.winId())
        return ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(
            hwnd, ctypes.byref(margins)) == 0
    except Exception:
        return False


def smoke_requested(arguments):
    """True when --smoke is among the arguments: start, show the
    window, and close again on our own. The release workflow's
    macOS job runs the built .app this way to prove it launches."""
    return "--smoke" in arguments


SMOKE_QUIT_MS = 2000


def resize_edges(x, y, width, height, margin=RESIZE_MARGIN):
    """Edge names for a point in window coordinates, vertical first;
    empty when the point is interior. The band is narrower than the
    shell's own outer margins (14/16 px), so a resize press can only
    land on the painted ground, never on a working control."""
    vertical = "top" if y < margin else \
        "bottom" if y >= height - margin else ""
    horizontal = "left" if x < margin else \
        "right" if x >= width - margin else ""
    return tuple(e for e in (vertical, horizontal) if e)


_EDGE_FLAGS = {"top": Qt.Edge.TopEdge, "bottom": Qt.Edge.BottomEdge,
               "left": Qt.Edge.LeftEdge, "right": Qt.Edge.RightEdge}
_EDGE_CURSORS = {("top",): Qt.CursorShape.SizeVerCursor,
                 ("bottom",): Qt.CursorShape.SizeVerCursor,
                 ("left",): Qt.CursorShape.SizeHorCursor,
                 ("right",): Qt.CursorShape.SizeHorCursor,
                 ("top", "left"): Qt.CursorShape.SizeFDiagCursor,
                 ("bottom", "right"): Qt.CursorShape.SizeFDiagCursor,
                 ("top", "right"): Qt.CursorShape.SizeBDiagCursor,
                 ("bottom", "left"): Qt.CursorShape.SizeBDiagCursor}


def _qt_edges(names):
    edges = Qt.Edge(0)
    for name in names:
        edges |= _EDGE_FLAGS[name]
    return edges


class TitleButton(_Button):
    """One window-control button in the frameless title bar. Painted
    with the board tokens (the glyphs are drawn, not font characters,
    so they render the same in every font); the close button hovers
    in the board's danger red. Minimise and maximise stay enabled
    while a worker runs; close follows the shell rule and is disabled
    with the other buttons, and closeEvent refuses a close mid-write
    in words."""

    def __init__(self, kind, on_click, restore=False):
        super().__init__()
        self.kind = kind  # "min" / "max" / "close"
        name = {"min": "Minimise window",
                "max": "Restore window" if restore else "Maximise window",
                "close": "Close window"}[kind]
        self.setAccessibleName(name)
        self.setProperty("focus_id", f"title:{kind}")
        if kind in ("min", "max"):
            self.setProperty("keep_enabled", True)
        self.setFixedSize(46, 34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if on_click:
            self.clicked.connect(on_click)

    def enterEvent(self, e):
        super().enterEvent(e); self.update()

    def leaveEvent(self, e):
        super().leaveEvent(e); self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        on = self.isEnabled()
        if on and (self.underMouse() or self.isDown()):
            p.fillRect(self.rect(), RED if self.kind == "close"
                       else QColor("#262631"))
        color = W if on else DISTX
        p.setPen(QPen(color, 1.6))
        cx, cy = w / 2, h / 2
        if self.kind == "min":
            p.drawLine(QPointF(cx - 5, cy), QPointF(cx + 5, cy))
        elif self.kind == "close":
            p.drawLine(QPointF(cx - 5, cy - 5), QPointF(cx + 5, cy + 5))
            p.drawLine(QPointF(cx - 5, cy + 5), QPointF(cx + 5, cy - 5))
        elif self.window() is not None and self.window().isMaximized():
            p.drawRect(QRectF(cx - 3, cy - 1, 8, 8))
            p.drawPolyline([QPointF(cx - 5, cy + 3), QPointF(cx - 5, cy - 5),
                            QPointF(cx + 3, cy - 5)])
        else:
            p.drawRect(QRectF(cx - 5, cy - 5, 10, 10))
        if self.show_focus():
            focus_ring(p, QRectF(0, 0, w, h))


class TitleBar(QWidget):
    """The frameless window's title strip: app icon and name on the
    left, window controls on the right, in the shell's own styling.
    A press on the strip itself starts a drag only once the pointer
    has really moved (past the system drag distance), so a double
    click still lands; the drag and the edge resizes are handed to
    Windows (startSystemMove / startSystemResize), which is what
    keeps snap-to-edge and snap layouts working."""

    def __init__(self, window):
        super().__init__()
        self._win = window
        self._press_pos = None
        self.setFixedHeight(34)
        self.setAccessibleName("Window title bar")
        b = hbox(self, (12, 0, 28, 0), 2)
        ic = QLabel(); ic.setPixmap(svg_pm(ASSETS / "encore-icon.svg", 18, 18))
        ic.setStyleSheet("background:transparent;")
        b.addWidget(ic)
        b.addWidget(L("Encore Studio", 12.5, DIM, 600))
        b.addStretch(1)
        b.addWidget(TitleButton("min", window.showMinimized))
        b.addWidget(TitleButton("max", window._toggle_maximized,
                                restore=window.isMaximized()))
        b.addWidget(TitleButton("close", window.close))

    def paintEvent(self, _):
        p = QPainter(self)
        # The strip is 34px tall and the frame's cut corner is 22px, so
        # a plain fillRect covers the whole cut triangle in the frame's
        # own colour and the corner reads square (that is how the notch
        # was lost when this strip arrived, Dec 21, 2026). Paint inside
        # the frame's cut outline instead: the triangle stays unpainted,
        # the ground shows through it, and the frame's diagonal border
        # shows again.
        cut = QPainterPath()
        cut.addPolygon(frame_cut_polygon(self.width(), self.height(),
                                         bottom_left=False))
        cut.closeSubpath()
        p.setClipPath(cut)
        p.fillRect(self.rect(), QColor("#141419"))
        p.setPen(QPen(LINE, 1))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_pos = e.globalPosition().toPoint()
            e.accept(); return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._press_pos is not None:
            moved = (e.globalPosition().toPoint()
                     - self._press_pos).manhattanLength()
            if moved >= QApplication.startDragDistance():
                self._press_pos = None
                handle = self._win.windowHandle()
                if handle is not None:
                    handle.startSystemMove()
                e.accept(); return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._press_pos = None
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_pos = None
            self._win._toggle_maximized()
            e.accept(); return
        super().mouseDoubleClickEvent(e)



class FooterBar(QWidget):
    """The shell's bottom strip: key hints on the left, the standing
    line on the right. It spans the frame's full width flush with its
    bottom edge, so its own paint has to respect the frame's
    bottom-left cut the way the title strip respects the top-right
    one. It used to be a stylesheet QFrame, whose background filled
    its whole rect; with the second cut that fill would paint the
    cut triangle over in panel colour and the corner would read
    square, so the strip paints itself now: panel fill and top line
    clipped to the frame outline. High contrast has no cuts, so
    there it paints its full rect, matching the frame."""

    def paintEvent(self, _):
        p = QPainter(self)
        w, h = self.width(), self.height()
        if not HC:
            cut = QPainterPath()
            cut.addPolygon(QPolygonF([QPointF(0, 0), QPointF(w, 0),
                                      QPointF(w, h),
                                      QPointF(FRAME_CUT, h),
                                      QPointF(0, h - FRAME_CUT)]))
            cut.closeSubpath()
            p.setClipPath(cut)
        p.fillRect(self.rect(), PANEL)
        p.fillRect(0, 0, w, 1, LINE)


class StudioWindow(QMainWindow):
    def __init__(self, card_path=None, library_dir=None):
        super().__init__()
        _take_over_gc()  # collection on the GUI thread only (see there)
        init_fonts()
        self.setWindowTitle("Encore Studio")
        # Frameless unless high contrast asked for the native frame
        # (board F3). Decided here, before the first render, from the
        # module flag main() sets via apply_high_contrast.
        self._frameless = frame_mode(HC) == "frameless"
        self._closing = False  # set again below; the event filter can fire during _fit_startup
        if self._frameless:
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
            app = QApplication.instance()
            if app is not None:
                app.installEventFilter(self)
        self._fit_startup()
        self.library_base = Path(library_dir) if library_dir else None
        self.layout = None
        self.refusal = ""
        self.page = "card"
        self.queue = {}            # name -> "on" / "off"
        self.sel_track = None
        self.sel_check = "nro"
        self.plan = None; self.plan_back = "tracks"; self.repair = None
        self.done_text = ""; self.error = ""
        self.jump = "All"; self.g_jump = "All"; self.preview = "Checker"
        self.shelf = "m"; self.sel_png = None; self.png_note = ""
        self.mods_note = ""; self.graffiti_note = ""
        # Character stats: what was read, for which layout, and what has
        # been typed and not saved yet ({file: {place: text}}), which
        # outlives the page and a cancelled visit but not the folder.
        self._stats_for = None; self._stats_list = None
        self._stats_error = ""; self._stats_thread = None
        self._stats_gen = 0
        self.stats_pick = ""; self.stats_part = "Main"; self.stats_edits = {}
        self._stats_scroll = 0
        self.notice = ""  # a plain info line, shown once, cleared on go()
        self.convert_source = None; self.convert_name = ""
        self.convert_start = "0.0"; self.convert_end = ""
        self.convert_fade = "2.0"
        self.search = ""
        self.review_kind = ""       # "" / "undo" / "zip"
        self.zip_import = None      # kept until apply or abandon, then closed
        self.zip_name = ""
        self.rename_for = None; self.rename_name = ""
        self.rename_title = ""; self.rename_artist = ""
        self.convert_title = ""; self.convert_artist = ""
        self.b_jump = "Changes"; self.sel_change = None
        self.recovery_id = ""; self.recovery_action = ""
        self.convert_ack = False; self.convert_probe = None
        self.convert_probe_note = ""
        # The song check runs FFmpeg, which can take up to its 30 s
        # timeout, so it runs in a worker (row 1879 f). The generation
        # drops a result for a song that is no longer the chosen one.
        self._audio_probe_gen = 0
        self._audio_probe_pending = False
        self.convert_loop = False; self.convert_loop_start = "0.0"
        self.join_picks = []; self.join_name = "My Joined Track"
        self.join_fade = "4.0"; self.join_loop = False  # play once by default, as Convert (row 91 gate)
        self.done_title = "WRITTEN"; self.done_undo = True
        self._needs_attention = False
        self._recovery_cache = None  # (layout, known, items) or None
        self._recovery_thread = None  # background recovery check (a _Job)
        # One assessment per invalidation cycle, shared between the
        # badge check and the scan snapshot's history scan (Phase 7,
        # row 578): both jobs call _assess_once, and the memo is
        # dropped wherever the recovery cache is dropped.
        self._assess_lock = threading.Lock()
        self._assess_memo = None  # (layout, "ok"/"error", value)
        # Phase 1 snapshots (audit H1/H2, row 518): tool statuses and
        # the per-layout scan results are computed in workers, cached,
        # and read by renders. The scan snapshot is keyed on
        # (layout, card fingerprint); Studio's own writes invalidate
        # both caches (see _start_work), tool changes invalidate the
        # tool cache, and Check again / a new Layout miss by identity.
        self._tool_cache = None  # {name: ToolStatus} or None
        self._tool_thread = None  # a _Job while the probe runs
        self._scan_cache = None  # {"key": (layout, fingerprint), "data": {...}}
        self._scan_thread = None  # a _Job while the scans run
        self._fp_thread = None  # a _Job while the fingerprint runs
        self._fp_known = None  # last fingerprint seen for this layout
        self._pins_error = None
        self._tools_prompt_deferred = False
        self._own_copy_deferred = False
        # Update check (Phase 5): session-only, in memory, started
        # only by the header click. "idle" / "checking" / "update" /
        # "current" / "failed"; version and url are set for "update".
        self._update_state = "idle"
        self._update_version = ""
        self._update_url = ""
        self._update_thread = None  # a _Job while the check runs
        # Snapshot generation: bumped on every invalidation, so a
        # result computed before a write but delivered after it can
        # never repopulate a cache the write just cleared.
        self._snapshot_gen = 0
        self._p_bar = None; self._p_text = None; self._p_cancel = None
        self.busy = False; self._work = {}; self._thread = None
        self._close_refused = False
        self._closing = False  # window going away; drop late callbacks
        self._shadow_asked = False  # DWM shadow asked for, at first show
        self._about_return = "card"; self._bucket = None
        self._tools_remove_armed = None  # tool name armed for removal
        self._replace_choices = None  # Replace-a-song fields (M5)
        # A damaged settings file is preserved aside and said once,
        # before any save can overwrite it and lose the tool picks
        # and install records it held (audit M10).
        self._settings_damaged_path = None
        try:
            self._settings_damaged_path = \
                studio_settings.preserve_damaged_settings()
        except Exception:
            self._settings_damaged_path = None
        if self._settings_damaged_path is not None:
            self.error = (
                "Studio's settings file was damaged, so it is starting "
                "with default settings. A copy of the damaged file was "
                "kept as settings.json.damaged beside it, so nothing "
                "was overwritten. Tool picks and install records from "
                "that file were not loaded; choose them again if you "
                "need them.")
        if card_path:
            try:
                self.layout = detect_layout(card_path, self.library_base)
            except Refusal as exc:
                self.refusal = str(exc)
        # The footer keys, really bound: Tab moves (explicit order in
        # render), Enter selects (the button and row bases), Esc backs
        # out, F1 opens help. Ctrl+1 to 5 jump between tabs, listed in
        # About rather than crowding the footer.
        for keys, fn in (("F1", lambda: self.go("about")),
                         ("Escape", self._escape)):
            QShortcut(QKeySequence(keys), self, activated=fn)
        if self._frameless:
            # A frameless window has no system menu, so bind the close
            # shortcut Windows users reach for explicitly. closeEvent
            # still refuses mid-write, in words.
            QShortcut(QKeySequence("Alt+F4"), self, activated=self.close)
        for i, page in enumerate(("card", "tracks", "graffiti", "mods",
                                  "backups"), 1):
            QShortcut(QKeySequence(f"Ctrl+{i}"), self,
                      activated=lambda pg=page: self.go(pg))
        self.render()

    def _fit_startup(self):
        """Design size 1440x900, clamped to the work area of the screen
        the pointer is on. Qt reports logical pixels, so desktop scaling
        and the taskbar are already accounted for; the title bar is the
        one extra allowance, which is what used to hide the footer at
        125 percent. Nothing about size or position is remembered."""
        app = QApplication.instance()
        screen = (app.screenAt(QCursor.pos()) or app.primaryScreen()
                  if app is not None else None)
        if screen is None:
            self.resize(1440, 900); self.setMinimumSize(900, 580); return
        avail = screen.availableGeometry()
        style = self.style()
        title = max(style.pixelMetric(QStyle.PixelMetric.PM_TitleBarHeight), 0)
        border = max(style.pixelMetric(QStyle.PixelMetric.PM_DefaultFrameWidth), 0)
        w = max(min(1440, avail.width() - 2 * border), 320)
        h = max(min(900, avail.height() - title - 2 * border), 320)
        self.setMinimumSize(min(900, w), min(580, h))
        self.resize(w, h)
        self.move(avail.x() + max((avail.width() - w) // 2, 0),
                  avail.y() + max((avail.height() - h - title) // 2, 0))

    def _bucket_now(self):
        return (self.width() >= 1050,
                max(2, min(4, (self.width() - 520) // 190)))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        # Only the two real breakpoints reflow (header pill, graffiti
        # tiles per row); everything else is layout. Typed text is kept.
        if (getattr(self, "_bucket", None) is None or getattr(self, "busy", True)
                or self._bucket_now() == self._bucket):
            return
        # Typed values are already in state (_bind_field); reading the
        # widgets here could touch a box from an older page that Qt has
        # already deleted.
        self.render()

    # -------------------------------------------------- window frame
    def _toggle_maximized(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            # Row 518: a card can be swapped or edited outside Studio
            # while the same Layout is open. When the window regains
            # focus, recompute the fingerprint in a worker; a change
            # drops the scan and recovery snapshots.
            self._kick_fingerprint_check()
        if (getattr(self, "_frameless", False)
                and e.type() == QEvent.Type.WindowStateChange):
            # The maximise button's name and glyph, and the shell's
            # outer margins, follow the window state; rebuild once the
            # state has settled rather than inside the change itself.
            QTimer.singleShot(0, self.render)

    def eventFilter(self, obj, e):
        """Edge presses and edge cursors for the frameless frame.

        Only the painted ground answers: the resize band (8 px) is
        narrower than the shell margins, so no working control can
        sit inside it, and nothing here ever consumes a press that
        lands on a control. Maximised windows have no resize edges."""
        if getattr(self, "_frameless", False) and not getattr(self, "_closing", False):
            if (e.type() == QEvent.Type.MouseButtonPress
                    and e.button() == Qt.MouseButton.LeftButton
                    and not self.isMaximized()
                    and isinstance(obj, QWidget)
                    and obj.property("frame_surface")
                    and obj.window() is self):
                pos = self.mapFromGlobal(QCursor.pos())
                names = resize_edges(pos.x(), pos.y(),
                                     self.width(), self.height())
                if names:
                    handle = self.windowHandle()
                    if handle is not None:
                        handle.startSystemResize(_qt_edges(names))
                        return True
            elif (e.type() == QEvent.Type.MouseMove
                    and not e.buttons()
                    and isinstance(obj, QWidget)
                    and obj.property("frame_surface")
                    and obj.window() is self):
                pos = self.mapFromGlobal(QCursor.pos())
                names = () if self.isMaximized() else resize_edges(
                    pos.x(), pos.y(), self.width(), self.height())
                cursor = _EDGE_CURSORS.get(names)
                if cursor is None:
                    obj.unsetCursor()
                else:
                    obj.setCursor(cursor)
        return super().eventFilter(obj, e)

    def showEvent(self, e):
        super().showEvent(e)
        # First show: a frameless window on Windows asks DWM for the
        # 1 px frame extension that restores its drop shadow (and
        # keeps Snap). Asked once; a refusal changes nothing else.
        if getattr(self, "_frameless", False) and \
                not getattr(self, "_shadow_asked", False):
            self._shadow_asked = True
            extend_frame_for_shadow(self)

    def closeEvent(self, e):
        if self.busy:  # never kill a write halfway by closing the window
            self._close_refused = True; self.render(); e.ignore(); return
        # The window is going away. A worker that already reported
        # done can still be winding its thread down, and its queued
        # callbacks must not render into widgets that are about to be
        # deleted: flag the close so they drop, and wait for the
        # thread to finish before teardown (0.1.1 release-gate crash,
        # Dec 21, 2026).
        self._closing = True
        # Every job this window started, whether or not its attribute
        # was already cleared by its result: wait for the threads, so
        # nothing of this window is still being computed once it goes.
        # The work is bounded (probes and scans have deadlines, and a
        # write refuses the close above). The late results stay queued
        # and drop on _closing when the dispatcher runs them.
        for job in _jobs_of(self):
            job.thread.join()
        self._close_zip()
        super().closeEvent(e)

    # ------------------------------------------------------------- state
    @property
    def library_dir(self):
        return self.layout.library_dir if self.layout else \
            (self.library_base or default_library_dir())

    def _close_zip(self):
        # The zip scratch extraction lives exactly as long as its Review.
        if self.zip_import is not None:
            self.zip_import.close(); self.zip_import = None
            # The plan points into the scratch just deleted: drop it too,
            # so no page can offer to apply a plan whose files are gone.
            if self.review_kind == "zip":
                self.plan = None; self.review_kind = ""

    def go(self, page):
        if self.busy:
            return  # navigation waits for the write, it does not race it
        if page != "review":
            self._close_zip()
        if page.startswith("about") and not self.page.startswith("about"):
            self._about_return = self.page
        self.page = page; self.error = ""; self.notice = ""; self.render()

    # ------------------------------------------------------------- tools
    def maybe_prompt_tools(self):
        """First launch (plan Dec 19, 2026, section 5): once the
        window is up, if the tools prompt has never been answered and
        a tool is missing, offer the tools dialog once. Deciding never
        needs the network, and a tools problem never stops Studio
        starting, so every failure here is swallowed on purpose."""
        try:
            if studio_settings.setup_prompt_seen():
                return
            known, statuses = self._tool_state()
            if not known:
                # Probing runs in the tool worker (H1); come back
                # when the snapshot lands instead of probing here.
                self._kick_tool_check()
                if not self._tools_prompt_deferred:
                    self._tools_prompt_deferred = True
                    QTimer.singleShot(300, self._prompt_tools_deferred)
                return
            if not studio_tools.should_prompt_setup(statuses, False):
                studio_settings.mark_setup_prompt_seen()
                return
            _ToolsDialog(self, statuses).exec()
            # The prompt is seen now, whichever answer was given, so
            # it will not come back; repaint so the missing-tools
            # banner in render() takes over from here. A download
            # started from the dialog owns the page already.
            if not self.busy and not self._closing:
                self.render()
        except Exception as exc:
            _log_line("tools setup prompt did not run: "
                      + (str(exc) or type(exc).__name__))

    def _prompt_tools_deferred(self):
        self._tools_prompt_deferred = False
        if self._closing or not _still_alive(self):
            return
        if self._tool_cache is None and self._tool_thread is not None:
            self._tools_prompt_deferred = True
            QTimer.singleShot(300, self._prompt_tools_deferred)
            return
        if self._tool_cache is not None:
            self.maybe_prompt_tools()

    def _install_tools(self, names):
        cancel = threading.Event()
        labels = {"ffmpeg": "FFmpeg", "vgmstream": "vgmstream-cli"}

        def work(_emit):
            # Which tools are missing is decided here, in the worker,
            # not by probing on the GUI thread (H1). Each tool is
            # installed on its own and its result collected (audit
            # M3): one tool failing or a cancel part way must not hide
            # that an earlier tool installed and stayed installed.
            missing = [n for n in names
                       if not studio_tools.find_tool(n).ok]
            installed, failed = [], []
            for n in missing:
                if cancel.is_set():
                    failed.append((n, "cancelled before it started"))
                    continue
                try:
                    installed.append(studio_tools.install(n, cancel=cancel))
                except Exception as exc:
                    failed.append((n, str(exc) or type(exc).__name__))
            return {"installed": installed, "failed": failed,
                    "cancelled": cancel.is_set()}

        def on_ok(outcome):
            installed = outcome["installed"]; failed = outcome["failed"]
            if not installed and not failed:
                # Every asked-for tool was already found, so nothing was
                # downloaded: go back with that said, never leave the
                # player on an empty Working page.
                self.page = self.plan_back
                self.notice = ("Nothing was downloaded: the tool is "
                               "already there and working.")
                return self.render()
            if not installed:
                self.page = self.plan_back
                self.error = " ".join(
                    f"{labels.get(n, n)} was not installed: {why}"
                    for n, why in failed)
                return self.render()
            self.done_title = "TOOLS READY"; self.done_undo = False
            text = " ".join(
                f"{r.name} {r.version} is installed in Studio's tools "
                "folder, hash-checked and started once to prove it "
                "runs." for r in installed)
            if failed:
                text += " Not installed: " + "; ".join(
                    f"{labels.get(n, n)} was not installed ({why})"
                    for n, why in failed) + "."
            self.done_text = text
            self.go("done")

        self.plan_back = self.page if not self.page.startswith("about") \
            else "about_tools"
        self._start_work(
            "Downloading the tools", work, on_ok, self.plan_back,
            ["Tools", "Working", "Done"],
            warn_title="Only Studio's tools folder changes",
            warn="Each tool comes from its own release and is checked "
                 "against the checksum pinned in Studio before the "
                 "zip is opened. Nothing is installed system-wide, "
                 "and your chosen folder and library are not touched.",
            cancel_event=cancel,
            cancel_label="Cancel download",
            cancel_desc="Stop the download. A tool that already "
                        "finished installing stays installed; Studio "
                        "says which ones when it stops.",
            cancel_text="Cancel asked for. The download stops. Any "
                        "tool that already finished installing stays "
                        "installed; Studio names what was installed "
                        "and what was not when it stops.")

    def _pick_tool_file(self, name):
        label = {"ffmpeg": "FFmpeg", "vgmstream": "vgmstream-cli"}[name]
        picked, _ = QFileDialog.getOpenFileName(
            self, f"Choose the {label} program file", "",
            "Programs (*.exe);;All files (*)" if name == "vgmstream"
            else "FFmpeg (ffmpeg ffmpeg.exe);;All files (*)")
        if not picked:
            return
        try:
            studio_tools.set_user_tool(name, Path(picked))
        except Exception as exc:
            self.error = str(exc)
            kept = studio_tools.user_tool_path(name)
            if kept is not None:
                self.error += (f" Your earlier pick, {kept.name}, is "
                               "still the one Studio will use.")
        self._invalidate_tools()
        self.render()

    def _pick_tools_missing(self):
        # The pick list comes from the cached snapshot when there is
        # one; the per-pick probe inside set_user_tool is a single
        # bounded probe of the file the player just chose.
        known, statuses = self._tool_state()
        for name in ("ffmpeg", "vgmstream"):
            if not known or not statuses[name].ok:
                self._pick_tool_file(name)

    def _own_copy_tools(self):
        """The own-copy path from the first-launch tools dialog
        (Brandon's note, Dec 20, 2026): run the pickers, and if a
        tool is still missing afterwards - the picker was cancelled,
        or the picked file failed its probe - come back to the tools
        dialog with fresh statuses, so the download offer is still
        right there instead of the player being left at a dead end.
        The dialog's own buttons drive every return, so nothing
        loops on its own; "Not now" still closes it for good."""
        self._pick_tools_missing()
        # Fresh statuses come from the tool worker (H1), and a
        # failure to recompute them is surfaced, not swallowed (H5):
        # the player gets a banner saying the check failed and what
        # still works, instead of a silent dead end.
        self._invalidate_tools()
        self._kick_tool_check()
        if not self._own_copy_deferred:
            self._own_copy_deferred = True
            QTimer.singleShot(300, self._own_copy_deferred_check)

    def _own_copy_deferred_check(self):
        self._own_copy_deferred = False
        if self._closing or not _still_alive(self):
            return
        if self._tool_thread is not None:
            self._own_copy_deferred = True
            QTimer.singleShot(300, self._own_copy_deferred_check)
            return
        known, statuses = self._tool_state()
        if not known:
            self.error = ("Studio could not check the tools after "
                          "your picks, so it cannot say whether they "
                          "are ready. Nothing was changed by the "
                          "check. Open Settings > Tools and press "
                          "Recheck, or choose your own copy again.")
            return self.render()
        if any(not status.ok for status in statuses.values()):
            _ToolsDialog(self, statuses).exec()

    def _forget_tool(self, name):
        try:
            studio_tools.forget_user_tool(name)
        except Exception as exc:
            return self.fail(exc)
        self._invalidate_tools()
        self.render()

    def _remove_tool_copy(self, name):
        if self._tools_remove_armed != name:
            self._tools_remove_armed = name
            return self.render()
        self._tools_remove_armed = None
        try:
            studio_tools.remove_installed(name)
        except Exception as exc:
            return self.fail(exc)
        self._invalidate_tools()
        self.render()

    def _about_tools(self):
        rows = [section("The two free tools")]
        rows.append(L(
            "Studio uses FFmpeg to convert your songs and vgmstream-cli "
            "to read looped tracks back and check their loop points. "
            "Studio bundles neither. It can download each one, only "
            "when you press the button, from its own release, checked "
            "against a checksum pinned in Studio before the zip is "
            "opened, into Studio's own tools folder in your user "
            "folder. Nothing is installed system-wide, no PATH or "
            "registry changes, no admin. Each tool's licence file is "
            "kept beside it in that folder.", 13.5, W, wrap=True))
        pins = None
        self._pins_error = None
        try:
            pins = studio_tools.load_pins()
        except Exception as exc:
            pins = None
            self._pins_error = str(exc) or type(exc).__name__
        if self._pins_error:
            rows.append(banner(
                "y", "Studio's download list could not be loaded",
                "The download offer is off until this is fixed: "
                + self._pins_error
                + " Choosing your own copy still works, and tools "
                  "already found still work."))
        _tools_known, _tools_statuses = self._tool_state()
        if not _tools_known:
            self._kick_tool_check()
        for name in ("ffmpeg", "vgmstream"):
            label = {"ffmpeg": "FFmpeg",
                     "vgmstream": "vgmstream-cli"}[name]
            if _tools_known:
                status = _tools_statuses[name]
            else:
                # Still probing in the worker: say so, do not probe here.
                rows.append(section(label))
                rows.append(note("Studio is still checking for this "
                                 "tool. The result appears here by "
                                 "itself when the check finishes."))
                continue
            rows.append(section(label))
            if status.ok:
                rows.append(L(f"Found: version {status.version}, from "
                              f"{status.source}. {status.path}",
                              13.5, W, wrap=True))
            else:
                rows.append(banner("y", f"{label} not found",
                                   "Studio looked in your picked file, "
                                   "its own tools folder and PATH, and "
                                   "none of them answered."))
            pin = pins.get(name) if pins else None
            if pin is not None:
                rows.append(note(
                    f"Pinned download: {pin['asset']} "
                    f"({human_bytes(pin['size'])}) from the release "
                    f"named in Studio's pins. Licence: {pin['licence']}."))
            pair = QWidget(); pb = hbox(pair, spacing=10)
            pb.addWidget(Btn("Recheck", "ghost",
                             on_click=lambda: (self._invalidate_tools(),
                                               self._kick_tool_check(),
                                               self.render()),
                             desc=f"Look for {label} again."))
            if sys.platform.startswith("win") and pin is not None \
                    and not status.ok:
                pb.addWidget(Btn(
                    "Download and install",
                    on_click=lambda n=name: self._install_tools([n]),
                    desc=f"Download the pinned {label} from its own "
                         "release, checksum checked, into Studio's "
                         "tools folder."))
            pb.addWidget(Btn(
                "Choose file…",
                on_click=lambda n=name: self._pick_tool_file(n),
                desc=f"Use a {label} file you already have. Studio "
                     "checks it before using it."))
            if studio_tools.user_tool_path(name) is not None:
                pb.addWidget(Btn(
                    "Forget my file", "ghost",
                    on_click=lambda n=name: self._forget_tool(n),
                    desc="Stop using the file you picked for "
                         f"{label}. The file itself is not deleted."))
            if studio_settings.installed_record(name) is not None:
                armed = self._tools_remove_armed == name
                pb.addWidget(Btn(
                    "Click again to remove" if armed
                    else "Remove Studio's copy", "ghost",
                    on_click=lambda n=name: self._remove_tool_copy(n),
                    desc="Delete the copy Studio downloaded into its "
                         "tools folder. Your own files are not "
                         "touched."))
            pb.addStretch(1)
            rows.append(pair)
        if not sys.platform.startswith("win"):
            rows.append(note(
                "On this system Studio cannot download the tools. "
                "Install each one with your package manager, or choose "
                "your own copy above."))
        return (self._about_sub("Tools"), self._main(rows), None)

    def _escape(self):
        if self.busy:
            return
        if self.page.startswith("about"):
            return self.go(self._about_return)
        self.go({"review": self.plan_back, "convert": "tracks",
                 "convert_review": "convert", "rename": "tracks",
                 "join": "tracks", "stats": "mods",
                 "recovery": "backups",
                 "done": self.plan_back}.get(self.page, "card"))

    def _start_work(self, heading, fn, on_ok, error_page, steps,
                    warn_title=None,
                    warn="If Studio is interrupted it stops and shows what "
                         "it observed. It does not finish or roll back on "
                         "its own; Backups offers a choice only where the "
                         "observed files prove the exact state.",
                    progress_kind=None, progress_total=0, cancel_event=None,
                    cancel_text=None, cancel_label=None, cancel_desc=None,
                    stalled_text=None):
        # Every fn takes emit (the one _Worker contract). progress_kind
        # only says how the bar reads the payloads: "steps" means
        # emit((phase, done, total)) from the core callback, "fraction"
        # means emit(0..1) from FFmpeg, None means the core call reports
        # no counts and the bar stays indeterminate.
        if self.busy:
            return  # one worker, ever; a second start races the write
        if warn_title is None:
            warn_title = self._tw.leave_title
        self.busy = True; self._close_refused = False; self.error = ""
        self._work = {"heading": heading, "steps": steps,
                      "warn_title": warn_title, "warn": warn,
                      "progress_kind": progress_kind,
                      "progress_total": progress_total, "progress": None,
                      "cancel_event": cancel_event, "cancel_asked": False,
                      "cancel_text": cancel_text,
                      "cancel_label": cancel_label,
                      "cancel_desc": cancel_desc,
                      "stalled_text": stalled_text}
        self.page = "working"; self.render()

        def done(result):
            if self._closing or not _still_alive(self):
                return  # window torn down; drop the late completion
            self.busy = False
            self._snapshot_gen += 1
            self._recovery_cache = None  # the write may have changed journals
            self._assess_memo = None
            self._scan_cache = None  # and the per-layout scans (H2)
            self._tool_cache = None  # a write may have installed tools (H1)
            on_ok(result)

        def failed(message):
            if self._closing or not _still_alive(self):
                return  # window torn down; drop the late failure
            self.busy = False
            self._snapshot_gen += 1
            self._recovery_cache = None  # the write may have changed journals
            self._assess_memo = None
            self._scan_cache = None
            self._tool_cache = None
            self.page = error_page
            self.error = message; self.render()

        self._thread = self._run_job(fn, done, failed,
                                     on_progress=self._on_progress)

    def _on_progress(self, payload):
        """GUI thread only (queued signal). Paint what the core reported,
        nothing interpolated and no time remaining."""
        if self._closing or not _still_alive(self):
            return  # window torn down; a late paint has nowhere to land
        if isinstance(payload, tuple) and payload and payload[0] == "stalled":
            # The no-progress watchdog (row 518): FFmpeg has reported
            # nothing for a while. Say so and leave Cancel live; the
            # conversion is never killed on its own.
            self._work["stalled"] = True
            if self._p_text is not None:
                try:
                    self._p_text.setText(
                        self._work.get("stalled_text") or
                        "FFmpeg has stopped reporting progress. It may "
                        "be stuck. You can keep waiting, or cancel: "
                        "cancel stops FFmpeg and no partial track is "
                        "left at the target.")
                except RuntimeError:
                    pass
            return
        self._work["progress"] = payload
        bar, text = self._p_bar, self._p_text
        if bar is None or text is None:
            return
        try:
            if self._work.get("progress_kind") == "steps":
                phase, done, total = payload
                bar.setRange(0, 1000)
                bar.setValue(round(1000 * done / total) if total else 0)
                said = {"staged_and_backed_up":
                        "Copies made first and checked. Swapping in now.",
                        "step_done": "Swapping in.",
                        "closed": "Every recorded step is done and the "
                                  "change record is closed."}.get(phase, phase)
                text.setText(f"{said} {done} of {total} recorded steps done. "
                             "Step counts only: no time remaining, and no "
                             "cancel, because a journalled change is not "
                             "stopped part way by a button.")
                bar.setAccessibleName(f"{done} of {total} recorded steps done")
            else:
                fraction = max(0.0, min(1.0, float(payload)))
                bar.setRange(0, 1000); bar.setValue(round(1000 * fraction))
                if self._work.get("cancel_asked"):
                    return
                text.setText(f"FFmpeg has encoded {round(fraction * 100)} "
                             "percent of the song's timeline. That is the "
                             "encoded timeline, not a time remaining.")
                bar.setAccessibleName(
                    f"{round(fraction * 100)} percent of the timeline encoded")
        except RuntimeError:
            pass  # the page was rebuilt; the stored payload still stands

    def _cancel_work(self):
        event = self._work.get("cancel_event")
        if event is None:
            return
        event.set(); self._work["cancel_asked"] = True
        if self._p_cancel is not None:
            self._p_cancel.setEnabled(False)
        if self._p_text is not None:
            self._p_text.setText(self._work.get("cancel_text") or
                                 "Cancel asked for. The work is being "
                                 "stopped; nothing is written part way.")

    def fail(self, exc):
        self.error = str(exc); self.render()

    # ------------------------------------------------------------- shell
    def render(self):
        """Paint the current page, and never raise doing it.

        A page builder that raises used to trap the whole window:
        go() had already flipped the page, render() died before
        setCentralWidget, the old page stayed on screen, and the
        packaged excepthook scheduled the same failing render
        forever (Dec 28, 2026 full review, Blocker 2). Now a builder
        failure substitutes a plain error page built from primitives
        (see _page_failure), and any other failure in the paint is
        caught here: one guarded retry on the static error page,
        then whatever is on screen stays. render() returning without
        raising is also what breaks the excepthook cycle: its one
        scheduled re-render now lands on the error page instead of
        raising back into the hook."""
        try:
            self._render_inner()
        except Exception as exc:
            _log_line(f"render failed: {type(exc).__name__}: {exc}")
            self._render_faults = getattr(self, "_render_faults", 0) + 1
            if self._render_faults <= 1:
                try:
                    self._render_error_page(exc)
                except Exception:
                    pass  # leave the previous page; never raise
            return
        self._render_faults = 0
        self._hook_strikes = 0

    def _page_failure(self, exc):
        """The substitute page when a page builder raises. Built
        only from primitives that cannot raise (labels, notes, a
        section heading): it reads no layout, no snapshot and no
        filesystem, so it cannot fail the way the builder did. The
        shell around it (header, tabs, footer) still paints, so
        every tab stays reachable."""
        self.error = (f"Studio could not draw that screen "
                      f"({type(exc).__name__}). Nothing was written "
                      "by drawing it. Choose the folder again on the "
                      "Folder tab, or restart Studio.")
        main = self._main([
            section("That screen could not be drawn"),
            L("Something in that page failed while Studio was "
              "drawing it, so you are seeing this plain page "
              "instead. The failure is written in Studio's log.",
              13.5, DIM, wrap=True),
            note("Your files were not changed by a screen that "
                 "failed to draw. Switch tabs freely; if the same "
                 "page fails again, restart Studio and choose the "
                 "folder again.")])
        return [], main, None

    def _render_error_page(self, exc):
        """The static last-resort page, painted directly when even
        the guarded render failed once. Primitives only, and the
        caller swallows any failure here too: a window that cannot
        paint this keeps its previous page rather than dying."""
        ground = Ground()
        ground.setProperty("frame_surface", True)
        gb = vbox(ground, (16, 14, 16, 14), 0)
        frame = Frame(); gb.addWidget(frame)
        b = vbox(frame, (22, 18, 22, 18), 10)
        b.addWidget(L("Studio stopped there", 20, W, 800))
        b.addWidget(L(
            f"Something went wrong while Studio was drawing the "
            f"window ({type(exc).__name__}: {exc}). Nothing more "
            "was done. Restart Studio; if the folder was removed "
            "or changed, choose it again.", 13.5, DIM, wrap=True))
        b.addStretch(1)
        self.setCentralWidget(ground)

    def _render_inner(self):
        self._bucket = self._bucket_now()
        focused = QApplication.focusWidget()
        focus_id = focused.property("focus_id") if focused else None
        was_kb = bool(getattr(focused, "_kb_focus", False)
                      or isinstance(focused, QLineEdit))
        ground = Ground()
        ground.setProperty("frame_surface", True)
        # A maximised frameless window fills its screen: the shell's
        # outer margins go away with the frame they were spacing.
        gb = vbox(ground, (0, 0, 0, 0) if (self._frameless
                                           and self.isMaximized())
                  else (16, 14, 16, 14), 0)
        frame = Frame(); gb.addWidget(frame)
        b = vbox(frame, (0, 0, 0, 0), 0)
        if self._frameless:
            b.addWidget(TitleBar(self))
        b.addWidget(self._header())
        rule = QWidget(); rb = vbox(rule, (22, 2, 22, 0), 0); rb.addWidget(DripRule())
        b.addWidget(rule)
        b.addWidget(self._tabs())
        try:
            sub, main, rail = self._page()
        except Exception as exc:
            # A builder failure must not reach setCentralWidget's
            # caller as a raise with the old page still up (Blocker
            # 2): substitute the primitive error page and let the
            # shell finish painting around it.
            _log_line(f"page builder failed: {type(exc).__name__}: {exc}")
            sub, main, rail = self._page_failure(exc)
        for w in sub:
            b.addWidget(w)
        if self.error:
            holder = QWidget(); hb = vbox(holder, (22, 10, 22, 0), 0)
            hb.addWidget(banner("red", "Studio stopped there", self.error))
            b.addWidget(holder)
        if self.notice:
            holder = QWidget(); hb = vbox(holder, (22, 10, 22, 0), 0)
            hb.addWidget(banner("c", "Nothing to do", self.notice))
            b.addWidget(holder)
        # The tools offer is once-only: the first-launch prompt is
        # marked seen on any answer, including "I have my own copy"
        # and "Not now", and never comes back. Without this line a
        # player who answered it and never found the tools would
        # have nothing on any main screen pointing at the standing
        # route, so while the cached probe says a tool is missing a
        # plain banner says so here, with the same Set up tools
        # button the Mods and Convert screens use. It is passive (no
        # dialog, no download), it goes away by itself once the
        # probe finds every tool, and it stays off the Tools page
        # itself, which already says all of this per tool, and off
        # the Working page, where a download may be running.
        missing_tools = [] if (self.busy
                               or self.page.startswith("about")) \
            else self._tools_missing()
        if missing_tools:
            labels = {"ffmpeg": "FFmpeg",
                      "vgmstream": "vgmstream-cli"}
            names = " and ".join(labels[n] for n in missing_tools)
            holder = QWidget(); hb = hbox(holder, (22, 10, 22, 0), 10)
            hb.addWidget(banner(
                "y", "Tools are not set up yet",
                f"{names} not found on this PC. Convert needs FFmpeg "
                "and the loop check needs vgmstream-cli. Set them up "
                "in Settings > Tools: Studio can download each one "
                "there when you press the button, or you can choose "
                "your own copy. Nothing is downloaded from here."), 1)
            hb.addWidget(Btn("Set up tools", "ghost", icon="search",
                             on_click=lambda: self.go("about_tools"),
                             desc="Open Settings > Tools, where Studio "
                                  "can download the missing tools for "
                                  "you, or you can choose your own "
                                  "copies."),
                         0, Qt.AlignmentFlag.AlignTop)
            b.addWidget(holder)
        body = QWidget(); bb = hbox(body, (22, 12, 22, 12), 14)
        bb.addWidget(main, 2)
        if rail is not None:
            bb.addWidget(rail, 1)
        b.addWidget(body, 1)
        b.addWidget(self._footer())
        self.setCentralWidget(ground)
        if self.busy:
            for w in ground.findChildren(QAbstractButton):
                if not w.property("keep_enabled"):  # the real cancel, only
                    w.setEnabled(False)
        # Tab order is the visual tree: header, tabs, jump or steps, the
        # list and its action bar, then the help rail. Rebuilding the
        # page must not throw a keyboard user back to the top, so focus
        # returns to the same control when it still exists.
        stops = [w for w in ground.findChildren(QWidget)
                 if w.focusPolicy() != Qt.FocusPolicy.NoFocus
                 and w.isEnabled() and not w.isHidden()]
        for first, second in zip(stops, stops[1:]):
            QWidget.setTabOrder(first, second)
        again = next((w for w in stops if focus_id
                      and w.property("focus_id") == focus_id), None)
        if again is not None:
            again.setFocus(Qt.FocusReason.TabFocusReason if was_kb
                           else Qt.FocusReason.OtherFocusReason)
        else:
            self.setFocus()

    def _update_control(self):
        """The one spot beside the version in the header: the check
        control at rest, a brief Checking while the worker runs, the
        update offer when a newer release exists, and one plain line
        for up to date or could not check. Present in both frame
        modes because _header is shared; only the frameless strip is
        mode-specific, and the version does not live there."""
        state = self._update_state
        if state == "checking":
            return L("Checking...", 12.5, DIM, 600)
        if state == "update":
            return Btn(f"Update available: v{self._update_version}",
                       "ghost", small=True,
                       on_click=self._open_update_page,
                       desc="Open the release page in your browser. "
                            "Studio downloads nothing itself.")
        if state == "current":
            holder = QWidget(); hb = hbox(holder, spacing=10)
            hb.addWidget(L("You're up to date", 12.5, DIM, 600))
            hb.addWidget(Btn("Check for updates", "ghost", small=True,
                             on_click=self._start_update_check))
            return holder
        holder = QWidget(); hb = hbox(holder, spacing=10)
        if state == "failed":
            hb.addWidget(L("Couldn't check for updates", 12.5, DIM, 600))
        hb.addWidget(Btn("Check for updates", "ghost", small=True,
                         on_click=self._start_update_check))
        return holder

    def _start_update_check(self):
        """The header click, and the only way a check ever starts:
        no startup call, no timer, no retry. The request runs in a
        worker; the result settles on the GUI thread (the dispatcher, via
        _run_job), so a slow or hung network never freezes the
        window. The answer lives only in these fields."""
        if self._update_state == "checking" or self._closing:
            return
        self._update_state = "checking"
        self.render()
        opener = self._update_opener

        def settle(found):
            self._update_thread = None
            if self._closing or not _still_alive(self):
                return  # window torn down; drop the late result
            if found:
                self._update_state = "update"
                self._update_version = found["version"]
                self._update_url = found["url"]
            else:
                self._update_state = "current"
            self.render()

        def fail(_msg):
            self._update_thread = None
            if self._closing or not _still_alive(self):
                return
            self._update_state = "failed"
            self.render()

        self._update_thread = self._run_job(
            lambda _emit: studio_updates.check_for_update(opener=opener),
            settle, fail)

    # The opener the check uses; a seam for tests, which stub it so
    # no test ever touches the network. None means the real guarded
    # opener in updates.py.
    _update_opener = None

    def _open_update_page(self):
        if self._update_url:
            QDesktopServices.openUrl(QUrl(self._update_url))

    @property
    def _tw(self):
        """The words for the chosen target (see detection.target_words).
        Card wording is byte-identical to what the app has always said;
        an install folder is named as one, never as a card."""
        return target_words(getattr(self.layout, "kind", "card")
                            if self.layout else "card")

    def _header(self):
        w = QWidget(); b = hbox(w, (22, 12, 22, 0), 18)
        b.addWidget(Mark(), 0, Qt.AlignmentFlag.AlignBottom)
        version = QWidget(); vb = vbox(version, spacing=2)
        vb.addWidget(L(f"Encore Studio v{__version__}", 12.5, DIM, 600))
        vb.addWidget(self._update_control())
        b.addWidget(version, 0, Qt.AlignmentFlag.AlignBottom)
        b.addStretch(1)
        if self.layout:
            free, _ = free_of(self.layout.switch_dir)
            name = self.layout.sd_root.name or str(self.layout.sd_root)
            shown = QFontMetrics(F(12.5, 700)).elidedText(
                name, Qt.TextElideMode.ElideMiddle, 230)
            pill = Pill("card", [(shown + "  ·  ", True),
                                 ((human_bytes(free) + " free")
                                  if free is not None else
                                  "space unknown", True)])
            pill.setToolTip(name); pill.setAccessibleDescription(name)
            b.addWidget(pill, 0, Qt.AlignmentFlag.AlignBottom)
        else:
            b.addWidget(Pill("card", [("No folder chosen", True)], alert=True),
                        0, Qt.AlignmentFlag.AlignBottom)
        if self.width() >= 1050:
            free, _ = free_of(self.library_dir)
            b.addWidget(Pill("pc", [("Library on this PC  ·  ", False),
                                    ((human_bytes(free) + " free")
                                     if free is not None else
                                     "space unknown", True)]),
                        0, Qt.AlignmentFlag.AlignBottom)
        about = Btn("About & Help", "hlink", icon=None,
                    on_click=lambda: self.go("about"))
        about.setFixedHeight(36)
        holder = QWidget(); hb = hbox(holder, spacing=2)
        ic = QLabel(); ic.setPixmap(icon_pm("help", C1, 16))
        ic.setStyleSheet("background:transparent;")
        hb.addWidget(ic); hb.addWidget(about)
        b.addWidget(holder, 0, Qt.AlignmentFlag.AlignBottom)
        return w

    def _assess_once(self, layout):
        """assess_recovery for this layout, computed at most once
        per invalidation cycle and shared between the badge check
        and the scan snapshot's history scan: the assessment
        rehashes every stopped target, so the two jobs never pay
        for it twice, and a render never runs it at all. A failure
        is memoized too, so it is not retried on every render and
        both readers fail closed on it. The lock is held across the
        call, so a second job waits for the first one's result
        instead of starting its own assessment."""
        with self._assess_lock:
            memo = self._assess_memo
            if memo is not None and memo[0] is layout:
                if memo[1] == "ok":
                    return memo[2]
                raise memo[2]
            try:
                items = assess_recovery(layout)
            except Exception as exc:
                self._assess_memo = (layout, "error", exc)
                raise
            self._assess_memo = (layout, "ok", items)
            return items

    def _recovery_state(self):
        """The cached recovery assessment for the current layout, as
        (known, items). known is False when this layout has not been
        checked yet, or its check failed; callers fail closed on
        False, because a card Studio cannot read is exactly when the
        Backups badge matters most (row 501, Dec 21, 2026)."""
        if self.layout is None:
            return True, []
        cache = self._recovery_cache
        if cache is not None and cache[0] is self.layout:
            return cache[1], cache[2]
        return False, None

    def _kick_recovery_check(self):
        """Run assess_recovery off the GUI thread, once per layout.

        The assessment opens journals, fingerprints the card and
        rehashes targets; on a slow card it stalls for as long as
        that takes, so it never runs inside a render. Kicked from
        _tabs when a render finds no cached result for the layout;
        the result is cached per layout and the cache is invalidated
        after each write (see _start_work), so later renders only
        read the cache. A failed check is cached too: it is not
        retried on every render, and it fails closed until the
        layout changes or a write lands."""
        if (self.layout is None or self.busy or self._closing
                or self._recovery_thread is not None):
            return
        cache = self._recovery_cache
        if cache is not None and cache[0] is self.layout:
            return  # already checked for this layout, pass or fail
        layout = self.layout

        def settle(known, items):
            self._recovery_thread = None
            if self._closing or not _still_alive(self):
                return  # window torn down; drop the late result
            self._recovery_cache = (layout, known, items)
            self._needs_attention = bool(items) if known else True
            # Repaint so the badge lands, unless the player is
            # typing: a render rebuilds the window, and the next
            # natural render picks the badge up in that case.
            if not isinstance(QApplication.focusWidget(), QLineEdit):
                self.render()

        self._recovery_thread = self._run_job(
            lambda _emit: self._assess_once(layout),
            lambda items: settle(True, list(items)),
            lambda _msg: settle(False, None))

    def _run_job(self, fn, on_ok, on_fail, on_progress=None):
        """Run fn(emit) in a background thread; on_ok(result),
        on_fail(message) and on_progress(payload) run later on the GUI
        thread, through the dispatcher (see _Job). Returns the running
        job; closeEvent waits for every job of this window."""
        job = _Job(self, fn, on_ok, on_fail, on_progress)
        with _LIVE_JOBS_LOCK:
            _LIVE_JOBS.add(job)
        job.thread.start()
        return job

    # ------------------------------------------- Phase 1 snapshots
    def _tool_state(self):
        """(known, statuses): the cached tool snapshot. known is
        False while the first probe is still running; callers fail
        closed (tools read as not ready yet, with that said)."""
        if self._tool_cache is not None:
            return True, self._tool_cache
        return False, None

    def _tools_missing(self):
        """The names of the tools the cached probe did not find, in
        display order. Empty while the probe is still running (the
        state is not known yet, so nothing is claimed) and empty
        when every tool was found."""
        known, statuses = self._tool_state()
        if not known:
            return []
        return [name for name in ("ffmpeg", "vgmstream")
                if not statuses[name].ok]

    def _kick_tool_check(self):
        """Probe both tools in a worker, once, and cache the result
        (audit H1). Invalidated after install, pick, forget and
        remove, and on an explicit Recheck."""
        if (self.busy or self._closing or self._tool_thread is not None
                or self._tool_cache is not None):
            return
        gen = self._snapshot_gen

        def settle(statuses):
            self._tool_thread = None
            if self._closing or not _still_alive(self):
                return
            if gen != self._snapshot_gen:
                return  # computed before a write; drop it
            if statuses is not None:
                self._tool_cache = statuses
            if self.busy:
                return
            if not isinstance(QApplication.focusWidget(), QLineEdit):
                self.render()

        self._tool_thread = self._run_job(
            lambda _emit: {name: studio_tools.find_tool(name)
                           for name in ("ffmpeg", "vgmstream")},
            settle, lambda _m: settle(None))

    def _ffmpeg_status(self):
        """The cached FFmpeg status for renders and page builders.
        While the probe is still running this is honestly not-ready:
        conversion actions stay disabled and the detail says Studio
        is still checking, rather than a probe running on this
        thread or a made-up answer."""
        known, statuses = self._tool_state()
        if not known:
            self._kick_tool_check()
            return FfmpegStatus(
                False, None,
                "Studio is still checking for FFmpeg. This takes a "
                "moment the first time; the Convert and Mods actions "
                "switch on by themselves when the check finishes.")
        return ffmpeg_status(tool_status=statuses["ffmpeg"])

    def _invalidate_tools(self):
        self._snapshot_gen += 1
        self._tool_cache = None

    def _scan_state(self):
        """(known, data) for the per-layout scan snapshot (H2)."""
        if self.layout is None:
            return True, {}
        cache = self._scan_cache
        if cache is not None and cache["key"][0] is self.layout:
            return True, cache["data"]
        return False, None

    def _scan_get(self, key):
        """(state, value): state is ready, pending or error. An error
        value is the message; pages surface it as a could-not-check
        line, never as silent zeros (row 501 honesty)."""
        known, data = self._scan_state()
        if not known:
            self._kick_scan_check()
            return "pending", None
        return data.get(key, ("error", "that check did not run"))

    def _kick_scan_check(self):
        """Compute the per-layout scans once, in a worker (H2):
        card fingerprint, checklist, manifest summary, track list,
        pack list, pack overlaps and the Backups history scan.
        Keyed on (layout, fingerprint)
        (row 518). Each scan keeps its own error, so one failure
        does not blank the rest and none reads as empty."""
        if (self.layout is None or self.busy or self._closing
                or self._scan_thread is not None):
            return
        cache = self._scan_cache
        if cache is not None and cache["key"][0] is self.layout:
            return
        layout = self.layout
        gen = self._snapshot_gen

        def compute(_emit):
            try:
                fingerprint = card_fingerprint(layout)
            except Exception:
                fingerprint = None
            def history_scan():
                # The Backups page's heavy reads (Phase 7, row 578):
                # the history hashes every PC backup and builds the
                # undo preview, and the recovery assessment rehashes
                # every stopped target, so they run here, in the
                # dispatcher job, never inside a render. The recovery
                # options ride along per stopped item, so rendering
                # the Backups page reads only this snapshot.
                stopped = self._assess_once(layout)
                options = {}
                for item in stopped:
                    txid = item.get("id")
                    if not txid:
                        continue
                    try:
                        options[txid] = recovery_options(layout, txid)
                    except Exception as exc:
                        options[txid] = ("error",
                                         str(exc) or type(exc).__name__)
                return {"history": transaction_history(layout),
                        "stopped": stopped, "options": options}

            data = {}
            for key, fn in (
                    ("checklist", lambda: checklist(layout)),
                    ("manifest", lambda: manifest_summary(layout.game_dir)),
                    ("tracks", lambda: list_tracks(layout)),
                    ("titles", lambda: titles_scan(layout)),
                    ("packs", lambda: list_packs(layout)),
                    ("shelves", lambda: list_graffiti_shelves(layout)),
                    ("overlaps", lambda: pack_overlaps(layout)),
                    ("history", history_scan)):
                try:
                    data[key] = ("ready", fn())
                except Exception as exc:
                    data[key] = ("error", str(exc) or type(exc).__name__)
            return (fingerprint, data)


        def settle(result):
            self._scan_thread = None
            if self._closing or not _still_alive(self):
                return
            if gen != self._snapshot_gen:
                return  # computed before a write; drop it
            if result is not None:
                fingerprint, data = result
                self._scan_cache = {"key": (layout, fingerprint),
                                    "data": data}
                self._fp_known = fingerprint
            if self.busy:
                return
            if not isinstance(QApplication.focusWidget(), QLineEdit):
                self.render()

        self._scan_thread = self._run_job(compute, settle,
                                          lambda _m: settle(None))

    def _kick_fingerprint_check(self):
        """On focus regain (row 518): recompute the fingerprint in a
        worker; if the card changed under the same Layout, drop the
        scan and recovery snapshots so the next render rechecks."""
        if (self.layout is None or self.busy or self._closing
                or self._fp_thread is not None or self._fp_known is None):
            return
        layout = self.layout
        gen = self._snapshot_gen

        def settle(fingerprint):
            self._fp_thread = None
            if self._closing or not _still_alive(self):
                return
            if gen != self._snapshot_gen:
                return
            if fingerprint is not None and fingerprint != self._fp_known:
                self._fp_known = fingerprint
                self._scan_cache = None
                self._recovery_cache = None
                self._assess_memo = None
                self.render()

        self._fp_thread = self._run_job(
            lambda _emit: card_fingerprint(layout),
            settle, lambda _m: settle(None))

    def _tabs(self):
        w = QWidget(); b = hbox(w, (22, 6, 22, 0), 8)
        active = {"card": "card", "tracks": "tracks", "convert": "tracks",
                  "convert_review": "tracks", "graffiti": "graffiti",
                  "mods": "mods", "stats": "mods",
                  "join": "tracks",
                  "backups": "backups", "recovery": "backups",
                  "rename": "tracks",
                  "review": self.plan_back, "working": self.plan_back,
                  "done": self.plan_back}.get(self.page)
        needs = self._needs_attention if self.busy else False
        if self.layout and not self.busy:
            # Never while a worker writes: assessing mid-journal races
            # the write and can read a torn record as damage. The
            # assessment never runs on this thread either (see
            # _kick_recovery_check): a render only reads the cache,
            # and a layout that is unchecked, or whose check failed,
            # fails closed and shows the badge.
            known, items = self._recovery_state()
            if known:
                needs = bool(items)
            else:
                needs = True
                self._kick_recovery_check()
            self._kick_scan_check()
            self._kick_tool_check()
        self._needs_attention = needs
        for key, text, mini in (("card", "Folder", None), ("tracks", "Tracks", None),
                                ("graffiti", "Graffiti", None),
                                ("mods", "Mods", "UNTESTED"),
                                ("backups", "Backups", None)):
            b.addWidget(TabBtn(text, active == key, mini,
                               att=needs and key == "backups",
                               on_click=lambda k=key: self.go(k)))
        b.addStretch(1)
        return w

    def _footer(self):
        f = FooterBar(); f.setFixedHeight(44)
        b = hbox(f, (22, 0, 22, 0), 18)
        for key, text in (("Tab", "Move"), ("Enter", "Select"),
                          ("Esc", "Back"), ("F1", "Help")):
            k = L(key, 11, W, 800, align=Qt.AlignmentFlag.AlignCenter)
            k.setStyleSheet(f"background:{KBD.name()};color:{W.name()};"
                            "border-radius:3px;padding:3px 6px;")
            k.setMinimumWidth(26); k.setFixedHeight(22)
            pair = QWidget(); pb = hbox(pair, spacing=6)
            pb.addWidget(k); pb.addWidget(L(text, 12.5, DIM, 600))
            b.addWidget(pair)
        b.addStretch(1)
        right = elide("No account · nothing sent anywhere · "
                      "downloads only when you ask",
                      12.5, DIM2, 600)
        right.setAlignment(Qt.AlignmentFlag.AlignRight
                           | Qt.AlignmentFlag.AlignVCenter)
        b.addWidget(right)
        return f

    def _jump(self, items, current, fn):
        w = QWidget(); b = hbox(w, (22, 10, 22, 0), 6)
        b.addWidget(L("JUMP", 10.5, DIM2, 800, True, ls=.08))
        for it in items:
            b.addWidget(SkewChip(it, it == current,
                                 on_click=lambda i=it: fn(i),
                                 focus_id=f"jump:{it}"))
        b.addStretch(1)
        return w

    def _stepbar(self, back_text, back_page, steps, on):
        w = QWidget(); b = hbox(w, (22, 10, 22, 0), 8)
        back = Btn(back_text, "ghost", on_click=lambda: self.go(back_page))
        back.setFixedHeight(26)
        ic = QLabel(); ic.setPixmap(icon_pm("undo", C1, 15))
        ic.setStyleSheet("background:transparent;")
        b.addWidget(ic); b.addWidget(back); b.addSpacing(10)
        for i, s in enumerate(steps, 1):
            b.addWidget(SkewChip(f"{i} · {s}", i == on, done=i < on))
        b.addStretch(1)
        return w

    def _main(self, content, bar=None):
        f = panel(); b = vbox(f, (16, 6, 16, 14), 8)
        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.verticalScrollBar().setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.horizontalScrollBar().setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(
            f"QScrollArea{{background:transparent;border:0;}}"
            f"QScrollBar:vertical{{background:{WELL.name()};width:10px;}}"
            f"QScrollBar::handle:vertical{{background:{FBORD.name()};}}"
            f"QScrollBar:horizontal{{background:{WELL.name()};height:10px;}}"
            f"QScrollBar::handle:horizontal{{background:{FBORD.name()};}}"
            "QScrollBar::add-line,QScrollBar::sub-line{height:0;}")
        inner = QWidget(); inner.setStyleSheet("background:transparent;")
        # Reserve the 10px vertical scrollbar: offscreen and first-show
        # layouts otherwise put right-aligned text under it.
        ib = vbox(inner, (0, 0, 12, 0), 6)
        for w in content:
            ib.addWidget(w) if isinstance(w, QWidget) else ib.addLayout(w)
        ib.addStretch(1)
        scroll.setWidget(inner)
        b.addWidget(scroll, 1)
        if bar is not None:
            b.addWidget(bar)
        return f

    def _page(self):
        return {"card": self._card, "tracks": self._tracks,
                "convert": self._convert, "convert_review": self._convert_review,
                "join": self._join,
                "review": self._review, "working": self._working,
                "done": self._done, "graffiti": self._graffiti,
                "mods": self._mods, "stats": self._stats,
                "backups": self._backups, "recovery": self._recovery,
                "rename": self._rename,
                "about": self._about, "about_windows": self._about_windows,
                "about_tools": self._about_tools,
                "about_troubleshooting": self._about_troubleshooting}[self.page]()

    # -------------------------------------------------------------- card
    def _choose_folder(self):
        chosen = QFileDialog.getExistingDirectory(
            self, "Choose your SD card, install folder or Encore folder")
        if not chosen:
            return
        self._close_zip(); self.plan = None; self.repair = None
        self.queue = {}; self.sel_track = None; self.sel_change = None
        self.sel_png = None
        try:
            self.layout = detect_layout(chosen, self.library_base)
            self.refusal = ""
        except Refusal as exc:
            self.layout = None; self.refusal = str(exc)
        except (OSError, RuntimeError) as exc:
            # An unexpected detection failure is a banner, not a
            # crash or silence (audit M10).
            self.layout = None
            self.refusal = ("Studio could not read that folder: "
                            + (str(exc) or type(exc).__name__))
        self.page = "card"; self.render()

    def _check_again(self):
        """Re-detect, not just re-render: the old-folder pause, a pulled
        card and a different card at the same path are all cached in the
        Layout, so a repaint would keep refusing a sorted card."""
        if self.layout is None:
            return self.render()
        game = self.layout.game_dir
        self._close_zip(); self.plan = None; self.repair = None; self.queue = {}
        self._snapshot_gen += 1
        self._scan_cache = None; self._recovery_cache = None
        self._assess_memo = None
        self._fp_known = None
        try:
            self.layout = detect_layout(game, self.library_base)
            self.refusal = ""
        except Refusal as exc:
            self.layout = None; self.refusal = str(exc)
        except (OSError, RuntimeError) as exc:
            self.error = ("Studio could not check the folder again: "
                          + (str(exc) or type(exc).__name__)
                          + " Nothing was changed.")
            return self.render()
        self.page = "card"; self.render()

    def _card(self):
        return self._card_first() if self.layout is None else self._card_checklist()

    def _card_first(self):
        rows = [section("Choose your Encore folder"),
                L("Studio works with one folder at a time: your Switch SD "
                  "card, or the folder Encore is installed in on this PC. "
                  "It reads first and changes nothing until you approve a "
                  "list of files.", 13.5, DIM, wrap=True)]
        pick = Row(sel=True, seed=3, on_click=self._choose_folder, min_h=52,
                   name="Choose a folder",
                   desc="The SD card itself, its switch folder, "
                        "switch/jsrf-encore, or an Encore install folder. "
                        "Existing Encore folder only.")
        ic = QLabel(); ic.setPixmap(icon_pm("folder", INK, 20))
        ic.setStyleSheet("background:transparent;")
        pick.box.addWidget(ic)
        col = vbox(spacing=1)
        col.addWidget(L("CHOOSE A FOLDER", 14, INK, 800))
        col.addWidget(L("The SD card itself, its switch folder, or "
                        "switch/jsrf-encore, or the folder Encore is "
                        "installed in (game, save and settings in one "
                        "folder). Studio does not scan your drives.",
                        12, SEL_SUB, wrap=True))
        pick.box.addLayout(col, 1)
        pick.box.addWidget(Chip("Existing Encore folder only", "ok", "card"))
        rows.append(pick)
        if self.refusal:
            rows.append(banner("c", "That folder can't be used", self.refusal))
        rows.append(section("Before anything changes"))
        cards = [("1 · Read", "Studio looks at the folder and lists what "
                  "it finds. Reading changes nothing."),
                 ("2 · Review", "Every change shows its exact files and space "
                  "first. Nothing is written until you press the yellow button."),
                 ("3 · Copies first", "Any file Studio will replace or remove "
                  "is copied to this PC before the folder changes."),
                 ("4 · Undo", "Your latest change can be undone from Backups, "
                  "and undo can refuse if files no longer match. Undo never "
                  "touches your saves.")]
        for i in (0, 2):
            pair = QWidget(); pb = hbox(pair, spacing=12)
            for title, body in cards[i:i + 2]:
                c = card_box(title, body); pb.addWidget(c, 1)
            rows.append(pair)
        bar = actionbar(Btn("Choose folder…", "primary", "arrow",
                            on_click=self._choose_folder),
                        "Studio writes nothing to the folder to recognise "
                        "it. No fresh install: an existing Encore folder only.")
        rail = help_rail("Which folder?", [
            "Pick the SD card from your Switch, its <b>switch</b> folder, or "
            "<b>switch/jsrf-encore</b>, or the folder Encore is installed "
            "in on this PC (game, save and settings in one folder). Studio "
            "does not scan drives or guess.",
            "Pick one folder. Studio works with one folder at a time and "
            "shows it and its free space at the top of every screen.",
            "<b>Nothing chosen yet?</b> Graffiti prep and About &amp; Help "
            "work without a folder. Tracks need a folder first."])
        return [], self._main(rows, bar), rail

    def _card_checklist(self):
        layout = self.layout
        _cstate, _cvalue = self._scan_get("checklist")
        if _cstate == "pending":
            return ([], self._main([
                section(f"{self._tw.short} checklist"),
                empty_box(self._tw.checking,
                          "The checklist is being read in the "
                          "background, so the window stays responsive. "
                          "It appears here by itself when the check "
                          "finishes. Nothing has been changed.")]),
                help_rail("Checking", ["Reading changes nothing."]))
        if _cstate == "error":
            lines = []
            _checklist_error = _cvalue
        else:
            lines = _cvalue; _checklist_error = None
        titles = {"folder": ("Switch SD card"
                             if getattr(layout, "kind", "card") == "card"
                             else "Encore install folder"),
                  "old_folder": "Old jsrf-unleashed folder",
                  "nro": "Encore app", "second_nro": "Extra NRO",
                  "own_game": "Your game files", "media": "Media folder",
                  "free_space": "Free space", "tracks": "Custom tracks folder",
                  "track_health": "Track health"}
        rows = [section(f"{self._tw.short} checklist",
                        "Read just now · nothing was changed")]
        if _checklist_error:
            rows.append(banner(
                "red", f"Studio could not check {self._tw.this}",
                "The checklist could not be read: " + _checklist_error
                + ". Nothing was changed. Press Check again to retry."))
        if layout.old_folder is not None:
            # Board A4, core wording: Studio waits, Encore does the move.
            rows.append(banner(
                "red", "Paused until the old folder is sorted",
                (layout.staging_refusal or "") + " Card changes are paused "
                "on every tab. Reading, converting into your library and "
                "graffiti prep still work. Studio will not rename, move or "
                "merge either folder. Safely remove the card, start Encore "
                "once on the Switch, then put the card back and press Check "
                "again; Studio does not look again on its own."))
        _mstate, _mvalue = self._scan_get("manifest")
        if _mstate == "ready":
            summary = _mvalue
        else:
            summary = None
            if _mstate == "error":
                self.error = _mvalue
        try:
            unpack = unpack_note(layout)
        except Exception:
            unpack = None
        for line in lines:
            if line.id == "free_space":
                continue
            sel = line.id == self.sel_check
            row = Row(sel=sel, seed=4,
                      on_click=lambda i=line.id: (setattr(self, "sel_check", i),
                                                  self.render()),
                      name=titles.get(line.id, line.title),
                      desc=f"{line.status}. {line.detail}")
            chip = {"pass": Chip("Found", "ok"), "warning": Chip("Unknown", "warn"),
                    "fail": Chip("Not found", "bad")}.get(
                        line.status, Chip("Unknown", "warn"))
            chip.setFixedWidth(104); row.box.addWidget(chip)
            col = vbox(spacing=1)
            col.addWidget(L(titles.get(line.id, line.title), 14,
                            INK if sel else W, 700))
            detail = line.detail
            if line.id == "folder":
                detail += f"  {layout.game_dir}"
            col.addWidget(L(detail, 12, SEL_SUB if sel else DIM2, wrap=True))
            row.box.addLayout(col, 1)
            if line.id == "tracks":
                if not layout.custom_tracks.is_dir():
                    row.box.addWidget(Btn("Create it…", icon="plus", small=True,
                                          on_click=self._repair_review))
                else:
                    row.box.addWidget(Btn("Open Tracks", small=True,
                                          on_click=lambda: self.go("tracks")))
            rows.append(row)
            if line.id == "folder":
                erow = Row(); c = Chip("Found", "ok"); c.setFixedWidth(104)
                erow.box.addWidget(c)
                ecol = vbox(spacing=1)
                ecol.addWidget(L("Encore folder", 14, W, 700))
                ecol.addWidget(L("switch/jsrf-encore"
                                 if getattr(layout, "kind", "card") == "card"
                                 else str(layout.game_dir), 12, DIM2))
                erow.box.addLayout(ecol, 1); rows.append(erow)
        if layout.old_folder is None:
            row = Row()
            c = Chip("Not there", "ok"); c.setFixedWidth(104); row.box.addWidget(c)
            col = vbox(spacing=1)
            col.addWidget(L("Old jsrf-unleashed folder", 14, W, 700))
            col.addWidget(L("Not on this card, so nothing to sort out."
                            if getattr(layout, "kind", "card") == "card" else
                            "Not beside this install, so nothing to sort out.",
                            12, DIM2))
            row.box.addLayout(col, 1); rows.append(row)
        rows.append(section("Encore's own files",
                            "package list · integrity only"))
        if summary is None:
            rows.append(note("The package list could not be read just now. "
                             "Your game was not read."))
        else:
            chip = {"matched": Chip("Matches", "ok"),
                    "differences": Chip("Unknown", "warn"),
                    "missing": Chip("Unknown", "warn"),
                    "invalid": Chip("Can't read", "bad")}.get(
                        summary.state, Chip("Unknown", "warn"))
            head = QWidget(); hb = hbox(head, spacing=12)
            hb.addWidget(chip)
            col = vbox(spacing=2)
            title = {"matched": "Every listed file matches its package",
                     "differences": "Some files differ from the package list",
                     "missing": "No package list to check against",
                     "invalid": "The package list can't be believed"}.get(
                         summary.state,
                         "The package list is in a state Studio does "
                         "not recognise")
            col.addWidget(L(title + (f"  ·  {summary.version}"
                                     if summary.version else ""),
                            14, W, 700, wrap=True))
            col.addWidget(L(summary.detail, 12.5, DIM, wrap=True))
            if summary.result is not None:
                counts = summary.counts
                col.addWidget(note(
                    " · ".join(f"{counts[k]} {label}" for k, label in
                               (("matched", "matched"), ("missing", "missing"),
                                ("changed", "changed"),
                                ("expected_changes", "expected changes"),
                                ("extra", "extra"), ("refused", "refused")))
                    + ". Unknown is not broken: it can just mean a newer or "
                      "older Encore. This check never reads or hashes your game, "
                      "and this proves integrity only, not where the package "
                      "came from."))
            hb.addLayout(col, 1); rows.append(head)
            shown = [r for r in summary.rows() if r[0] != "matched"]
            if shown:
                words = {"missing": ("−", RED, "Missing"),
                         "changed": ("~", Y1, "Changed"),
                         "refused": ("×", RED, "Refused"),
                         "expected_changes": ("·", DIM, "Expected change"),
                         "extra": ("+", C1, "Extra")}
                rows.append(self._table([(
                    "Files that are not a plain match",
                    [(words[b][0], words[b][1], path,
                      f"{words[b][2]}. {detail}", "-")
                     for b, path, detail in shown])]))
                rows.append(note("Studio will not fix, delete or rename these "
                                 "for you. Each line is what the package list "
                                 "says against what is here; extra and "
                                 "expected changes are information, not "
                                 "corruption."))
        if unpack is not None and unpack.state == "one_image":
            rows.append(banner(
                "y", "One disc image: an estimate, not a requirement",
                unpack.detail + " Studio does not unpack your game and "
                "never reads it; names and sizes only."))
        rows.append(section("Space"))
        for name, path in ((self._tw.space_name, layout.switch_dir),
                           ("This PC", self.library_dir)):
            free, total = free_of(path)
            w = QWidget(); b = hbox(w, spacing=14); b.setContentsMargins(0, 5, 0, 5)
            lab = L(name, 13.5, W, 600); lab.setFixedWidth(96); b.addWidget(lab)
            if free is None or not total:
                b.addWidget(Meter(0, label=f"{name}: space unknown"), 1)
                txt = L("Space unknown: Studio could not read this "
                        "volume's free space.", 13.5, W, wrap=True)
            else:
                b.addWidget(Meter(1 - free / total,
                                  label=f"{name}: {human_bytes(free)} free of "
                                        f"{human_bytes(total)}"), 1)
                txt = L(f"{human_bytes(free)} free of {human_bytes(total)}",
                        13.5, W, wrap=True)
            txt.setMinimumWidth(120); txt.setMaximumWidth(180); b.addWidget(txt)
            rows.append(w)
        bar = actionbar(Btn("Check again", icon="loop", on_click=self._check_again),
                        Btn("Choose another folder…", icon="folder",
                            on_click=self._choose_folder), None,
                        Btn("Go to Tracks", "primary", "arrow",
                            on_click=lambda: self.go("tracks")))
        picked = next((x for x in lines if x.id == self.sel_check), None)
        if self.sel_check == "nro" or picked is None:
            rail = help_rail("Encore app", [
                "<b>Found</b> means Studio saw it. "
                + esc(summary.detail if summary else ""),
                "It doesn't promise the game runs. Only your Switch can "
                "show that."
                if getattr(layout, "kind", "card") == "card" else
                "It doesn't promise the game runs. Only running Encore "
                "can show that.",
                "If a file doesn't match, Studio says <b>Unknown</b>, not "
                "broken. Unknown can just mean a newer or older Encore than "
                "Studio knows.",
                "Version and file list come from the package list. Without "
                "one, Studio shows no version."])
        else:
            rail = help_rail(titles.get(picked.id, picked.title),
                             [esc(picked.detail),
                              "Reading changes nothing. Use Safely Remove "
                              "Hardware before taking the card out."
                              if getattr(layout, "kind", "card") == "card"
                              else "Reading changes nothing."])
        return [], self._main(rows, bar), rail

    def _repair_review(self):
        try:
            self.repair = plan_missing_folder_repair(self.layout)
        except Exception as exc:
            return self.fail(exc)
        self.plan = None; self.review_kind = ""; self.plan_back = "card"
        self.go("review")

    # ------------------------------------------------------------ tracks
    def _entries(self):
        if not self.layout:
            return []
        state, value = self._scan_get("tracks")
        if state == "ready":
            return value
        if state == "error":
            self._tracks_error = value
        return []

    def _toggle(self, entry):
        want = "off" if entry.active_path is not None else "on"
        if self.queue.get(entry.name) == want:
            self.queue.pop(entry.name)
        elif entry.state in ("active", "unmanaged", "disabled"):
            self.queue[entry.name] = want
        self.sel_track = entry.name; self.render()

    def _track_row(self, entry):
        sel = entry.name == self.sel_track
        row = Row(sel=sel, seed=3,
                  on_click=lambda n=entry.name: (setattr(self, "sel_track", n),
                                                 self.render()),
                  name=entry.name, desc=entry.reason)
        on = entry.active_path is not None
        if entry.name in self.queue:
            on = self.queue[entry.name] == "on"
        tog = Toggle(on, sel, on_click=lambda e=entry: self._toggle(e),
                     label=entry.name,
                     desc=("Waiting in the queue; nothing is written until "
                           "Review." if entry.name in self.queue else
                           f"Turn on to copy it {self._tw.to}, off to remove "
                           f"only the {self._tw.copy_noun}. Review comes first."))
        tog.setEnabled(entry.state in ("active", "unmanaged", "disabled"))
        row.box.addWidget(tog)
        checked = verify_adx(entry.path)
        col = vbox(spacing=1)
        col.addWidget(elide(entry.name, 14, INK if sel else W, 700))
        if entry.state == "drift" or not checked.ok:
            # Board B2: the problem in words on the row, not colour alone.
            col.addWidget(L(entry.reason, 12, SEL_SUB if sel else DIM2,
                            wrap=True))
        row.box.addLayout(col, 1)
        t = L(dur(checked.info.duration_seconds if checked.info else None),
              13.5, INK if sel else W, 600)
        t.setFixedWidth(56); row.box.addWidget(t)
        if entry.state == "drift":
            row.box.addWidget(Chip(self._tw.changed_cap, "warn"))
        elif checked.ok:
            row.box.addWidget(Chip("Checks out", "ok"))
            # The loop state is already read by the verify above for
            # every row, at no extra scan cost, so healthy rows show
            # it too (audit M6): Loops, or Plays once.
            if checked.info is not None:
                row.box.addWidget(Chip(
                    "Loops" if checked.info.loop is not None
                    else "Plays once", "mute"))
        else:
            row.box.addWidget(Chip("Invalid", "bad"))
        if self.width() >= 1050:
            # Below the breakpoint the section heading and help rail carry
            # where/size; keeping both columns clips the whole list.
            # _tw.short IS the display word ("Card" / "Install"); a
            # kind-keyed dict indexed by it raised KeyError for both
            # kinds here, which killed the whole Tracks render at
            # this width and trapped the flow's Done step (Dec 28,
            # 2026: Brandon's dead DONE button).
            _wn = self._tw.short
            where = {"active": Chip(f"{self._tw.on_cap} · on this PC"
                                    if self._tw.short == "Install"
                                    else "On card · on this PC",
                                    "mute", "card"),
                     "disabled": Chip("Only on this PC", "mute", "pc"),
                     "unmanaged": Chip("Not from this PC", "pink", "info"),
                     "drift": Chip(f"{_wn} + PC differ", "warn", "card")}.get(
                         entry.state,
                         Chip(f"State: {entry.state}", "warn", "info"))
            row.box.addWidget(where)
            s = L(human_bytes(entry.size), 13, INK if sel else DIM2,
                  700 if sel else 500, align=Qt.AlignmentFlag.AlignRight)
            s.setFixedWidth(72); row.box.addWidget(s)
        return row

    def _tracks(self):
        sub = [self._jump(["All", self._tw.on_cap, "Only on this PC",
                           "Not from this PC"], self.jump,
                          lambda i: (setattr(self, "jump", i), self.render()))]
        if not self.layout:
            main = self._main([section("On your folder"),
                               empty_box("No folder chosen yet",
                                         "There is nothing to list and no "
                                         "folder has been touched. Choose your "
                                         "SD card, install folder or Encore "
                                         "folder first; Studio reads before "
                                         "it changes anything.")],
                              actionbar(Btn("Choose folder…", "primary", "arrow",
                                            on_click=self._choose_folder)))
            return sub, main, help_rail("Tracks", [
                "Your tracks are kept on this PC. Turning one on copies "
                "it to your chosen folder. Turning it off removes only "
                "that folder's copy.",
                TRACKS_PAGE_LINE])
        self._tracks_error = None
        entries = self._entries()
        _tstate, _tvalue = self._scan_get("tracks") if self.layout else ("ready", None)
        if _tstate == "pending":
            main = self._main([section("Tracks"),
                               empty_box(self._tw.checking,
                                         "The track list is being read "
                                         "in the background. It appears "
                                         "here by itself when the check "
                                         "finishes. Nothing has been "
                                         "changed.")])
            return sub, main, help_rail("Tracks", [
                "Your tracks are kept on this PC. Turning one on copies "
                "it to your chosen folder.", TRACKS_PAGE_LINE])
        if _tstate == "error":
            main = self._main([section("Tracks"),
                               empty_box("Studio could not check the tracks",
                                         "The track list could not be "
                                         "read: " + str(_tvalue) + ". "
                                         "Nothing was changed, and no "
                                         "tracks are hidden by this: "
                                         "press Check again on the Folder "
                                         "tab to retry.")])
            return sub, main, help_rail("Tracks", [
                "Your tracks are kept on this PC. Turning one on copies "
                "it to your chosen folder."])
        if self.sel_track is None and entries:
            self.sel_track = entries[0].name
        count = sum(1 for e in entries if e.active_path is not None
                    and is_listable_adx(e.active_path))
        join = Btn("Join songs…", icon="join", desc=JOINED_TRACKS_GATED,
                   on_click=lambda: self.go("join"))
        join.setEnabled(bool(self.layout) and JOINED_TRACKS_ENABLED)
        tool_btns = [Btn("Convert a song…", icon="plus",
                         on_click=lambda: self.go("convert")), join,
                     Btn("Import files…", icon="folder",
                         on_click=self._import_adx),
                     Btn("Import zip…", icon="copy", on_click=self._import_zip,
                         focus_id="btn:import-zip",
                         desc="A zip of individual ADX tracks, imported whole "
                              "or not at all into your library, behind Review. "
                              "No partial import, and the zip is never copied "
                              f"{self._tw.to}.")]
        search = self._f_search = field(self.search, "Find a track", 240,
                                        name="Find a track")
        self._bind_field(search, "search")
        search.setAccessibleDescription(
            "Type part of a name and press Enter. Clear it to see everything.")
        search.returnPressed.connect(
            lambda: (setattr(self, "search", search.text()), self.render()))
        tools = QWidget()
        if self.width() < 1050:
            # Five controls in one row clip at the 900px minimum; same
            # controls, wrapped, nothing hidden behind a sideways scroll.
            tb = vbox(tools, (0, 8, 0, 0), 8)
            for pair in (tool_btns[:2], tool_btns[2:]):
                line = QWidget(); lb = hbox(line, spacing=10)
                for btn in pair:
                    lb.addWidget(btn)
                lb.addStretch(1); tb.addWidget(line)
            tb.addWidget(search)
        else:
            tb = hbox(tools, spacing=10)
            tb.setContentsMargins(0, 8, 0, 0)
            for btn in tool_btns:
                tb.addWidget(btn)
            tb.addStretch(1); tb.addWidget(search)
        rows = [tools,
                L("Your tracks are kept on this PC. Turning one on copies "
                  f"it {self._tw.to}. Turning it off removes only the "
                  f"{self._tw.copy_noun}. Joined tracks are not available "
                  "in this version.", 12.5, DIM2, wrap=True),
                note(TRACKS_PAGE_LINE)]
        _tstate2, _tscan = self._scan_get("titles")
        if _tstate2 == "ready" and _tscan is not None:
            if _tscan.get("problem"):
                rows.append(note("The track titles table could not be "
                                 "read: " + str(_tscan["problem"])))
            if _tscan.get("drift"):
                rows.append(note(
                    f"The titles.txt {self._tw.on_low} does not match the "
                    "titles in your library on this PC. It may have "
                    "been edited by hand. Studio's library copy is "
                    "the source, and the next change that touches "
                    "your tracks writes that copy over it."))
            for _orphan in _tscan.get("orphans", []):
                rows.append(note(
                    f"The title for {_orphan.file} ({_orphan.title}) "
                    f"names a track that is not in the library or "
                    f"{self._tw.on_low}. It is listed here, and it goes "
                    "away at the next change you apply, shown in that "
                    "change's review. Nothing is pruned while you "
                    "are only looking."))
            for _warn in _tscan.get("warnings", []):
                rows.append(note(_warn))
        # Listable, not Studio-strict: a mono track takes a place and
        # must not be told it takes none. Strict health is on the row.
        invalid = [e for e in entries if e.active_path is not None
                   and not is_listable_adx(e.active_path)]
        drifted = [e for e in entries if e.state == "drift"]
        hand = [e for e in entries if e.state == "unmanaged"]
        if self.layout.staging_refusal:
            rows.append(banner("red", f"{self._tw.short} changes are paused",
                               self.layout.staging_refusal))
        elif self._needs_attention:
            known, _items = self._recovery_state()
            if known:
                rows.append(banner("red", "A change stopped partway",
                                   f"{self._tw.short} changes are paused "
                                   "until you look at Backups. Studio has "
                                   "written nothing on its own, and it will "
                                   "not guess."))
            else:
                rows.append(banner(
                    "red",
                    f"Studio could not check {self._tw.records}",
                    f"The recovery check has not finished, or "
                    f"{self._tw.the} could not be read. Studio has "
                    "written nothing on its own, and it will not guess. "
                    "Backups shows what Studio can see."))
        if count > MAX_ACTIVE_TRACKS:
            rows.append(banner(
                "red", f"{count} tracks {self._tw.on_low}, Encore lists "
                       f"{MAX_ACTIVE_TRACKS}",
                (f"Which ones Encore lists past {MAX_ACTIVE_TRACKS} follows "
                 "arbitrary FAT directory order, not the alphabet, so it is "
                 if self._tw.short == "Card" else
                 f"Which ones Encore lists past {MAX_ACTIVE_TRACKS} follows "
                 "directory order, not the alphabet, so it is ")
                + f"not predictable. Turn at least {count - MAX_ACTIVE_TRACKS} "
                "off to be sure every track shows up. Invalid .adx files "
                "and sidecars take no place."))
        elif count == MAX_ACTIVE_TRACKS:
            rows.append(banner(
                "y", f"{self._tw.the_cap} is full at {MAX_ACTIVE_TRACKS}",
                "One more valid track would push something out of the list "
                "unpredictably. Turning one off in the same change can make "
                "room for another; the queue is checked on the result."))
        if invalid:
            rows.append(note(
                f"{len(invalid)} invalid .adx file(s) {self._tw.on_low} "
                "take no place and Encore skips them: "
                + ", ".join(e.name for e in invalid)
                + ". Studio leaves them alone unless you name one; an "
                  "invalid or overlong hand-placed name can still be renamed."))
        if drifted:
            rows.append(note(
                f"{len(drifted)} track(s) changed {self._tw.on_low}: "
                + ", ".join(e.name for e in drifted)
                + ". Studio will not overwrite either copy, and there is no "
                  "keep-this-one button in this version; sort the copies out "
                  "by hand, then check again."))
        if hand:
            keep = QWidget(); kb = hbox(keep, spacing=10)
            kb.addWidget(note(
                f"{len(hand)} track(s) are {self._tw.on_low} only, put "
                "there by hand or by Studio on another computer. Studio "
                "leaves them alone unless you choose."), 1)
            kb.addWidget(Btn("Keep all in my library…", icon="copy", small=True,
                             focus_id="btn:adopt-all",
                             desc=f"Copy every {self._tw.only_adj} track into "
                                  "this PC library, behind Review. The "
                                  f"{self._tw.copy_noun} copies are untouched.",
                             on_click=lambda: self._plan(
                                 lambda: plan_adopt_unmanaged(self.layout),
                                 "tracks")))
            rows.append(keep)
        shown = [e for e in entries if self.search.lower() in e.name.lower()]
        on_card = [e for e in shown if e.active_path is not None]
        only_pc = [e for e in shown if e.active_path is None]
        if self.jump == "Only on this PC":
            on_card = []
        if self.jump == self._tw.on_cap:
            only_pc = []
        if self.jump == "Not from this PC":
            on_card = [e for e in on_card if e.state == "unmanaged"]; only_pc = []
        if not entries:
            rows.append(empty_box(
                f"No tracks yet, {self._tw.on_low} or this PC",
                "Import a finished ADX, or convert a song from your own "
                "music. It lands in your library on this PC first; turning "
                f"it on copies it {self._tw.to}, behind Review. Nothing "
                "has been written."))
        elif self.search and not shown:
            rows.append(empty_box(
                f'Nothing matches "{self.search}"',
                "No track was hidden or changed by searching. Clear the "
                "search box and press Enter to see everything again."))
        elif not on_card and not only_pc:
            rows.append(empty_box(
                f"Nothing under {self.jump}",
                "This view is empty, the library is not. Choose All above "
                "to see every track Studio can see."))
        else:
            rows.append(section(self._tw.on_cap, right_widget=SegBar(count))
                        if self.width() >= 1050 else
                        section(self._tw.on_cap,
                                f"{count} of {MAX_ACTIVE_TRACKS} places used"))
            rows += [self._track_row(e) for e in on_card] or [empty_box(
                f"No tracks {self._tw.on_low} in this view",
                f"{count} of {MAX_ACTIVE_TRACKS} places are used. Turn a "
                "library track on and review the change to copy it over.")]
            rows.append(section("Only on this PC",
                                f"off: kept in your library, not "
                                f"{self._tw.on_low}"))
            rows += [self._track_row(e) for e in only_pc] or [empty_box(
                "Nothing only on this PC in this view",
                f"Everything Studio can see here is already "
                f"{self._tw.on_low}, or the view above is narrowing "
                "the list.")]
        bar = None
        if self.queue:
            desc = " · ".join(f"Turn {v} {n}" for n, v in self.queue.items())
            bar = actionbar(Chip(f"{len(self.queue)} changes waiting", "y"),
                            desc if self.width() >= 1050 else None,
                            Btn("CLEAR", "ghost",
                                on_click=lambda: (self.queue.clear(), self.render())),
                            Btn("Review changes", "primary", "arrow",
                                on_click=self._review_queue))
        entry = next((e for e in entries if e.name == self.sel_track), None)
        if entry is None:
            rail = help_rail("Tracks", [
                f"<b>{count} of {MAX_ACTIVE_TRACKS}</b> valid tracks "
                f"{self._tw.on_low}. Only valid, listable ADX counts "
                "toward the 64.",
                JOINED_TRACKS_GATED])
        else:
            extra = QWidget(); eb = vbox(extra, spacing=8)
            pair = QWidget()
            # Side by side these force the 260px rail wider than itself
            # and clip its text; stack them below the breakpoint.
            pb = (hbox(pair, spacing=8) if self.width() >= 1050
                  else vbox(pair, spacing=8))
            pb.addWidget(Btn("Show in folder", icon="folder", small=True,
                             on_click=lambda e=entry: QDesktopServices.openUrl(
                                 QUrl.fromLocalFile(str(e.path.parent)))))
            pb.addWidget(Btn("Rename…", small=True, focus_id="btn:rename",
                             desc="Rename this track everywhere it exists, "
                                  "behind Review. Encore remembers a track "
                                  "by name, so a renamed track has to be "
                                  "picked again there.",
                             on_click=lambda e=entry: self._open_rename(e)))
            pb.addStretch(1); eb.addWidget(pair)
            if entry.state == "unmanaged":
                eb.addWidget(Btn("Keep in my library…", icon="copy", small=True,
                                 focus_id="btn:adopt-one",
                                 desc=f"Copy this {self._tw.only_adj} track "
                                      "into this PC library, behind Review. "
                                      f"The {self._tw.copy_noun} is untouched.",
                                 on_click=lambda e=entry: self._plan(
                                     lambda: plan_adopt_unmanaged(
                                         self.layout, [e.name]), "tracks")),
                             0, Qt.AlignmentFlag.AlignLeft)
            if entry.library_path is not None:
                eb.addWidget(Btn("Remove from library…", small=True,
                                 on_click=lambda e=entry: self._plan(
                                     lambda: plan_remove_library_tracks(
                                         self.layout, [e.name]), "tracks")),
                             0, Qt.AlignmentFlag.AlignLeft)
            rail = help_rail(entry.name, [
                f"<b>In the game it's called {esc(Path(entry.name).stem)}.</b> "
                "The file name is the name you see, so keep it readable.",
                esc(entry.reason),
                "Studio reads the loop points in the ADX header, so the "
                "line above says whether this track loops or plays once. "
                "Encore loops a song from what is in the file.",
                "If you picked this track for an area's soundtrack in "
                "Encore, Encore remembers it by name."], extra)
        return sub, self._main(rows, bar), rail

    def _plan(self, make, back, kind=""):
        try:
            self.plan = make(); self.repair = None; self.review_kind = kind
        except Exception as exc:
            return self.fail(exc)
        self.plan_back = back; self.go("review")

    def _review_queue(self):
        # One journalled change for the whole queue, disables first, so
        # turning one off can make room for another at 64.
        enable = [n for n, v in self.queue.items() if v == "on"]
        disable = [n for n, v in self.queue.items() if v == "off"]
        self._plan(lambda: plan_track_changes(self.layout, enable=enable,
                                              disable=disable), "tracks")

    def _import_zip(self):
        picked, _ = QFileDialog.getOpenFileName(
            self, "Choose a zip of ADX tracks", "", "Zip of ADX tracks (*.zip)")
        if picked:
            self._prepare_zip(picked)

    def _prepare_zip(self, picked):
        # Zip preparation opens the archive and plans every track in
        # it; on a large zip that is seconds of work, so it runs in
        # the worker with the Working page (audit H3), never inside
        # this click. The plan it produces is treated as immutable
        # once it lands: Review reads it, nothing edits it.
        self._close_zip()
        layout = self.layout

        def work(_emit):
            return prepare_zip_track_import(layout, picked,
                                            destination="library")

        def on_ok(prepared):
            self.zip_import = prepared
            self.zip_name = Path(picked).name
            self.plan = prepared.plan; self.repair = None
            self.review_kind = "zip"; self.plan_back = "tracks"
            self.go("review")

        self.plan_back = "tracks"
        self._start_work(
            "Reading the zip", work, on_ok, "tracks",
            ["Tracks", "Working", "Review"],
            warn_title="Nothing is written yet",
            warn="Studio reads the zip and plans the import on this "
                 f"PC. The zip is never copied {self._tw.to}, and no "
                 "track is imported until you review the plan and "
                 "press the yellow button.")

    def _open_rename(self, entry):
        self.rename_for = entry.name; self.rename_name = entry.name
        self.rename_title = ""; self.rename_artist = ""
        if self.layout is not None:
            try:
                existing = load_master(self.library_dir).get(entry.name)
            except Exception:
                existing = None
            if existing is not None:
                self.rename_title = existing.title
                self.rename_artist = existing.artist
        self.go("rename")

    def _rename(self):
        sub = [self._stepbar("Back to Tracks", "tracks",
                             ["Choose", "Review", "Working", "Done"], 1)]
        entry = next((e for e in self._entries()
                      if e.name == self.rename_for), None)
        if entry is None:
            return (sub, self._main([empty_box(
                        "That track is not here any more",
                        "Nothing was renamed. Go back to Tracks and pick a "
                        "track Studio can still see.")],
                        actionbar(Btn("Back", icon="undo",
                                      on_click=lambda: self.go("tracks")))),
                    help_rail("Rename", ["Reading changes nothing."]))
        self._f_rename = field(self.rename_name, name="New file name")
        self._f_rename.setAccessibleDescription(
            "The whole file name, including .adx. At most 95 bytes. A name "
            f"Windows or {self._tw.the} would treat as another track is "
            "refused.")
        self._f_title = field(self.rename_title, name="Track title")
        self._f_artist = field(self.rename_artist, name="Artist")
        self._bind_field(self._f_rename, "rename_name")
        self._bind_field(self._f_title, "rename_title")
        self._bind_field(self._f_artist, "rename_artist")
        self._rename_preview = note("")
        def _refresh_preview(_text=""):
            leaf = self._f_rename.text().strip() or entry.name
            text, fallback = banner_preview(leaf, self._f_title.text(),
                                            self._f_artist.text())
            self._rename_preview.setText(
                "In game it will show: " + text
                + (". It " + FALLBACK_FONT_NOTE + "."
                   if fallback else "."))
        self._f_title.textChanged.connect(_refresh_preview)
        self._f_artist.textChanged.connect(_refresh_preview)
        count = note("")
        def recount(text):
            count.setText(f"{len(text.encode())} of 95 bytes, including .adx. "
                          "Checked by the core name rules at Review.")
        recount(self.rename_name)
        self._f_rename.textChanged.connect(recount)
        self._f_rename.textChanged.connect(_refresh_preview)
        _refresh_preview()
        where = {"active": f"{self._tw.on_cap} and in your library: both "
                           "copies move together.",
                 "disabled": f"Only on this PC: nothing is written "
                             f"{self._tw.to}.",
                 "unmanaged": f"{self._tw.on_cap} only: it stays "
                              f"{self._tw.only_adj}.",
                 "drift": f"{self._tw.changed_cap}: the core will refuse "
                          "until the two copies are sorted out by hand."}.get(
                              entry.state,
                              "Studio does not recognise this track's "
                              f"state ({entry.state}), so it will not "
                              "guess what a rename would move. The core "
                              "checks the track again at Review.")
        rows = [section("Rename a track"),
                L(entry.name, 14.5, W, 700, wrap=True),
                L(where + " New copies are written and checked first, then "
                  "the old name goes, with a copy kept on this PC, so undo "
                  "can put the old shape back. A case-only or Unicode-only "
                  f"change is refused, because {self._tw.the} may see it "
                  "as the same name.", 13.5, DIM, wrap=True),
                lbl("New file name"), self._f_rename, count,
                lbl("Title"), self._f_title, self._rename_preview,
                lbl("Artist"), self._f_artist, note(ARTIST_NOTE),
                note(HONESTY_ENTRY),
                note("Editing the title does not rename the file, and "
                     "renaming the file does not clear the title. "
                     "Clear the title to take the entered title away; "
                     "the track then shows its file name."),
                note("If you picked this track for an area's soundtrack in "
                     "Encore, Encore remembers it by name, so a renamed "
                     "track has to be picked again there. No suggested name "
                     "is invented for you.")]
        def review():
            self.rename_name = self._f_rename.text().strip()
            self.rename_title = self._f_title.text()
            self.rename_artist = self._f_artist.text()
            self._plan(lambda: plan_rename_track(
                self.layout, entry.name, self.rename_name,
                title=self.rename_title, artist=self.rename_artist),
                "tracks")
        bar = actionbar(Btn("Back", icon="undo",
                            on_click=lambda: self.go("tracks")), None,
                        Btn("Review rename", "primary", "arrow",
                            focus_id="btn:review-rename", on_click=review))
        return sub, self._main(rows, bar), help_rail("Rename", [
            "The file name is the name you see in the game, so keep it "
            "readable.",
            "An invalid or overlong hand-placed name can be renamed; the "
            f"64 cap is checked on the result, so renaming one into a "
            f"full {self._tw.space_name.lower()} can still refuse.",
            esc(entry.reason)])

    def _import_adx(self):
        picked, _ = QFileDialog.getOpenFileNames(
            self, "Choose finished ADX tracks", "", "ADX tracks (*.adx)")
        if not picked:
            return
        # Stored entries prefill ahead of the file-name guess, the
        # same precedence the Rename page uses: a name the user
        # already entered for a leaf is the record for that leaf.
        stored = {}
        try:
            master = load_master(self.library_dir)
        except Exception:
            master = None
        if master is not None:
            for p in picked:
                entry = master.get(Path(p).name)
                if entry is not None:
                    stored[Path(p).name] = entry
        dialog = _ImportTitlesDialog(self, [Path(p).name for p in picked],
                                     stored=stored)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        entered = dialog.titles()
        self._plan(lambda: plan_install_tracks(
            self.layout, picked, destination="library", titles=entered),
            "tracks")

    # ------------------------------------------------------------ review
    def _table(self, groups):
        f = panel(PANEL, TBORD); b = vbox(f, spacing=0)
        head = QWidget(); head.setStyleSheet(f"background:{WELL.name()};")
        hb = hbox(head, (10, 7, 10, 7), 10)
        for text, width in (("", 26), ("FILE", -2), ("WHAT HAPPENS", -3), ("SIZE", 90)):
            lab = L(text, 11, DIM2, 800, True, ls=.08,
                    align=Qt.AlignmentFlag.AlignRight if text == "SIZE" else None)
            if width > 0:
                lab.setFixedWidth(width); hb.addWidget(lab)
            else:
                hb.addWidget(lab, -width)
        b.addWidget(head)
        for title, items in groups:
            if not items:
                continue
            g = QWidget(); g.setStyleSheet(f"background:{WELL.name()};")
            gb = hbox(g, (10, 6, 10, 6))
            gb.addWidget(L(title.upper(), 11.5, C1, 900, True, ls=.1, wrap=True))
            b.addWidget(g)
            for sym, color, name, what, size in items:
                w = QWidget(); wb = hbox(w, (10, 6, 10, 6), 10)
                s = L(sym, 14, color, 900); s.setFixedWidth(26); wb.addWidget(s)
                n = L(name, 12.5, W, mono=True, wrap=True)
                n.setMinimumWidth(150); n.setToolTip(name)
                wb.addWidget(n, 2); wb.addWidget(L(what, 13.5, W, wrap=True), 3)
                z = L(size, 13.5, W, align=Qt.AlignmentFlag.AlignRight)
                z.setFixedWidth(90); wb.addWidget(z)
                b.addWidget(w)
        return f

    def _space_grid(self, plan):
        f = panel(PANEL, TBORD); b = vbox(f, spacing=0)
        rows = [("SPACE", "FREE NOW", "NEEDED AT THE BUSIEST MOMENT", "LEFT AT THAT MOMENT"),
                (self._tw.space_name, human_bytes(plan.card_free_bytes),
                 human_bytes(plan.card_byte_cost),
                 human_bytes(max(0, plan.card_free_bytes - plan.card_byte_cost))),
                ("This PC", human_bytes(plan.library_free_bytes),
                 human_bytes(plan.library_peak_bytes),
                 human_bytes(max(0, plan.library_free_bytes - plan.library_peak_bytes)))]
        for i, cells in enumerate(rows):
            w = QWidget()
            if i == 0:
                w.setStyleSheet(f"background:{WELL.name()};")
            wb = hbox(w, (10, 7, 10, 7), 10)
            for j, c in enumerate(cells):
                lab = (L(c, 11, DIM2, 800, True, ls=.08) if i == 0
                       else L(c, 13, W, 600 if j == 0 else 500))
                if j == 0:
                    lab.setFixedWidth(140); wb.addWidget(lab)
                else:
                    wb.addWidget(lab, 1)
            b.addWidget(w)
        return f

    def _review(self):
        back = self.plan_back
        sub = [self._stepbar(f"Back to {_page_name(back)}", back,
                             ["Choose", "Review", "Working", "Done"], 2)]
        rail = help_rail("Review", [
            f"Every change in Studio stops here first. You see each file "
            f"{self._tw.on_low} and on this PC, and the space each needs "
            "at the busiest moment.",
            "<b>Why two copies at once?</b> New files are written beside "
            f"the old ones, checked, and only then swapped in. So "
            f"{self._tw.the} briefly needs room for both.",
            "Any file Studio will replace or remove is copied to this PC "
            f"before {self._tw.the} changes. Backups are per change, not "
            "a full restore point."])
        head = L("<b>Nothing has been written yet.</b> This is every file "
                 "the change will touch.", 14.5, W, wrap=True)
        head.setTextFormat(Qt.TextFormat.RichText)
        if self.repair is not None:
            plan = self.repair
            items = [("+", C1, f"switch/jsrf-encore/{n}"
                      if getattr(self.layout, "kind", "card") == "card"
                      else display_path(self.layout,
                                        self.layout.game_dir / n),
                      "Created empty inside your existing Encore folder. "
                      "No file is written, so there is no backup and no undo.",
                      "-") for n in plan.folders]
            rows = [head, self._table([(self._tw.on_cap, items)]),
                    L(plan.summary(), 13.5, DIM, wrap=True)]
            primary = Btn("Create the folder", "primary", "arrow",
                          on_click=self._apply)
            primary.setEnabled(plan.ok and bool(plan.folders))
            return sub, self._main(rows, actionbar(
                Btn("Back", icon="undo", on_click=lambda: self.go(back)),
                "Checked again the moment you press the button: if anything "
                "changed, nothing is written.", primary)), rail
        if self.plan is None:
            return sub, self._main([head, empty_box(
                "Nothing to review",
                "No change was planned, so nothing will be written. Go "
                "back and choose something first.")], actionbar(
                Btn("Back", icon="undo", on_click=lambda: self.go(back)))), rail
        plan = self.plan
        if self.review_kind == "zip" and self.zip_import is not None \
                and not self.zip_import.report.ok:
            report = self.zip_import.report
            refused = {}
            for r in report.refusals:
                refused.setdefault(r.entry, []).append(r.reason)
            items = [("×", RED, name, "Refused: " + "; ".join(reasons) + ".", "-")
                     for name, reasons in refused.items()]
            items += [("·", DIM, name,
                       "Not imported either, and not checked as a track: a "
                       "zip is imported whole or not at all, so Studio does "
                       "not call this one usable.", "-")
                      for name in report.entries if name not in refused]
            rows = [L(f"Import {self.zip_name} · {len(report.entries)} "
                      "entries · nothing has been written yet.",
                      14.5, W, wrap=True),
                    banner("red", "This zip is refused whole",
                           "Nothing was extracted and no track was imported. "
                           "There is no partial import in this version, so "
                           "there is no import-the-rest button to offer. Fix "
                           "the zip and choose it again."),
                    self._table([("Entry in the zip", items)]),
                    note(f"Unchanged: the zip, your "
                         f"{self._tw.space_name.lower()}, your library.")]
            primary = Btn("Import this zip", "primary", "arrow")
            primary.setEnabled(False)
            return sub, self._main(rows, actionbar(
                Btn("Back", icon="undo", on_click=lambda: self.go(back)),
                "Every refusal is named. Nothing was written.", primary)), \
                help_rail("Why some files were refused", [
                    "A zip can hold names that would land outside the tracks "
                    "folder, names Windows changes behind your back, code, "
                    "links, a graffiti pack or a joined recipe. Studio "
                    "refuses those by name, and one refusal refuses the zip.",
                    "Mod packs are not imported from zips; make graffiti "
                    "and song packs under Mods."])
        if self.review_kind == "undo":
            head = L("<b>Nothing has been written yet.</b> This is the exact "
                     "undo the core planned, file by file. Your saves are "
                     "not part of this.", 14.5, W, wrap=True)
            head.setTextFormat(Qt.TextFormat.RichText)
            rail = help_rail("Undo", [
                "Undo puts back the files your latest finished change "
                "touched, after this Review. It never touches your saves "
                "or settings.",
                "Checked again under the writer lock when you press the "
                f"button: the same change, the same "
                f"{self._tw.space_name.lower()}, the same files and "
                "copies, or nothing is written.",
                "<b>Can't undo</b> is shown here in words when a copy is "
                "gone or changed, a record is damaged or unfinished, space "
                f"is short, or {self._tw.the} changed since. Per-change "
                "copies are not a full restore point."])
        elif self.review_kind == "zip":
            head = L(f"<b>Nothing has been written yet.</b> Import "
                     f"{esc(self.zip_name)} whole into your library. The zip "
                     f"itself is never copied {self._tw.to}, and one refused "
                     "track refuses the whole zip.", 14.5, W, wrap=True)
            head.setTextFormat(Qt.TextFormat.RichText)
        what = {"add": ("+", C1, "Added. Copied, checked, then given its name."),
                "remove": ("−", RED, "Removed. Copied to this PC first."),
                "replace": ("~", Y1, "Replaced with the new version. The old "
                                     "one is copied to this PC first.")}
        def items(volume):
            out = []
            for o in plan.operations:
                if o.volume != volume:
                    continue
                sym, color, text = what[o.kind]
                size = human_bytes(o.source_size or o.existing_size)
                if o.kind == "replace":
                    size = f"{human_bytes(o.existing_size)} → {human_bytes(o.source_size)}"
                out.append((sym, color, display_path(self.layout, o.target),
                            text, size))
            return out
        copies = [("+", C1, f"Change copies › {display_path(self.layout, o.target)}",
                   "A PC safety copy of the current version, made first."
                   if self.review_kind == "undo" else
                   "The current version, kept so Undo can put it back.",
                   human_bytes(o.existing_size))
                  for o in plan.operations if o.kind in ("replace", "remove")]
        record = [("+", C1, "Change record",
                   "What this change does, written on this PC. If it is "
                   "interrupted, Studio stops and shows what it observed. "
                   "It never finishes or rolls back on its own; Backups "
                   "offers a choice only where the observed files prove "
                   "the exact state.", "-")] \
            if plan.operations else []
        if not plan.operations and not plan.conflicts and not plan.refusals:
            rows = [head, empty_box(
                "Nothing to change",
                "The core planned no file changes, so there is nothing to "
                "approve and nothing will be written. Go back and choose "
                "something first.")]
            return sub, self._main(rows, actionbar(Btn(
                "Back", icon="undo", on_click=lambda: self.go(back)))), rail
        rows = [head]
        if plan.operations:
            rows.append(self._table([
                (f"{self._tw.on_cap} · {len(items('card'))} changes", items("card")),
                ("On this PC", items("library")),
                ("On this PC · copies made first", copies),
                ("Studio's record · this PC only", record)]))
        rows.append(L(plan.summary(self.layout), 12.5, DIM2, wrap=True))
        for text in plan.conflicts + plan.refusals:
            rows.append(banner("red", "This change is refused", text))
        if plan.operations:
            rows.append(self._space_grid(plan))
        n = len(plan.operations)
        verb = "Undo" if self.review_kind == "undo" else "Make"
        primary = Btn(f"{verb} this change" if n == 1
                      else f"{verb} these {n} changes",
                      "primary", "arrow", on_click=self._apply,
                      focus_id="btn:apply-review")
        primary.setEnabled(plan.ok and bool(n))
        return sub, self._main(rows, actionbar(
            Btn("Back", icon="undo", on_click=lambda: self.go(back)),
            "Checked again the moment you press the button: if anything "
            "changed, nothing is written.", primary)), rail

    def _apply(self):
        layout, plan, repair = self.layout, self.plan, self.repair
        kind, zip_import = self.review_kind, self.zip_import
        if repair is not None:
            def on_ok(made):
                self.done_text = ("Created " + ", ".join(made) + " inside "
                                  "your existing Encore folder. Nothing "
                                  "else was changed. No file was written, so "
                                  "there is no undo for it.")
                self.done_title = "CREATED"; self.done_undo = False
                self.repair = None; self.go("done")
            return self._start_work(
                "Creating the folder",
                lambda _emit: apply_missing_folder_repair(layout, repair),
                on_ok,
                self.plan_back, ["Choose", "Review", "Working", "Done"])

        def on_ok(result):
            self.done_text = (result.description + ". Files: "
                              + ", ".join(result.files) + ".")
            self.done_title = "WRITTEN"
            self.done_undo = kind != "undo"
            names = {o.target.name for o in plan.operations}
            self.queue = {n: v for n, v in self.queue.items()
                          if n not in names}
            self.plan = None; self.review_kind = ""; self.zip_import = None
            self.go("done")

        if kind == "undo":
            # apply_undo_plan reports no step counts, so no counts are shown.
            return self._start_work(
                "Undoing the latest change",
                lambda _emit: apply_undo_plan(layout, plan), on_ok,
                self.plan_back,
                ["Choose", "Review", "Working", "Done"])

        def run(emit):
            try:
                return apply_plan(
                    layout, plan,
                    progress_callback=lambda phase, done, total:
                        emit((phase, done, total)))
            finally:
                if zip_import is not None:
                    zip_import.close()  # scratch ends with the apply

        self._start_work("Making the change", run, on_ok, self.plan_back,
                         ["Choose", "Review", "Working", "Done"],
                         progress_kind="steps",
                         progress_total=len(plan.operations))

    def _working(self):
        work = self._work or {"heading": "Working",
                              "steps": ["Choose", "Review", "Working", "Done"],
                              "warn_title": self._tw.leave_title, "warn": ""}
        sub = [self._stepbar("Working", self.plan_back, work["steps"], 3)]
        if not self.busy:  # never animate progress for work that is not on
            rows = [empty_box("Nothing is running",
                              "This screen only shows progress while Studio "
                              "is really writing. Go back and review a "
                              "change first.")]
            return (sub, self._main(rows, actionbar(Btn(
                        "Back", icon="undo",
                        on_click=lambda: self.go(self.plan_back)))),
                    help_rail("What's happening", ["Nothing, at the moment."]))
        kind = work.get("progress_kind")
        self._p_cancel = None
        if kind == "steps":
            total = work.get("progress_total", 0)
            self._p_bar = progress_bar(f"0 of {total} recorded steps done")
            self._p_text = note(
                f"Copies first, checked, then the swap. 0 of {total} "
                "recorded steps done yet. Step counts only: no time "
                "remaining, and no cancel, because a journalled change is "
                "not stopped part way by a button.")
        elif kind == "fraction":
            self._p_bar = busy_bar()  # until FFmpeg first reports
            self._p_bar.setAccessibleName("Converting. FFmpeg has not "
                                          "reported progress yet.")
            self._p_text = note(
                "FFmpeg has not reported progress yet. When it does, this "
                "shows the encoded timeline, never a time remaining.")
        else:
            self._p_bar = busy_bar()
            self._p_text = note(
                "This core call reports no step counts, so Studio shows no "
                "percentage and no time remaining, and there is no safe "
                "cancel to offer. The bar moves only while the work is "
                "really running; this screen changes by itself when it "
                "finishes or refuses.")
        rows = [L(work["heading"].upper(), 18, W, 900, True, ls=.04),
                self._p_bar, self._p_text,
                banner("y", work["warn_title"], work["warn"])]
        if work.get("progress") is not None:
            self._on_progress(work["progress"])
        if self._close_refused:
            rows.append(banner("red", "Studio stayed open",
                               "Closing now would stop a write halfway, so "
                               "the window refused. Close it once this "
                               "finishes."))
        bar = None
        if work.get("cancel_event") is not None:
            # The cancel wording comes from the work item (audit M4):
            # a tool download is not a conversion, and its button and
            # description must say what cancelling that work does.
            self._p_cancel = Btn(
                work.get("cancel_label") or "Cancel conversion",
                icon="bad", focus_id="btn:cancel-convert",
                desc=work.get("cancel_desc") or
                     "Stop FFmpeg. No partial track is left at the target, "
                     f"and {self._tw.the} is not being touched.",
                on_click=self._cancel_work)
            self._p_cancel.setProperty("keep_enabled", True)
            self._p_cancel.setEnabled(not work.get("cancel_asked"))
            bar = actionbar(self._p_cancel,
                            "Cancel is real here, and only here: this "
                            "work has a safe stop, a journalled change "
                            "does not.")
        return sub, self._main(rows, bar), help_rail("What's happening", [
            "Studio copies first and changes the card last, where a card "
            "is involved at all." if self._tw.short == "Card" else
            "Studio copies first and changes the install folder last, "
            "where it is involved at all.",
            "A second writer is refused by the core lock while this runs.",
            "Tabs, Esc and the close button wait for the work instead of "
            "racing it."])

    def _done(self):
        sub = [self._stepbar(f"Back to {_page_name(self.plan_back)}", self.plan_back,
                             ["Choose", "Review", "Working", "Done"], 4)]
        head = QWidget(); hb = hbox(head, spacing=12)
        ic = QLabel(); ic.setPixmap(icon_pm("ok", C1, 30))
        ic.setStyleSheet("background:transparent;")
        hb.addWidget(ic); hb.addWidget(L(self.done_title, 22, W, 900, True, ls=.04))
        hb.addWidget(Chip(self.done_title.title(), "ok")); hb.addStretch(1)
        sure = {"CREATED": "An empty folder inside your existing Encore "
                           "folder. No file was written, so there is no "
                           "backup and no undo.",
                "CONVERTED": "A checked file in your PC library only. "
                             f"{self._tw.the_cap} was not touched, and "
                             "nothing is claimed about how it sounds or "
                             "loops.",
                "COPIED": "A hash-checked copy on this PC. The original "
                          f"record, {self._tw.the} and the library were not "
                          "changed.",
                "TOOLS READY": "Each tool was downloaded from its own "
                          "release, its checksum matched the pin in "
                          "Studio before the zip was opened, and it "
                          "started once to prove it runs. The tools "
                          "live in Studio's own folder on this PC; "
                          "nothing was installed system-wide.",
                "GRAFFITI MADE": "A checked graffiti file in a pack on "
                                 "this PC only. "
                                 f"{self._tw.the_cap} was not touched "
                                 "until you put the pack on it.",
                "SONG READY": "A checked song in a pack on this PC only. "
                              f"{self._tw.the_cap} was not touched until "
                              "you put the pack on it.",
                "STATS SAVED": "Checked copies of the character files in "
                               "a pack on this PC only. Your game folder "
                               f"was only read, and {self._tw.the} was not "
                               "touched until you put the pack on it.",
                "JOINED": "A checked file in your PC library only. "
                          f"{self._tw.the_cap} was not touched.",
                "SAVES COPIED": "A copy on this PC, read back file by file "
                                f"against {self._tw.the}. "
                                f"{self._tw.the_cap} was not changed."
                }.get(self.done_title,
                      "Studio wrote the files and read them back through "
                      "the operating system, which may be through a cache. "
                      "That is not proof of what is on the flash, and there "
                      "is no checked-on-the-card tier in this version."
                      if self._tw.short == "Card" else
                      "Studio wrote the files and read them back through "
                      "the operating system, which may be through a cache. "
                      "That is not proof of what is in the folder, and "
                      "there is no checked-in-the-folder tier in this "
                      "version.")
        tools_done = self.done_title == "TOOLS READY"
        # Results that only touched this PC get no card caveats: the
        # safe-removal note and the card-reader rail are for card writes.
        pc_only = self.done_title in ("TOOLS READY", "CONVERTED", "COPIED",
                                      "GRAFFITI MADE", "SONG READY",
                                      "STATS SAVED", "JOINED", "SAVES COPIED")
        rows = [head, L(self.done_text + ("" if tools_done else
                        " Studio did not write to your saves."),
                        14.5, W, wrap=True),
                section("How sure is Studio?"),
                card_box("Now · " + self.done_title.title(), sure)]
        if not pc_only and self._tw.short == "Card":
            rows.append(note("Use Safely Remove Hardware before taking "
                             "the card out."))
        items = ([Btn("Undo this change…", icon="undo",
                      focus_id="btn:undo-this",
                      on_click=self._undo_review)] if self.done_undo else [])
        bar = actionbar(*items, None,
                        Btn("Done", "primary", "arrow",
                            on_click=lambda: self.go(self.plan_back)))
        if tools_done:
            rail = help_rail("The tools", [
                "The tools live in Studio's own folder in your user "
                "folder. Settings > Tools can forget your own picked "
                "file or remove Studio's copy at any time."])
        elif pc_only:
            rail = help_rail("On this PC", [
                "This result is on this PC only. Nothing reaches "
                f"{self._tw.the} until you put it there behind Review."])
        else:
            rail = help_rail("Written, not yet checked", [
                "Card readers can hold on to data after Windows thinks "
                "it's written. Studio can't see inside them."
                if self._tw.short == "Card" else
                "Studio read the files back after writing them. That "
                "is what this screen can promise, no more."])
        return sub, self._main(rows, bar), rail

    # ----------------------------------------------------------- convert
    def _pick_ffmpeg(self):
        picked, _ = QFileDialog.getOpenFileName(
            self, "Choose the FFmpeg program file", "",
            "FFmpeg (ffmpeg ffmpeg.exe);;All files (*)")
        if not picked:
            return
        try:
            set_ffmpeg_path(Path(picked))
        except Exception as exc:
            self.error = str(exc)
            if ffmpeg_override() is not None:
                self.error += (" Your earlier pick, "
                               + ffmpeg_override().name
                               + ", is still the one Studio will use.")
            return self.render()
        # The pick changes which FFmpeg Studio uses: drop the cached tool
        # snapshot so the page stops showing the old status.
        self._invalidate_tools()
        if self.convert_source and self.convert_probe is None:
            self._kick_audio_probe()
        self.render()

    def _kick_audio_probe(self):
        """Read the chosen song's length with FFmpeg in a worker, so a
        slow or stuck FFmpeg never freezes the window. The result is
        kept only if the same song is still chosen when it lands."""
        source = self.convert_source
        if source is None or self._closing:
            return
        self._audio_probe_gen += 1
        gen = self._audio_probe_gen
        self.convert_probe = None
        self.convert_probe_note = ""
        self._audio_probe_pending = True

        def settle(probe, problem):
            if self._closing or not _still_alive(self):
                return
            if gen != self._audio_probe_gen or source != self.convert_source:
                return  # another song was chosen meanwhile
            self._audio_probe_pending = False
            self.convert_probe = probe
            self.convert_probe_note = problem
            if self.busy:
                return
            if not isinstance(QApplication.focusWidget(), QLineEdit):
                self.render()

        self._run_job(lambda _emit: probe_audio(source),
                      lambda probe: settle(probe, ""),
                      lambda message: settle(None, str(message)))

    def _pick_song(self):
        picked, _ = QFileDialog.getOpenFileName(
            self, "Choose a song", "",
            "Audio (*.wav *.flac *.mp3 *.ogg *.opus *.aac *.aiff)")
        if picked and self.layout and source_problem(self.layout, Path(picked)):
            self.error = (f"Studio will not read {Path(picked).name}: "
                          + source_problem(self.layout, Path(picked)) + ".")
            return self.render()
        if picked:
            self.convert_source = Path(picked)
            self.convert_name = self.convert_source.stem
            # Title/Artist prefill: the same "Title - Artist" split
            # the import dialog uses, so a source named that way
            # fills both fields. (The probe proves name, size and
            # duration only, so no tag value is invented for the
            # prefill.) The produced file's name above keeps the
            # whole stem either way.
            self.convert_title, self.convert_artist = \
                guess_title_artist(self.convert_source.name)
            self.convert_ack = False  # the silence choice is per song
            self.convert_loop = False; self.convert_loop_start = "0.0"
            self.convert_probe = None; self.convert_probe_note = ""
            self._audio_probe_gen += 1  # drop a check of the last song
            self._audio_probe_pending = False
            if self._ffmpeg_status().available:
                self._kick_audio_probe()
            self.render()

    def _radio(self, title, body, on=False, locked=False, on_click=None):
        if on_click is not None and not locked:
            f = RadioCard(on, on_click)
            f.setSizePolicy(QSizePolicy.Policy.Preferred,
                            QSizePolicy.Policy.Minimum)
        else:
            f = QFrame()
            f.setStyleSheet(f"QFrame{{background:{PANEL.name()};border:1px solid "
                            f"{(Y1 if on else TBORD).name()};}}")
        b = hbox(f, (12, 10, 12, 10), 10)
        dot = L("◉" if on else "○", 18, Y1 if on else DIM)
        b.addWidget(dot, 0, Qt.AlignmentFlag.AlignTop)
        col = vbox(spacing=3)
        head = QWidget(); hb = hbox(head, spacing=8)
        hb.addWidget(L(title, 14.5, DISTX if locked else W, 700))
        if locked:
            hb.addWidget(Chip("Locked", "mute", "lock"))
        hb.addStretch(1); col.addWidget(head)
        col.addWidget(L(body, 12.5, DIM2, wrap=True))
        b.addLayout(col, 1)
        for child in f.findChildren(QWidget):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        f.setAccessibleName(title + (", chosen" if on else
                                     ", locked" if locked else
                                     ", not chosen"))
        f.setAccessibleDescription(body)
        return f

    def _convert(self):
        sub = [self._stepbar("Back to Tracks", "tracks",
                             ["Song", "Review", "Working", "Done"], 1)]
        src = self.convert_source
        ff = self._ffmpeg_status()
        left = QWidget(); lb = vbox(left, spacing=7)
        lb.addWidget(lbl("Song"))
        shown = (QFontMetrics(F(13, 900, True, .06)).elidedText(
                     src.name, Qt.TextElideMode.ElideMiddle, 330)
                 if src else "Choose a song…")
        pick = Btn(shown, "raw" if src else "", icon="folder",
                   on_click=self._pick_song, focus_id="btn:choose-song",
                   desc=str(src) if src else None)
        lb.addWidget(pick)
        lb.addWidget(note("Works with WAV, FLAC, MP3, OGG, Opus, AAC and AIFF."
                          + (f"  {human_bytes(src.stat().st_size)} on this PC."
                             if src and src.is_file() else "")))
        if self.convert_probe is not None:
            lb.addWidget(note(
                f"FFmpeg reports {dur(self.convert_probe.duration_seconds)} "
                f"and {human_bytes(self.convert_probe.size)}. Name, size and "
                "duration are the facts Studio can prove; no stream list is "
                "invented."))
        elif self.convert_probe_note:
            lb.addWidget(banner("y", "FFmpeg could not read that song",
                                self.convert_probe_note))
        elif self._audio_probe_pending and src is not None:
            lb.addWidget(note("FFmpeg is reading the song's length. You can "
                              "carry on choosing the settings meanwhile."))
        lb.addWidget(lbl("Audio stream"))
        lb.addWidget(note("The first audio stream is used. Studio does not "
                          "list streams in this version."))
        pair = QWidget(); pb = hbox(pair, spacing=12)
        self._f_start = field(self.convert_start, name="Start at, seconds")
        self._f_end = field(self.convert_end, "end of song", name="End at, seconds")
        self._bind_field(self._f_start, "convert_start")
        self._bind_field(self._f_end, "convert_end")
        for title, w in (("Start at (seconds)", self._f_start),
                         ("End at (seconds)", self._f_end)):
            c = QWidget(); cb = vbox(c, spacing=4); cb.addWidget(lbl(title)); cb.addWidget(w)
            pb.addWidget(c, 1)
        lb.addWidget(pair)
        lb.addWidget(lbl("Fade out at the end (seconds)"))
        self._f_fade = field(self.convert_fade, name="Fade out at the end, seconds"); lb.addWidget(self._f_fade)
        self._bind_field(self._f_fade, "convert_fade")
        lb.addWidget(lbl("Name in the game"))
        self._f_name = field(self.convert_name, name="Name in the game"); lb.addWidget(self._f_name)
        self._bind_field(self._f_name, "convert_name")
        n = len((self.convert_name + ".adx").encode())
        lb.addWidget(note(f".adx · {n} of 95 bytes. Letters Windows treats "
                          "as the same name as another track are refused by "
                          "the core name rules."))
        lb.addWidget(lbl("Title"))
        self._f_convert_title = field(self.convert_title, name="Track title")
        self._bind_field(self._f_convert_title, "convert_title")
        lb.addWidget(self._f_convert_title)
        self._convert_preview = note("")
        def _refresh_convert_preview(_text=""):
            leaf = (self._f_name.text().strip() or "your-song") + ".adx"
            artist_w = getattr(self, "_f_convert_artist", None)
            text, fallback = banner_preview(
                leaf, self._f_convert_title.text(),
                artist_w.text() if artist_w is not None else "")
            self._convert_preview.setText(
                "In game it will show: " + text
                + (". It " + FALLBACK_FONT_NOTE + "."
                   if fallback else "."))
        self._f_convert_title.textChanged.connect(_refresh_convert_preview)
        self._f_name.textChanged.connect(_refresh_convert_preview)
        _refresh_convert_preview()
        lb.addWidget(self._convert_preview)
        lb.addWidget(lbl("Artist"))
        self._f_convert_artist = field(self.convert_artist, name="Artist")
        self._bind_field(self._f_convert_artist, "convert_artist")
        self._f_convert_artist.textChanged.connect(_refresh_convert_preview)
        _refresh_convert_preview()
        lb.addWidget(self._f_convert_artist)
        lb.addWidget(note(ARTIST_NOTE))
        lb.addWidget(note(HONESTY_ENTRY))
        lb.addStretch(1)
        right = QWidget(); rb = vbox(right, spacing=8)
        rb.addWidget(lbl("When the song ends"))
        def pick(loop):
            self._save_convert_fields(); self.convert_loop = loop
            self.render()
        rb.addWidget(self._radio("Loop the song (untested)",
                                 "When the song ends it goes back to the loop "
                                 "point and keeps playing, the way Encore's "
                                 "own music does. " + LOOP_UNTESTED_NOTE,
                                 on=self.convert_loop,
                                 on_click=lambda: pick(True)))
        if self.convert_loop:
            row = QWidget(); rr = vbox(row, spacing=4)
            rr.addWidget(lbl("Loop back to (seconds into the converted song)"))
            self._f_loop = field(self.convert_loop_start,
                                 name="Loop back to, seconds")
            self._bind_field(self._f_loop, "convert_loop_start")
            rr.addWidget(self._f_loop)
            rr.addWidget(note("0 loops the whole song. Studio rounds the "
                              "point to the nearest earlier 32 samples, "
                              "under a thousandth of a second."))
            rb.addWidget(row)
        rb.addWidget(self._radio("Play once, then silence",
                                 "The next track won't start on its own. "
                                 "You're choosing this on purpose.",
                                 on=not self.convert_loop,
                                 on_click=lambda: pick(False)))
        ack = QWidget(); ab = hbox(ack, spacing=10)
        tog = Toggle(self.convert_ack,
                     on_click=lambda: (self._save_convert_fields(),
                                       setattr(self, "convert_ack",
                                               not self.convert_ack),
                                       self.render()),
                     label="Play once, then silence, I understand",
                     desc="Explicit acknowledgement. Without it the core "
                          "refuses to convert, and Review stays closed.")
        tog.setProperty("focus_id", "toggle:no-loop-ack")
        ab.addWidget(tog)
        ab.addWidget(L("Yes: play once, then silence. The next track will "
                       "not start on its own.", 13.5, W, 600, wrap=True), 1)
        if not self.convert_loop:
            rb.addWidget(ack)
        if not src:
            rb.addWidget(empty_box(
                "No song chosen yet",
                "Choose one of your own songs on the left. Studio reads "
                "it on this PC and writes nothing until you review the "
                "conversion."))
        rb.addWidget(card_box("You'll get",
                              f"{self.convert_name or 'your-song'}.adx · "
                              + ("loops" if self.convert_loop else "plays once")
                              + ". Goes into your library on this PC. Turn "
                              f"it on afterwards to copy it {self._tw.to}."))
        if not ff.available:
            rb.addWidget(banner("red", "FFmpeg not found", ff.detail
                                + " Nothing was written."))
            rb.addWidget(Btn("Set up tools", icon="search",
                             on_click=lambda: self.go("about_tools"),
                             desc="Open Settings > Tools, where Studio "
                                  "can download the pinned FFmpeg for "
                                  "you, or you can choose your own "
                                  "copy."))
            rb.addWidget(Btn("Choose FFmpeg…", "ghost",
                             on_click=self._pick_ffmpeg,
                             desc="Use an FFmpeg program file you pick. "
                                  "Studio runs its version check before "
                                  "using it."))
        else:
            rb.addWidget(note(ff.detail + f" Found at {ff.path}."))
            rb.addWidget(Btn("Use a different FFmpeg…", "ghost",
                             on_click=self._pick_ffmpeg))
        rb.addStretch(1)
        cols = QWidget(); cb = hbox(cols, spacing=16)
        cb.addWidget(left, 1); cb.addWidget(right, 1)
        primary = Btn("Review", "primary", "arrow", on_click=self._convert_next)
        ready = self.convert_loop or self.convert_ack
        primary.setEnabled(bool(src) and ff.available and bool(self.layout)
                           and ready)
        bar = actionbar(Btn("Cancel", on_click=lambda: self.go("tracks")),
                        ("No loudness control in this version."
                         + ("" if ready else
                            " Turn on the play-once acknowledgement first."))
                        if self.layout
                        else "Choose a folder first: the library lives "
                             "with that choice.", primary)
        return sub, self._main([cols], bar), help_rail(
                "Loop or play once" if self.convert_loop else "Play once, then silence", [
            "Encore loops a track only if the file says where the loop is. "
            "Studio writes that into the file when you choose Loop.",
            "A song that plays once stops at the end, and the area stays "
            "quiet until the next track is picked.",
            "Converting uses FFmpeg on this PC: a file you pick, the "
            "copy Studio downloaded for you, or one on PATH. Studio "
            "checks the result is a standard 44.1 kHz stereo track before "
            "it is added. Conversion is a PC file, not a journalled "
            "change, so there is no undo for it."])

    def _bind_field(self, widget, attr):
        """Keep a typed value in the window's state as it is typed.
        Many redraws are not the player's doing (a window maximise, a
        finished background check, the update check), and each rebuilds
        the fields from state; without this, what was typed since the
        last explicit save was thrown away. textEdited fires only for
        the player's own edits, so a flow that sets the state itself
        (a new song's name) still wins on the next render."""
        widget.textEdited.connect(lambda text, a=attr: setattr(self, a, text))

    def _save_convert_fields(self):
        if hasattr(self, "_f_name"):
            self.convert_name = self._f_name.text().strip()
            if getattr(self, "_f_convert_title", None) is not None:
                try:
                    self.convert_title = self._f_convert_title.text()
                    self.convert_artist = self._f_convert_artist.text()
                except RuntimeError:
                    pass
            self.convert_start = self._f_start.text()
            self.convert_end = self._f_end.text()
            self.convert_fade = self._f_fade.text()
            if getattr(self, "_f_loop", None) is not None and self.convert_loop:
                try:
                    self.convert_loop_start = self._f_loop.text()
                except RuntimeError:
                    pass

    def _loop_request(self):
        """(LoopRequest or None, None) or (None, plain refusal)."""
        if not self.convert_loop:
            return None, None
        text = (self.convert_loop_start or "").strip() or "0"
        try:
            value = float(text)
            if not math.isfinite(value) or value < 0:
                raise ValueError
        except ValueError:
            return None, (f"The loop point ({text!r}) is not a number of "
                          "seconds. Nothing was written.")
        return LoopRequest(value), None

    def _convert_options(self):
        """(ConvertOptions, None) or (None, plain refusal). A typed time
        Studio cannot read refuses in words; it is never silently
        treated as zero or the end of the song."""
        values = {}
        for label, text, required in (("start", self.convert_start, True),
                                      ("end", self.convert_end, False),
                                      ("fade out", self.convert_fade, True)):
            text = (text or "").strip()
            if not text and not required:
                values[label] = None; continue
            try:
                values[label] = float(text) if text else 0.0
                if not math.isfinite(values[label]) or values[label] < 0:
                    raise ValueError
            except ValueError:
                return None, (f"The {label} time ({text!r}) is not a number "
                              "of seconds. Nothing was written.")
        return ConvertOptions(trim_start=values["start"],
                              trim_end=values["end"],
                              fade_out=values["fade out"]), None

    def _convert_next(self):
        self._save_convert_fields()
        self.go("convert_review")

    def _convert_review(self):
        sub = [self._stepbar("Back to Song", "convert",
                             ["Song", "Review", "Working", "Done"], 2)]
        dest = self.library_dir / "tracks" / (self.convert_name + ".adx")
        rows = [L("Nothing has been written yet. This is a confirmation, not "
                  "a transaction: conversion writes a checked scratch file in the library "
                  "and is not journalled or undoable.", 14.5, W, wrap=True),
                self._table([("On this PC", [("+", C1, dest.name,
                              f"Converted from {self.convert_source.name if self.convert_source else ''}, "
                              + ("loops" if self.convert_loop else "plays once")
                              + ", then checked as standard ADX.",
                              "-")])]),
                note(f"Destination: {dest}"),
                note(("Loops back to " + (self.convert_loop_start or "0")
                      + " seconds when it ends. " + LOOP_UNTESTED_NOTE)
                     if self.convert_loop else
                     "Acknowledged: play once, then silence. There is no "
                     "loudness control, and cancelling the conversion "
                     "leaves no partial track."
                     if self.convert_ack else
                     "The play-once acknowledgement is off, so the core "
                     "would refuse. Go back and turn it on.")]
        # The name is a leaf or nothing: ../ in the field must not walk
        # the destination out of the library tracks folder.
        name_bad = track_name_problem(self.convert_name + ".adx")
        title_bad = (title_problem(self.convert_title)
                     if self.convert_title.strip() else None) or \
            (artist_problem(self.convert_artist)
             if self.convert_artist.strip() else None)
        if title_bad:
            rows.append(banner("red", "That title cannot be stored",
                               title_bad + ". Nothing was written."))
        _options, numbers_bad = self._convert_options()
        numbers_bad = numbers_bad or self._loop_request()[1]
        source_bad = (source_problem(self.layout, self.convert_source)
                      if self.layout and self.convert_source else None)
        for bad in (name_bad and f"{self.convert_name}.adx: {name_bad}.",
                    numbers_bad,
                    source_bad and f"Studio will not read that song: {source_bad}."):
            if bad:
                rows.append(banner("red", "This conversion is refused", bad))
        exists = dest.exists() or dest.is_symlink()
        if exists:
            rows.append(banner("red", "That track is already in your library",
                               f"{dest.name} is there, and conversion never "
                               "overwrites it. Choose another name. Nothing "
                               "was written."))
        primary = Btn("Convert", "primary", "arrow",
                      focus_id="btn:do-convert", on_click=self._do_convert)
        primary.setEnabled((self.convert_loop or self.convert_ack)
                           and not exists and not name_bad and not title_bad
                           and not numbers_bad and not source_bad
                           and self._ffmpeg_status().available)
        bar = actionbar(Btn("Back", icon="undo", on_click=lambda: self.go("convert")),
                        None, primary)
        return sub, self._main(rows, bar), help_rail("Review", [
            f"{self._tw.the_cap} is not touched. Turn the track on "
            f"afterwards to copy it {self._tw.to}, behind Review like "
            "everything else."])

    def _do_convert(self):
        options, bad = self._convert_options()
        loop, loop_bad = self._loop_request()
        bad = bad or loop_bad or track_name_problem(self.convert_name + ".adx") or (
            title_problem(self.convert_title)
            if self.convert_title.strip() else None) or (
            artist_problem(self.convert_artist)
            if self.convert_artist.strip() else None) or (
            source_problem(self.layout, self.convert_source)
            if self.layout and self.convert_source else None)
        if bad:
            self.error = str(bad); return self.render()
        dest = self.library_dir / "tracks" / (self.convert_name + ".adx")
        source = self.convert_source

        def on_ok(result):
            title_note = ""
            if self.convert_title.strip():
                try:
                    table = load_master(self.library_dir)
                    set_title_entry(
                        table, result.path.name, self.convert_title,
                        self.convert_artist,
                        sha256_file(result.path))
                    save_master(self.library_dir, table)
                    title_note = (" Its title is saved in your library "
                                  "for Encore to show.")
                except Exception as exc:
                    title_note = f" Its title was not saved: {exc}"
            self.done_text = (f"Converted {result.path.name}. "
                              f"{result.verify_reason}. "
                              + " ".join(result.warnings)
                              + title_note
                              + " It is in your library only; turn it on "
                                f"behind Review to copy it {self._tw.to}. "
                                "Conversion is not journalled, so there is "
                                "no undo for it.")
            self.done_title = "CONVERTED"; self.done_undo = False
            self.plan_back = "tracks"; self.go("done")

        self.plan_back = "tracks"
        cancel = threading.Event()
        ack = self.convert_ack
        self._start_work(
            "Converting your song",
            lambda emit: convert_track(
                source, dest, options, loop=loop, acknowledge_no_loop=ack,
                progress_callback=emit, cancel_event=cancel,
                on_stalled=lambda: emit(("stalled",))),
            on_ok, "convert", ["Song", "Review", "Working", "Done"],
            warn_title=self._tw.not_touched_title,
            warn="Conversion writes a checked scratch file beside the "
                 "target in your library, then commits it without "
                 "clobbering. It is not journalled or undoable. Turn the "
                 f"track on afterwards, behind Review, to copy it "
                 f"{self._tw.to}.",
            progress_kind="fraction", cancel_event=cancel)

    # ---------------------------------------------------------- join
    def _join_pick(self):
        picked, _ = QFileDialog.getOpenFileNames(
            self, "Choose songs to join", "",
            "Audio (*.wav *.flac *.mp3 *.ogg *.opus *.aac *.aiff *.adx)")
        for raw in picked:
            p = Path(raw)
            bad = source_problem(self.layout, p) if self.layout else None
            if bad:
                self.error = f"Studio will not read {p.name}: {bad}."
                continue
            if p not in self.join_picks:
                self.join_picks.append(p)
        self.render()

    def _join_move(self, i, step):
        self._save_join_fields()
        j = i + step
        if 0 <= j < len(self.join_picks):
            self.join_picks[i], self.join_picks[j] = self.join_picks[j], self.join_picks[i]
        self.render()

    def _join_drop(self, i):
        self._save_join_fields()
        del self.join_picks[i]
        self.render()

    def _save_join_fields(self):
        for attr, name in (("_f_jname", "join_name"), ("_f_jfade", "join_fade")):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    setattr(self, name, w.text().strip())
                except RuntimeError:
                    pass

    def _join(self):
        sub = [self._stepbar("Back to Tracks", "tracks",
                             ["Songs", "Working", "Done"], 1)]
        ff = self._ffmpeg_status()
        left = QWidget(); lb = vbox(left, spacing=7)
        lb.addWidget(lbl("Songs, in playing order"))
        if not self.join_picks:
            lb.addWidget(empty_box("No songs yet",
                                   "Add two or more of your own songs, or ADX "
                                   "tracks. Studio reads them on this PC and "
                                   "writes nothing until you press Join."))
        for i, p in enumerate(self.join_picks):
            row = QWidget(); rb_ = hbox(row, spacing=8)
            rb_.addWidget(L(f"{i + 1}.", 13.5, DIM, 800))
            rb_.addWidget(L(p.name, 13.5, W, 700), 1)
            up = Btn("Up", "ghost", on_click=lambda _=False, i=i: self._join_move(i, -1))
            up.setEnabled(i > 0); up.setAccessibleName(f"Move {p.name} up")
            down = Btn("Down", "ghost", on_click=lambda _=False, i=i: self._join_move(i, 1))
            down.setEnabled(i < len(self.join_picks) - 1)
            down.setAccessibleName(f"Move {p.name} down")
            drop = Btn("Remove", "ghost", on_click=lambda _=False, i=i: self._join_drop(i))
            drop.setAccessibleName(f"Remove {p.name} from the joined track")
            for b_ in (up, down, drop):
                rb_.addWidget(b_)
            lb.addWidget(row)
        lb.addWidget(Btn("Add songs…", icon="plus", on_click=self._join_pick,
                         desc="Choose songs or ADX tracks on this PC."))
        lb.addStretch(1)
        right = QWidget(); rb = vbox(right, spacing=8)
        rb.addWidget(lbl("Name in the game"))
        self._f_jname = field(self.join_name, name="Joined track name in the game")
        self._bind_field(self._f_jname, "join_name")
        rb.addWidget(self._f_jname)
        rb.addWidget(lbl("Crossfade between songs (seconds, 0 to 12)"))
        self._f_jfade = field(self.join_fade, name="Crossfade, seconds")
        self._bind_field(self._f_jfade, "join_fade")
        rb.addWidget(self._f_jfade)

        def pick(loop):
            self._save_join_fields(); self.join_loop = loop; self.render()
        rb.addWidget(self._radio("Loop the joined track",
                                 "After the last song it starts again from "
                                 "the first. Looping has not been played on a Switch by "
                                 "Studio's makers yet. If the loop sounds wrong in "
                                 "Encore, join the songs again to play once.",
                                 on=self.join_loop, on_click=lambda: pick(True)))
        rb.addWidget(self._radio("Play once, then silence",
                                 "After the last song the area goes quiet "
                                 "until the next track is picked.",
                                 on=not self.join_loop,
                                 on_click=lambda: pick(False)))
        rb.addWidget(card_box("You'll get",
                              f"{self.join_name or 'your-mix'}.adx · one entry "
                              "in Encore's menu, no skip inside it. Up to "
                              f"{MAX_JOINED_SECONDS // 60} minutes. Goes into "
                              "your library on this PC; turn it on to copy "
                              f"it {self._tw.to}."))
        if not ff.available:
            rb.addWidget(banner("red", "FFmpeg not found", ff.detail))
        rb.addStretch(1)
        cols = QWidget(); cb = hbox(cols, spacing=16)
        cb.addWidget(left, 1); cb.addWidget(right, 1)
        primary = Btn("Join", "primary", "join", focus_id="btn:do-join",
                      on_click=self._do_join)
        primary.setEnabled(len(self.join_picks) >= 2 and ff.available
                           and bool(self.layout))
        bar = actionbar(Btn("Cancel", on_click=lambda: self.go("tracks")),
                        "Joining writes one checked track into your PC "
                        f"library. {self._tw.the_cap} is not touched.",
                        primary)
        return sub, self._main([cols], bar), help_rail("Joined tracks", [
            "Studio crossfades the songs you pick into one track. Encore "
            "shows it as one entry in the Music menu, named after the file.",
            "There is no skip inside a joined track: it plays as one song.",
            f"Joined tracks can be up to {MAX_JOINED_SECONDS // 60} minutes "
            "for now. Long ones have not been played on a Switch yet, so the "
            "limit is careful on purpose."])

    def _do_join(self):
        self._save_join_fields()
        name = (self.join_name or "").strip()
        bad = track_name_problem(name + ".adx")
        try:
            fade = float(self.join_fade or "0")
            if not math.isfinite(fade) or not 0 <= fade <= 12:
                raise ValueError
        except ValueError:
            bad = bad or "the crossfade must be a number of seconds from 0 to 12"
            fade = 0.0
        for p in self.join_picks:
            why = source_problem(self.layout, p) if self.layout else None
            if why:
                bad = bad or f"Studio will not read {p.name}: {why}"
        dest = self.library_dir / "tracks" / (name + ".adx")
        if dest.exists() or dest.is_symlink():
            bad = bad or (f"{dest.name} is already in your library, and joining "
                          "never overwrites it. Choose another name")
        if bad:
            self.error = str(bad).rstrip(".") + ". Nothing was written."
            return self.render()
        picks, loop = list(self.join_picks), self.join_loop

        def on_ok(result):
            self.done_text = (f"Joined {len(picks)} songs into {result.path.name}. "
                              f"{result.verify_reason}. "
                              + " ".join(result.warnings)
                              + " It is in your library only; turn it on "
                                f"behind Review to copy it {self._tw.to}.")
            self.done_title = "JOINED"; self.done_undo = False
            self.join_picks = []
            self.plan_back = "tracks"; self.go("done")

        self.plan_back = "tracks"
        cancel = threading.Event()
        self._start_work(
            "Joining your songs",
            lambda emit: render_joined_track(
                picks, dest, fade, loop=loop,
                progress_callback=emit, cancel_event=cancel,
                on_stalled=lambda: emit(("stalled",))),
            on_ok, "join", ["Songs", "Working", "Done"],
            warn_title=self._tw.not_touched_title,
            warn="Joining writes a checked scratch file beside the target in "
                 "your library, then keeps it without overwriting anything.",
            progress_kind="fraction", cancel_event=cancel)

    # ---------------------------------------------------------- graffiti
    def _tile(self, entry):
        path = entry.path
        sel = self.sel_png == str(path)
        f = QFrame(); f.setFixedWidth(178)
        # Selected gets the graffiti yellow bar under the preview, never
        # an outline box (Dec 17); the frame border stays normal.
        f.setStyleSheet(f"QFrame{{background:{WELL.name()};"
                        f"border:1px solid {TBORD.name()};}}")
        b = vbox(f, (2, 2, 2, 2), 0)
        # A link or unreadable file is named, never read through for a
        # preview the core refused to make.
        preview = _Preview(path if entry.info else None, self.preview)
        preview.setFixedHeight(68)
        preview.clicked = lambda p=str(path): (setattr(self, "sel_png", p),
                                               self.render())
        preview.setAccessibleName(path.name + (", selected" if sel else ""))
        preview.setAccessibleDescription(
            f"{entry.reason}. Enter selects it. Prep only; nothing goes "
            f"{self._tw.to}.")
        preview.setProperty("focus_id", f"tile:{path}")
        preview.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        b.addWidget(preview)
        if sel:
            bar = QWidget(); bar.setFixedHeight(6)
            bar.setStyleSheet(
                "background:qlineargradient(x1:0,y1:0,x2:1,y2:0,"
                f"stop:0 {Y1.name()},stop:1 {Y2.name()});border:0;")
            b.addWidget(bar)
        cap = QWidget(); cb = vbox(cap, (10, 7, 10, 8), 3)
        cb.addWidget(elide(path.name, 12.5, Y1 if sel else W, 700))
        if entry.info and (entry.info.has_alpha_channel
                           or entry.info.has_transparency_chunk):
            cb.addWidget(Chip("Transparency data", "ok"))
        elif entry.ok:
            cb.addWidget(Chip("Solid background", "warn"))
        else:
            cb.addWidget(Chip("Not usable", "bad"))
            cb.addWidget(L(entry.reason, 11.5, DIM2, wrap=True))
        b.addWidget(cap)
        return f

    def _graffiti(self):
        """The Graffiti tab (split from Mods, Dec 28): choose a design,
        check it at its shelf size and preview, make it into graffiti,
        and see the packs that made. Staging those packs lives on
        Mods. The page reads in that order, one section per step."""
        sub = [self._jump(["All"] + [s.upper() for s in SLOTS], self.g_jump,
                          lambda i: (setattr(self, "g_jump", i), self.render())),
               ]
        holder = QWidget(); hb = vbox(holder, (22, 10, 22, 0), 0)
        hb.addWidget(banner("y", "Graffiti is new and untested",
                            UNTESTED_NOTE + " Your designs are never "
                            f"changed, and {self._tw.the} only changes "
                            "behind Review, from Mods."))
        sub.append(holder)
        tools = QWidget(); tb = hbox(tools, spacing=10); tb.setContentsMargins(0, 8, 0, 0)
        tb.addWidget(Btn("Import PNG…", icon="plus", on_click=self._import_png))
        for s in SLOTS:
            tb.addWidget(SkewChip(s.upper(), self.shelf == s,
                                  on_click=lambda x=s: (setattr(self, "shelf", x),
                                                        self.render()),
                                  focus_id=f"shelf:{s}"))
        tb.addStretch(1)
        tb.addWidget(lbl("Preview on"))
        for name in ("Checker", "Dark", "Light"):
            tb.addWidget(SkewChip(name, self.preview == name,
                                  on_click=lambda n=name: (setattr(self, "preview", n),
                                                           self.render()),
                                  focus_id=f"preview-on:{name}"))
        shelves_ready = True
        shelves_problem = None
        if self.layout:
            # The shelves ride the scan snapshot like every other
            # per-layout read (Dec 28, 2026 review, S10): the builder
            # used to list and stat the library itself on the GUI
            # thread on every render, and a design deleted mid-read
            # raised straight out of the page.
            _sstate, _svalue = self._scan_get("shelves")
            if _sstate == "ready":
                shelves = [(sh.slot, sh.label, list(sh.entries), sh.note)
                           for sh in _svalue]
            else:
                shelves = []
                shelves_ready = False
                if _sstate == "error":
                    shelves_problem = _svalue
        else:
            # No folder chosen: the core shelf reader needs a Layout, so
            # this lists the same PC library plainly and writes nothing.
            shelves = []
            for slot in SLOTS:
                folder = self.library_dir / "graffiti" / slot
                found = []
                if folder.is_dir() and not folder.is_symlink():
                    for path in sorted(folder.iterdir()):
                        if path.is_symlink() or not path.is_file() \
                                or not path.name.casefold().endswith(".png"):
                            found.append(GraffitiEntry(
                                path.name, path, 0, False,
                                "not read here; choose a folder for the "
                                "core shelf check"))
                        else:
                            r = inspect_png(path)
                            try:
                                size = path.stat().st_size
                            except OSError:
                                found.append(GraffitiEntry(
                                    path.name, path, 0, False,
                                    "the file went away while Studio "
                                    "was reading the shelf; check "
                                    "again"))
                                continue
                            found.append(GraffitiEntry(
                                path.name, path, size, r.ok,
                                r.reason, r.info))
                shelves.append((slot, slot.upper(), found, ""))
        total = sum(len(e) for _s, _l, e, _n in shelves)
        size = sum(x.size for _s, _l, e, _n in shelves for x in e)
        usable = sum(1 for _s, _l, e, _n in shelves for x in e if x.ok)
        rows = [section("Choose a design"), tools,
                note("Shelves show relative size only, and you choose the "
                     "shelf. Make graffiti turns a design into a pack for a "
                     "stock slot at the canvas size the community graffiti "
                     "tool documents for it, which hasn't been checked on a "
                     "Switch yet. Studio doesn't show your design in a game "
                     "scene.")]
        if not shelves_ready:
            if shelves_problem is not None:
                rows.append(banner(
                    "red", "Studio could not read the shelves",
                    "The designs on this PC could not be listed: "
                    + str(shelves_problem) + ". Nothing was changed. "
                    "Press Check again on the Folder tab to retry."))
            else:
                rows.append(note(
                    "Studio is reading the shelves in the background. "
                    "The designs appear here by themselves when the "
                    "check finishes. Nothing has been changed.", 13, DIM))
        if self.png_note:
            rows.append(note(self.png_note, 13, DIM))
        if self.graffiti_note:
            rows.append(note(self.graffiti_note, 13, DIM))
        for slot, label, files, shelf_note in shelves:
            if self.g_jump not in ("All", label):
                continue
            shelf = QWidget(); sb = hbox(shelf, spacing=12)
            sb.setContentsMargins(0, 6, 0, 0)
            tag = QWidget(); tag.setFixedWidth(58)
            tag.setStyleSheet(f"background:{BLACK.name()};")
            tgb = vbox(tag); tgb.addWidget(L(label, 18, W, 900, True,
                                             align=Qt.AlignmentFlag.AlignCenter))
            sb.addWidget(tag, 0, Qt.AlignmentFlag.AlignTop)
            if files:
                # Every design, wrapped to the window: the old first-four
                # shelf silently hid the rest of a shelf.
                per_row = max(2, min(4, (self.width() - 520) // 190))
                col = vbox(spacing=12)
                for i in range(0, len(files), per_row):
                    line = QWidget(); lb = hbox(line, spacing=12)
                    for entry in files[i:i + per_row]:
                        lb.addWidget(self._tile(entry))
                    lb.addStretch(1); col.addWidget(line)
                sb.addLayout(col, 1)
            else:
                empty = panel(PANEL, TBORD); eb = vbox(empty, (10, 7, 10, 7))
                eb.addWidget(L(f"Nothing on the {label} shelf yet. "
                               "Pick this shelf above, then import a PNG.",
                               13, DIM2, wrap=True,
                               align=Qt.AlignmentFlag.AlignCenter))
                sb.addWidget(empty, 1)
            rows.append(shelf)
        if shelves and shelves[0][3]:
            rows.append(note(shelves[0][3] + " Individual PNGs only: no pack "
                             "import or export, and stray files are shown "
                             "with their reason, never hidden or removed."))
        if total == 0 and shelves_ready:
            rows.append(empty_box(
                "No designs yet",
                "Import PNG pictures and choose a shelf for each. Your "
                f"originals are never changed. A design reaches "
                f"{self._tw.the} only once you make it into graffiti "
                f"and put that pack {self._tw.on_low} under Mods."))
        chosen = next((x for _s, _l, e, _n in shelves for x in e
                       if str(x.path) == self.sel_png), None)
        rows.append(section("Make it into graffiti"))
        if chosen is not None and chosen.ok:
            rows.append(note(
                f"{chosen.name} is selected. Make graffiti asks which "
                "stock slot it stands in for and writes the pack on "
                "this PC; the design itself is never changed."))
        elif chosen is not None:
            rows.append(note(
                f"{chosen.name} is selected, but it cannot be made: "
                + chosen.reason + ". Pick a usable design above."))
        else:
            rows.append(note(
                "Select a design above first. Make graffiti asks which "
                "stock slot it stands in for; nothing is made until "
                "you pick one."))
        rows += self._made_pack_rows()
        send = Btn("Make graffiti…", "primary", icon="plus",
                   desc="Turns the selected design into graffiti for a stock "
                        "slot, in a pack on this PC. " + UNTESTED_NOTE,
                   on_click=self._make_graffiti)
        bar = actionbar(Chip(f"{usable} designs · {human_bytes(size)}", "mute"),
                        "Select a design, then make it into graffiti. "
                        f"{self._tw.the_cap} only changes when you put a "
                        "pack on it.",
                        send)
        # Only a design that is on a shelf now and usable can be made:
        # a selection left over from another card or library cannot.
        send.setEnabled(bool(self.layout and chosen is not None
                             and chosen.ok and not self.busy))
        if chosen is not None:
            paras = ["<b>Original:</b> kept exactly as you imported it. "
                     "Studio never edits it.", esc(chosen.reason) + "."]
            if chosen.info:
                paras += [f"<b>File dimensions:</b> {chosen.info.width} × "
                          f"{chosen.info.height}. Not an in-game size.",
                          "<b>Transparency:</b> " + ("alpha channel" if chosen.info.has_alpha_channel
                           else "transparency chunk" if chosen.info.has_transparency_chunk else "none")
                          + ". Pixels are not decoded, so this is presence "
                            "of transparency data, not a proven clear background."]
            paras.append(PREP_LABEL)
            rail = help_rail(chosen.name, paras)
        else:
            rail = help_rail("Graffiti", [
                "<b>Shelves</b> hold your designs on this PC, one per "
                "size they are made at. Your originals are kept exactly "
                "as you imported them; Studio never edits them.",
                "<b>Make graffiti</b> turns the selected design into "
                "the game's graffiti format for a stock slot you pick, "
                "as a pack on this PC. Staging that pack, taking it "
                "off and undoing it all live on <b>Mods</b>.",
                esc(UNTESTED_NOTE)])
        return sub, self._main(rows, bar), rail

    def _made_pack_rows(self):
        """The last Graffiti step: the graffiti packs already made on
        this PC, read-only. It only answers "what have I made";
        staging, taking off and undo live on Mods, so no buttons
        come with the list."""
        rows = [section("Made on this PC")]
        if not self.layout:
            rows.append(note("Choose your folder on Folder, and the "
                             "packs you make appear here and under "
                             "Mods.", 13, DIM))
            return rows
        state, value = self._scan_get("packs")
        if state == "pending":
            rows.append(note("Studio is checking the packs on this "
                             "PC. The list appears here by itself when "
                             "the check finishes.", 13, DIM))
            return rows
        if state == "error":
            rows.append(note("Studio could not list packs: "
                             + str(value), 13, DIM))
            return rows
        marker = "/".join(GRAFFITI_DIR).casefold() + "/"
        made = [p for p in value
                if any(f.rel.replace("\\", "/").casefold().startswith(marker)
                       for f in (p.library_files or p.card_files))]
        if not made:
            rows.append(note("No graffiti packs yet. A pack you make "
                             "appears here, and under Mods, where you "
                             f"put it {self._tw.on_low}.", 13, DIM))
            return rows
        kinds = {"on": "ok", "off": "mute", "changed": "warn",
                 "card_only": "info"}
        for pack in made:
            row = panel(PANEL, TBORD); rb = hbox(row, (12, 8, 12, 8), 10)
            col = vbox(spacing=3)
            col.addWidget(elide(pack.name, 14, W, 800))
            col.addWidget(L(pack_summary(pack), 12, DIM2))
            rb.addLayout(col, 1)
            rb.addWidget(Chip(pack.state_text, kinds.get(pack.state, "warn")))
            rows.append(row)
        rows.append(note(f"Put a pack {self._tw.on_low}, or take it "
                         f"{self._tw.off}, on the Mods tab.", 13, DIM))
        return rows

    def _mods(self):
        """The Mods tab (split from Graffiti, Dec 28): the packs on
        this PC and on the target, putting them on and taking them
        off, and Replace a song. Graffiti packs are made on the
        Graffiti tab."""
        holder = QWidget(); hb = vbox(holder, (22, 10, 22, 0), 0)
        hb.addWidget(banner("y", "Mods are new and untested",
                            UNTESTED_NOTE + " Your originals are never "
                            f"changed, and {self._tw.the} only changes "
                            "behind Review."))
        rail = help_rail("Mods", [
            "<b>Replace a song</b> converts your song to play in place "
            "of a stock song. <b>Character stats</b> changes how each "
            "character moves and what they can take. Both, and graffiti "
            "made on the <b>Graffiti</b> tab, build a pack on this PC.",
            f"<b>Put on card</b> copies a pack to the card's mods "
            "folder behind Review, with backups and undo. <b>Take "
            "off card</b> removes it, and the stock files come back."
            if self._tw.short == "Card" else
            f"<b>Put {self._tw.on_low}</b> copies a pack to "
            f"{self._tw.the}'s mods folder behind Review, with "
            f"backups and undo. <b>Take {self._tw.off}</b> removes "
            "it, and the stock files come back.",
            esc(UNTESTED_NOTE)])
        return [holder], self._main(self._mods_rows()), rail

    def _mods_rows(self):
        """The Mods page rows: packs on this PC and on the target,
        and the packs made here: Replace a song and Character stats. Graffiti packs are
        made on the Graffiti tab. Stock names come from the game
        folder by name only."""
        rows = [section("Mod packs")]
        tools = QWidget(); tb = hbox(tools, spacing=10)
        ff_ok = self._ffmpeg_status().available
        song = Btn("Replace a song…", icon="plus", on_click=self._replace_song,
                   desc="Converts your song to stand in for a stock song."
                   if ff_ok else "Needs FFmpeg. Set up tools first.")
        song.setEnabled(bool(self.layout and not self.busy and ff_ok))
        tb.addWidget(song)
        stats = Btn("Character stats…", icon="pulse",
                    on_click=lambda: self.go("stats"),
                    desc="Speed, cans, stamina, turning and damage, for "
                         "each character, into a pack on this PC.")
        stats.setEnabled(bool(self.layout and not self.busy))
        tb.addWidget(stats)
        if not ff_ok:
            tb.addWidget(Btn("Set up tools", "ghost", icon="search",
                             on_click=lambda: self.go("about_tools"),
                             desc="Open the Tools page, where Studio can "
                                  "download the pinned FFmpeg for you, or "
                                  "you can choose your own copy."))
        tb.addStretch(1)
        rows.append(tools)
        if not ff_ok:
            rows.append(note("Replace a song needs FFmpeg: "
                             + self._ffmpeg_status().detail, 13, DIM))
        if not self.layout:
            rows.append(note("Choose your folder on Folder to make and "
                             "manage mod packs.", 13, DIM))
            return rows
        if self.mods_note:
            rows.append(note(self.mods_note, 13, DIM))
        _pstate, _pvalue = self._scan_get("packs")
        _ostate, _ovalue = self._scan_get("overlaps")
        if _pstate == "pending" or _ostate == "pending":
            rows.append(note("Studio is checking the mod packs "
                             f"{self._tw.on_low}. The list appears here by "
                             "itself when the check finishes.", 13, DIM))
            return rows
        if _pstate == "error" or _ostate == "error":
            rows.append(note("Studio could not list mod packs: "
                             + str(_pvalue if _pstate == "error" else _ovalue),
                             13, DIM))
            return rows
        packs = _pvalue; overlaps = _ovalue
        if not self.layout.mods_dir.is_dir():
            rows.append(note(f"{self._tw.this_cap} has no mods folder yet. "
                             "Start an Encore build with mod support once "
                             "and it makes one; Studio will not create it.",
                             13, DIM))
        if not packs:
            rows.append(empty_box(
                "No mod packs yet",
                "Replace a stock song with your own or change a "
                "character's stats here, or make graffiti from a design "
                "on the Graffiti tab. Packs are built on this PC first."))
        kinds = {"on": "ok", "off": "mute", "changed": "warn", "card_only": "info"}
        for pack in packs:
            row = panel(PANEL, TBORD); rb = hbox(row, (12, 8, 12, 8), 10)
            col = vbox(spacing=3)
            col.addWidget(elide(pack.name, 14, W, 800))
            col.addWidget(L(pack_summary(pack), 12, DIM2))
            for problem in pack.problems[:3]:
                col.addWidget(L(problem, 11.5, DIM2, wrap=True))
            rb.addLayout(col, 1)
            rb.addWidget(Chip(pack.state_text, kinds.get(pack.state, "warn")))
            if pack.library is not None and pack.state != "on":
                put = Btn(f"Put {self._tw.on_low}", on_click=lambda n=pack.name: self._pack_on(n),
                          desc=f"Copies {pack.name} {self._tw.to} behind Review.")
                put.setEnabled(not self.busy)
                rb.addWidget(put)
            if pack.card is not None:
                off = Btn(f"Take {self._tw.off}", "ghost",
                          on_click=lambda n=pack.name: self._pack_off(n),
                          desc=f"Removes {pack.name} {self._tw.from_} behind "
                               "Review, with a backup on this PC.")
                off.setEnabled(not self.busy)
                rb.addWidget(off)
            rows.append(row)
        if overlaps:
            lines = [f"{name}: Encore uses {packs_[-1]}'s copy"
                     for name, packs_ in list(overlaps.items())[:4]]
            more = len(overlaps) - len(lines)
            rows.append(note(f"Packs {self._tw.on_low} that change the same file: "
                             + "; ".join(lines)
                             + (f"; and {more} more" if more > 0 else "")
                             + ". In name order, the later pack wins.", 13, DIM))
        return rows

    def _pack_on(self, name):
        self._plan(lambda: plan_pack_on_card(self.layout, name), "mods")

    def _pack_off(self, name):
        self._plan(lambda: plan_pack_off_card(self.layout, name), "mods")

    def _ask_replace(self, path, what):
        """Ask about replacing an existing pack entry, in words that
        keep the answers apart (audit M5): Yes returns True, Choose
        another returns "another" so the caller can offer a different
        name, slot or pack instead of a silent abort, and Cancel,
        close and Escape return None (a plain cancel)."""
        if not (path.exists() or path.is_symlink()):
            return False
        box = QMessageBox(self)
        box.setWindowTitle("Replace it?")
        box.setText(
            f"{what} is already in that pack on this PC. Replace it? "
            f"{self._tw.the_cap} is not changed until you put the pack "
            "on it.")
        yes = box.addButton("Replace it",
                            QMessageBox.ButtonRole.AcceptRole)
        another = box.addButton("Choose another",
                                QMessageBox.ButtonRole.ActionRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is yes:
            return True
        if clicked is another:
            return "another"
        return None

    def _make_graffiti(self):
        if not self.layout or not self.sel_png or self.busy:
            return
        slots = stock_graffiti(self.layout)
        if not slots:
            self.graffiti_note = NO_GAME_NAMES
            return self.render()
        # label already carries the stem and canvas; a mismatched slot is
        # named here so the refusal is not a surprise after picking it.
        labels = [s.label + ("  (size differs from your game's file)"
                             if s.size_matches is False else "")
                  for s in slots]
        picked, ok = QInputDialog.getItem(
            self, "Make graffiti", "Which stock graffiti should your design "
            "stand in for? (Cancel stops; nothing is made.)", labels, 0, False)
        if not ok:
            self.graffiti_note = ("Make graffiti cancelled. No slot was "
                                  "picked and nothing was made.")
            return self.render()
        slot = slots[labels.index(picked)]
        overwrite = self._ask_replace(graffiti_target(self.layout, slot.stem), slot.stem)
        if overwrite == "another":
            self.graffiti_note = ("Nothing was replaced. Pick a different "
                                  "design or slot and choose Make graffiti "
                                  "again.")
            return self.render()
        if overwrite is None:
            self.graffiti_note = ("Make graffiti cancelled at the replace "
                                  "question. Nothing was made or replaced.")
            return self.render()
        png = Path(self.sel_png)

        def on_ok(result):
            self.done_text = (f"Made {slot.stem} from {png.name} in the pack "
                              f"{result.pack}. " + " ".join(result.notes)
                              + f" It is on this PC only; put the pack "
                                f"{self._tw.on_low} under Mods. "
                              + UNTESTED_NOTE)
            self.done_title = "GRAFFITI MADE"; self.done_undo = False
            self.plan_back = "graffiti"; self.go("done")

        self.plan_back = "graffiti"
        self._start_work(
            "Making your graffiti",
            lambda emit: make_graffiti(self.layout, png, slot, overwrite=overwrite),
            on_ok, "graffiti", ["Design", "Working", "Done"],
            warn_title=self._tw.not_touched_title,
            warn="Studio reads your PNG and writes the graffiti files into a "
                 "pack in your library. Your PNG is never changed.")

    def _replace_song(self):
        if not self.layout or self.busy or not self._ffmpeg_status().available:
            return
        songs = stock_songs(self.layout)
        if not songs:
            self.mods_note = NO_GAME_NAMES
            return self.render()
        # One Studio-owned dialog holds every field (audit M5). Its
        # choices are kept on the window, so a cancel here, however
        # late, does not throw them away: reopening Replace a song in
        # the same session shows them again.
        while True:
            dialog = _ReplaceSongDialog(self, list(songs),
                                        self._replace_choices)
            accepted = dialog.exec()
            self._replace_choices = dialog.choices()
            if not accepted:
                self.mods_note = (
                    "Replace a song cancelled. Nothing was made. Your "
                    "choices stay in the dialog if you open it again "
                    "before closing Studio.")
                return self.render()
            choices = self._replace_choices
            stem = choices["stem"]; picked = choices["picked"]
            play_once = choices["play_once"]
            title = choices["title"]; artist = choices["artist"]
            overwrite = self._ask_replace(
                song_target(self.layout, stem), stem)
            if overwrite == "another":
                continue  # back to the dialog, choices intact
            if overwrite is None:
                self.mods_note = (
                    "Replace a song cancelled at the replace question. "
                    "Nothing was made or replaced. Your choices stay "
                    "in the dialog if you open it again before closing "
                    "Studio.")
                return self.render()
            break
        source = Path(picked)

        def on_ok(result):
            how = "playing once" if play_once else "looping the whole song"
            named = clean_song_name(title)
            label = f"named {named}" if named else "with no name (Encore shows the pack's name)"
            self.done_text = (f"Made {stem} from {source.name}, {how}, "
                              f"{label}, in "
                              f"your song pack on this PC. Put the pack "
                              f"{self._tw.on_low} under Mods. " + UNTESTED_NOTE)
            self.done_title = "SONG READY"; self.done_undo = False
            self.plan_back = "mods"; self.go("done")

        self.plan_back = "mods"
        cancel = threading.Event()
        self._start_work(
            "Converting your song",
            lambda emit: make_song(self.layout, source, stem, overwrite=overwrite,
                                   progress_callback=emit, cancel_event=cancel,
                                   play_once=play_once,
                                   title=title, artist=artist),
            on_ok, "mods", ["Song", "Working", "Done"],
            warn_title=self._tw.not_touched_title,
            warn="Conversion writes a checked scratch file beside the target "
                 "in your library, then keeps it. Your song is never changed.",
            progress_kind="fraction", cancel_event=cancel)

    # --------------------------------------------------- character stats
    def _stats_load(self):
        """Read the characters in a worker: the start of some fifty
        files, off a card. Renders only ever use what it left."""
        if self._stats_for is not self.layout:
            was = self._stats_for
            if was is None or (was.game_dir, was.library_dir) != (
                    self.layout.game_dir, self.layout.library_dir):
                self.stats_edits = {}; self.stats_pick = ""
            self._stats_for = self.layout
            self._stats_again()  # Check again keeps what was typed
        if (self._stats_list is not None or self._stats_error
                or self._stats_thread is not None or self.busy):
            return
        layout, gen = self.layout, self._stats_gen

        def over(result=None, error=""):
            if (self._closing or not _still_alive(self)
                    or gen != self._stats_gen):
                return  # for a folder or a state already gone
            self._stats_thread = None
            self._stats_list = result; self._stats_error = error
            if self.page == "stats":
                self.render()

        self._stats_thread = self._run_job(
            lambda emit: list_characters(layout), over,
            lambda message: over(error=message))

    def _stats_again(self):
        """Forget what was read, not what was typed."""
        self._stats_list = None; self._stats_error = ""
        self._stats_thread = None; self._stats_gen += 1

    def _stats_values(self, who):
        """The typed numbers for a character, checked: (values, problem).
        An emptied field means the game's own number."""
        values, problem = {}, ""
        by_place = {s.at: s for s in STATS}
        for at, text in self.stats_edits.get(who.file, {}).items():
            stat = by_place[at]
            try:
                value = (parse_value(text, stat) if text.strip()
                         else get_stat(who.stock, stat))
                edited_block(who, {at: value})
                values[at] = value
            except Refusal as exc:
                problem = problem or str(exc)
        return values, problem

    def _stats_unsaved(self, who):
        values, problem = self._stats_values(who)
        return bool(problem) or edited_block(who, values) != who.block

    def _stats_pick(self, file):
        self.stats_pick = file; self.render()

    def _stats_scrolled(self, value):
        self._stats_scroll = value

    def _stats_part(self, part):
        self.stats_part = part; self.render()

    def _stats_reset(self, who):
        """Every number here as in the game. Typed, not saved, so it
        can still be dropped with the rest."""
        self.stats_edits[who.file] = {
            s.at: "" for s in STATS
            if not same_shown(get_stat(who.block, s), get_stat(who.stock, s))}
        self.render()

    def _stats_drop(self):
        self.stats_edits = {}; self.render()

    def _stats(self):
        """Character stats: who on the left, their numbers on the right.
        Typing keeps the text; Save writes the pack in the library."""
        sub = [self._stepbar("Back to Mods", "mods",
                             ["Change", "Working", "Done"], 1)]
        if self.layout:
            self._stats_load()
        rail = help_rail("Character stats", [
            "Type a number, or empty the box for the game's own. What you "
            "changed is <b>yellow</b>, with the game's number beside it.",
            "<b>Save to my pack</b> writes a changed copy of the character's "
            "file into <b>My characters</b> on this PC. Your game folder is "
            f"only read. Put the pack {self._tw.on_low} under Mods.",
            "The height of a jump and how long a boost lasts are in the "
            "game's program, the same for everyone, so they aren't here.",
            "The pack holds files from your own game, so keep it for "
            "yourself.",
            esc(STATS_NOTE)])
        if not self.layout:
            return sub, self._main([note("Choose your folder on Folder "
                                         "first.", 13, DIM)]), rail
        if self._stats_error:
            again = Btn("Try again", on_click=lambda: (
                self._stats_again(), self.render()))
            return sub, self._main([empty_box(
                "Studio could not read the characters",
                self._stats_error), again]), rail
        if self._stats_list is None:
            return sub, self._main([
                note("Studio is reading your characters. They appear here "
                     "by themselves.", 13, DIM), busy_bar()]), rail
        people = self._stats_list.characters
        if not people:
            return sub, self._main([empty_box(
                "No characters found", "Studio looks for them in your own "
                "game folder, under Media/Player. Copy your game there, and "
                "if it is a single disc image, start Encore once so it "
                "unpacks it.")]), rail
        who = next((p for p in people if p.file == self.stats_pick), None)
        if who is None:
            who = next((p for p in people if p.name == "Beat"), people[0])
            self.stats_pick = who.file

        names = []
        for i, person in enumerate(people):
            sel = person is who
            row = Row(sel, seed=i, name=person.name, min_h=34,
                      on_click=lambda f=person.file: self._stats_pick(f))
            row.box.addWidget(elide(person.name, 13.5, INK if sel else W,
                                    800 if sel else 600), 1)
            state = ("not saved" if self._stats_unsaved(person)
                     else "changed" if person.changed else "")
            if state:
                row.box.addWidget(L(state, 11.5, INK if sel else DIM2, 600))
                row.setAccessibleDescription(state)
            names.append(row)
        left = self._main(names); left.setMinimumWidth(190)
        left.setMaximumWidth(260)
        # Every pick rebuilds the page; the list stays where it was.
        bar = left.findChild(QScrollArea).verticalScrollBar()
        at = self._stats_scroll

        def put_back(_low, high):
            if high >= at > 0:
                bar.rangeChanged.disconnect(put_back)
                bar.setValue(at)
        bar.rangeChanged.connect(put_back)
        bar.sliderMoved.connect(self._stats_scrolled)
        bar.valueChanged.connect(
            lambda value: value and self._stats_scrolled(value))

        rows = [L(who.name, 19, W, 900, True)]
        chips = QWidget(); cb = hbox(chips, spacing=6)
        for part in ("Main", "Advanced"):
            cb.addWidget(SkewChip(part, part == self.stats_part,
                                  on_click=lambda p=part: self._stats_part(p),
                                  focus_id=f"stats:{part}"))
        cb.addStretch(1)
        cb.addWidget(Btn("All as in the game", "ghost", icon="undo",
                         on_click=lambda: self._stats_reset(who),
                         desc=f"Puts every number of {who.name} back to the "
                              "game's own."))
        rows.append(chips)
        rows += [note(text, 12.5, DIM)
                 for text in self._stats_list.problems[:3]]
        save = Btn("Save to my pack", "primary", "ok",
                   on_click=self._stats_save,
                   desc="Writes the changed characters into My characters "
                        "on this PC.")
        drop = Btn("Drop changes", "ghost", on_click=self._stats_drop,
                   desc="Forgets every number typed and not saved.")
        said = note("", 12.5)

        def settle():
            waiting = [p for p in people if self._stats_unsaved(p)]
            problem = next((f"{p.name}: {t}" for p, t in (
                (p, self._stats_values(p)[1]) for p in waiting) if t), "")
            save.setEnabled(bool(waiting) and not problem and not self.busy)
            drop.setEnabled(bool(waiting) and not self.busy)
            said.setText(problem or (
                "Not saved yet: " + ", ".join(p.name for p in waiting[:4])
                + (f" and {len(waiting) - 4} more" if len(waiting) > 4 else "")
                if waiting else "Nothing to save."))

        for group in (MAIN_GROUPS if self.stats_part == "Main"
                      else ADVANCED_GROUPS):
            rows.append(section(GROUPS[group]))
            rows += [self._stat_row(who, s, settle)
                     for s in STATS if s.group == group]
        settle()
        both = QWidget(); bb = hbox(both, spacing=12)
        bb.addWidget(left, 1)
        bb.addWidget(self._main(rows, actionbar(said, drop, save)), 3)
        return sub, both, rail

    def _stat_row(self, who, stat, settle):
        w = QWidget(); b = hbox(w, (0, 2, 0, 2), 12)
        col = vbox(spacing=1)
        name = L(stat.name, 13.5, W, 600, wrap=True); col.addWidget(name)
        if stat.hint:
            col.addWidget(L(stat.hint, 11.5, DIM2, wrap=True))
        b.addLayout(col, 1)
        typed = self.stats_edits.get(who.file, {}).get(stat.at)
        edit = field(show(get_stat(who.block, stat)) if typed is None else typed,
                     show(get_stat(who.stock, stat)), width=92, mono=True,
                     name=f"{stat.name}, {GROUPS[stat.group]}"
                          + (f", {stat.unit}" if stat.unit else ""))
        edit.setMinimumHeight(30)
        b.addWidget(edit)
        beside = L("", 12, DIM2); beside.setFixedWidth(168)
        beside.setWordWrap(True); b.addWidget(beside)

        def look():
            text = self.stats_edits.get(who.file, {}).get(stat.at)
            stock = get_stat(who.stock, stat)
            problem = ""
            value = get_stat(who.block, stat)
            if text is not None:
                try:
                    value = parse_value(text, stat) if text.strip() else stock
                    edited_block(who, {stat.at: value})
                except Refusal as exc:
                    problem = str(exc)
            differs = bool(problem) or not same_shown(value, stock)
            color = RED if problem else Y1 if differs else W
            name.setStyleSheet(f"color:{color.name()};background:transparent;"
                               "border:0;")
            if problem:
                beside.setText(f"{show(stat.low)} to {show(stat.high)}")
            else:
                beside.setText(", ".join(t for t in (
                    stat.unit, f"game has {show(stock)}" if differs else "")
                    if t))

        def typing(text):
            mine = self.stats_edits.setdefault(who.file, {})
            if text.strip() == show(get_stat(who.block, stat)):
                mine.pop(stat.at, None)   # as it was: not an edit
            else:
                mine[stat.at] = text
            if not mine:
                self.stats_edits.pop(who.file, None)
            look(); settle()

        edit.textEdited.connect(typing)
        look()
        return w

    def _stats_save(self):
        if not self.layout or self.busy or self._stats_list is None:
            return
        edits = {}
        for person in self._stats_list.characters:
            if not self._stats_unsaved(person):
                continue
            values, problem = self._stats_values(person)
            if problem:
                return  # the button is off, and the bar says which
            edits[person.file] = values
        if not edits:
            return
        layout = self.layout

        def on_ok(result):
            self.stats_edits = {}; self._stats_again()
            parts = []
            if result.saved:
                parts.append(f"{', '.join(result.saved)} saved in the pack "
                             f"{result.pack}.")
            if result.restored:
                parts.append(f"{', '.join(result.restored)} back to the "
                             "game's own numbers.")
            self.done_text = (" ".join(parts) + " This is on this PC only; "
                              f"put the pack {self._tw.on_low} under Mods. "
                              + STATS_NOTE)
            self.done_title = "STATS SAVED"; self.done_undo = False
            self.plan_back = "mods"; self.go("done")

        self.plan_back = "mods"
        self._start_work(
            "Saving your characters",
            lambda emit: save_characters(layout, edits, emit=emit),
            on_ok, "stats", ["Change", "Working", "Done"],
            warn_title=self._tw.not_touched_title,
            warn="Studio reads each character's file from your game folder "
                 "and writes a changed copy into the pack in your library. "
                 "Your game folder is never changed.",
            progress_kind="fraction")

    def _import_png(self):
        picked, _ = QFileDialog.getOpenFileNames(
            self, "Choose PNG art", "", "PNG art (*.png)")
        if not picked:
            return
        if not self.layout:
            r = inspect_png(picked[0])
            ignored = len(picked) - 1
            self.png_note = (f"{Path(picked[0]).name}: {r.reason}. Inspected "
                             "only: choose a folder first so Studio knows "
                             "the library a plan may write to. Nothing was copied."
                             + (f" The other {ignored} PNG file"
                                f"{'s were' if ignored != 1 else ' was'} "
                                "not inspected."
                                if ignored > 0 else ""))
            return self.render()
        self._plan(lambda: plan_graffiti_import(self.layout, picked, self.shelf),
                   "graffiti")

    # ----------------------------------------------------------- backups
    def _undo_review(self):
        if not self.layout:
            return self.go("backups")
        self._plan(lambda: plan_undo_last(self.layout), "backups", kind="undo")

    def _save_rows(self):
        status = save_backup_status(self.layout)
        copies = status.get("copies") or []
        rows = [section("Save copies",
                        f"{len(copies)} on this PC" if copies else "before every change")]
        row = QWidget(); b = hbox(row, spacing=12)
        ready = status["state"] == "ready"
        b.addWidget(Chip("Ready" if ready else "No saves yet",
                         "ok" if ready else "mute", "ok" if ready else "info"))
        b.addWidget(L(status["detail"], 13.5, W, wrap=True), 1)
        copy = Btn("Copy my saves now", icon="folder", small=True,
                   focus_id="btn:save-copy", desc=status["detail"],
                   on_click=self._copy_saves_now)
        copy.setEnabled(ready and not self.busy); b.addWidget(copy)
        rows.append(row)
        for c in copies[:8]:
            line = QWidget(); lb_ = hbox(line, spacing=12)
            when = c.created_utc.replace("T", " ").replace("Z", " UTC") or "unknown time"
            lb_.addWidget(L(when, 13, W, 700))
            lb_.addWidget(L((c.reason or "") + f" · {c.files} file{'' if c.files == 1 else 's'} · "
                            f"{human_bytes(c.size)}"
                            + ("" if c.complete else " · record unreadable"),
                            12.5, DIM2, wrap=True), 1)
            show = Btn("Show", "ghost", icon="folder", small=True,
                       on_click=lambda _=False, p=c.path: QDesktopServices.openUrl(
                           QUrl.fromLocalFile(str(p))))
            show.setAccessibleName(f"Show the save copy from {when}")
            lb_.addWidget(show)
            rows.append(line)
        if copies:
            rows.append(note(put_back_steps(self.layout)))
        return rows

    def _copy_saves_now(self):
        if not self.layout or self.busy:
            return

        def on_ok(result):
            if result is None:
                self.done_text = f"There were no saves {self._tw.on_low} to copy."
            else:
                self.done_text = (f"Copied {result.files} save files "
                                  f"({human_bytes(result.size)}) to this PC "
                                  f"and read every one back. They are in "
                                  f"{result.path}.")
            self.done_title = "SAVES COPIED"; self.done_undo = False
            self.plan_back = "backups"; self.go("done")

        self.plan_back = "backups"
        layout = self.layout
        self._start_work("Copying your saves",
                         lambda _emit: copy_saves(layout,
                                                  "Copied on request"),
                         on_ok, "backups", ["Copy", "Done"],
                         warn_title=self._tw.leave_title,
                         warn="Studio reads your saves and writes only to "
                              f"this PC. Nothing {self._tw.on_low} changes.")

    def _where_rows(self, history=None):
        rows = [section("Where things are kept")]
        total = (f" · {human_bytes(history.backups_total_bytes)} of change "
                 "copies" if history is not None else "")
        for name, path, extra in (
                ("Your tracks and designs", self.library_dir, ""),
                ("Studio's change records and copies",
                 self.library_dir / "backups", total),
                ("Recovery evidence copies",
                 self.library_dir / "recovery-evidence", "")):
            w = QWidget(); b = hbox(w, spacing=14); b.setContentsMargins(0, 5, 0, 5)
            lab = L(name, 13.5, W, 600, wrap=True); lab.setFixedWidth(220)
            b.addWidget(lab)
            b.addWidget(L(str(path) + extra, 12.5, DIM, mono=True, wrap=True), 1)
            b.addWidget(Btn("Show", icon="folder", small=True,
                            focus_id=f"btn:show:{name}",
                            on_click=lambda p=path: QDesktopServices.openUrl(
                                QUrl.fromLocalFile(str(nearest_existing(p))))))
            rows.append(w)
        rows.append(note("Records and copies live under the library folder, "
                         "which may itself be synced by other software. "
                         "Studio does not claim they are not synced, and "
                         "nothing here is pruned or deleted for you."))
        return rows

    _RECOVERY_WORDS = {
        "damaged_journal": "A change record is damaged",
        "wrong_card": "A change is waiting for its card",
        "read_error": "Some files could not be read",
        "contradictory": "Some files are not what Studio expected",
        "all_old": "A change stopped before anything changed",
        "all_new": "A change stopped after every file changed",
        "part_done": "A change stopped partway"}

    def _recovery_table(self, item):
        now = {"before": "as it was", "after": "already changed",
               "absent_replace": "missing part way",
               "absent": "absent", "other": "a different file",
               "read_error": "could not be read"}
        copy = {"good": "checked", "bad": "changed", "absent": "gone",
                "other": "not a plain file", "read_error": "could not be read",
                "not_applicable": "not needed"}
        return self._table([("What Studio observed, by hash", [
            ("·", C1 if r["state"] in ("before", "after") else RED,
             r["target"],
             f"The change would {r['kind']} it. Now: "
             f"{now.get(r['state'], r['state'])}. Staged copy: "
             f"{copy.get(r['staged'], r['staged'])}. PC copy: "
             f"{copy.get(r['backup'], r['backup'])}.", "-")
            for r in item.get("operations", [])])])

    def _stopped_rows(self, stopped, options_by_id=None):
        rows = [section("Stopped changes", "nothing automatic")]
        if not stopped:
            rows.append(note("None found. A missing or damaged library can "
                             "still hide a record, so this is what Studio "
                             "can see, not a promise."))
            return rows
        for item in stopped:
            title = self._RECOVERY_WORDS.get(item.get("state"),
                                             "A change needs a look")
            if item.get("state") == "wrong_card" and self._tw.short == "Install":
                title = "A change is waiting for its folder"
            rows.append(banner(
                "red", title,
                f"{item.get('detail', '')} {self._tw.short} changes are "
                "paused until this is sorted. Studio decided this by "
                "reading each file, not by trusting its own notes, and "
                "it has changed nothing on its own."))
            if item.get("operations"):
                rows.append(self._recovery_table(item))
            txid = item.get("id") or ""
            if not txid:
                rows.append(note(
                    "This problem names no single record (the journal "
                    "index or folder itself), so there is no one journal "
                    "to copy as evidence from this screen. Nothing will "
                    f"be written until a person looks at the PC library "
                    f"and {self._tw.the}."))
                continue
            # The options come from the per-layout snapshot, computed
            # in the dispatcher job (Phase 7, row 578): a render never
            # rehashes a stopped change's targets on this thread.
            options = (options_by_id or {}).get(txid)
            if options is None:
                rows.append(banner(
                    "red", "No choice can be offered",
                    "The recovery choices for this record were not part "
                    "of the last check. Press Check again on the Folder "
                    "tab, then come back."))
                continue
            if isinstance(options, tuple):
                rows.append(banner("red", "No choice can be offered",
                                   options[1]))
                continue
            choices = QWidget(); cb = hbox(choices, spacing=12)
            for action, label, body in (
                    ("finish", "Finish the change…",
                     "Only where every file is exactly before, exactly "
                     "after, or a proven part-way replace, with the copies "
                     "it needs checked."),
                    ("rollback", "Put it back how it was…",
                     "The same proof in the other direction. A file the "
                     "change added keeps a PC safety copy first.")):
                col = QWidget(); vb = vbox(col, spacing=6)
                vb.addWidget(L(body, 12.5, DIM, wrap=True))
                if options[action]["available"]:
                    vb.addWidget(Btn(
                        label, icon="arrow" if action == "finish" else "undo",
                        small=True, focus_id=f"btn:recovery:{action}:{txid}",
                        desc="Opens a confirmation first. Every check is "
                             "repeated under the writer lock.",
                        on_click=lambda a=action, t=txid:
                            self._open_recovery(t, a)),
                        0, Qt.AlignmentFlag.AlignLeft)
                else:
                    vb.addWidget(Chip("Not offered", "warn"))
                    for text in options[action]["refusals"]:
                        vb.addWidget(L(text, 12.5, RED, wrap=True))
                cb.addWidget(col, 1)
            rows.append(choices)
            if options["evidence_copy"]["available"]:
                rows.append(Btn(
                    "Copy the record as evidence", icon="copy", small=True,
                    focus_id=f"btn:evidence:{txid}",
                    desc="A hash-checked copy of the journal and its "
                         "assessment in a new PC folder. The original, "
                         f"{self._tw.the} and the library are untouched, "
                         "and nothing is set aside or deleted.",
                    on_click=lambda t=txid: self._copy_evidence(t)))
            set_aside = options.get("set_aside") or {}
            if set_aside.get("available"):
                rows.append(Btn(
                    "Set this record aside…", icon="copy", small=True,
                    focus_id=f"btn:set-aside:{txid}",
                    desc="Only for a record Studio can prove never "
                         "started: its journal was never created, or "
                         "holds only its first line, and nothing was "
                         "staged or backed up. The record's own "
                         "bookkeeping moves into a set-aside folder "
                         "on this PC, with a note; no target file, "
                         "save or other record changes.",
                    on_click=lambda t=txid: self._set_aside(t)))
            rows.append(note("The only set-aside is the one above, for a "
                             "record that never started; it moves no "
                             "originals. There is no pruning, and no "
                             "automatic finish or rollback. If a recovery "
                             "stops part way it can resume in the same "
                             "direction, never switch."))
        return rows

    def _backups(self):
        sub = [self._jump(["Changes", "Save copies", "Where things are kept"],
                          self.b_jump,
                          lambda i: (setattr(self, "b_jump", i), self.render()))]
        rail = help_rail("Undo", [
            "Undo puts back the files your latest finished change touched, "
            "after a Review of its own. It never touches your saves.",
            "Undo works on the PC that made the change, with the same "
            "card in." if self._tw.short == "Card" else
            "Undo works on the PC that made the change, with the same "
            "folder chosen.",
            "<b>Can't undo</b> appears when a copy Studio needs is gone or "
            f"changed, a record is damaged or unfinished, or {self._tw.the} "
            "changed since. The row says which."])
        if not self.layout:
            rows = [section("Changes"),
                    empty_box("No folder chosen",
                              "There is no change record to look at yet. "
                              "Choose your SD card, install folder or "
                              "Encore folder on the Folder tab first; "
                              "reading it changes nothing.")]
            rows += self._save_rows() + self._where_rows()
            return sub, self._main(rows), rail
        # History, the stopped-change assessment and the recovery
        # options all come from the per-layout snapshot's 'history'
        # scan, computed in the dispatcher job (Phase 7, row 578):
        # this page used to hash every PC backup and rehash every
        # stopped target again on every redraw, on the GUI thread.
        hstate, hvalue = self._scan_get("history")
        history = hvalue["history"] if hstate == "ready" else None
        if self.b_jump == "Save copies":
            return sub, self._main(self._save_rows()), rail
        if self.b_jump == "Where things are kept":
            return sub, self._main(self._where_rows(history)), rail
        rows = [section("Changes", "newest first")]
        if hstate == "pending":
            rows = [section("Changes"),
                    empty_box(self._tw.checking,
                              "The change history is being read in the "
                              "background, so the window stays responsive. "
                              "It appears here by itself when the check "
                              "finishes. Nothing has been changed.")]
            return sub, self._main(rows + self._save_rows()
                                   + self._where_rows()), rail
        if hstate == "error":
            # The detail view surfaces the snapshot's own error
            # (row 501): a failed check never reads as empty lists.
            self.error = hvalue
            rows.append(banner(
                "red", f"Studio could not check {self._tw.records}",
                "The change history could not be read: " + str(hvalue)
                + ". Nothing was changed. Press Check again on the "
                  "Folder tab to retry."))
            return sub, self._main(rows + self._save_rows()
                                   + self._where_rows()), rail
        for problem in history.problems:
            rows.append(banner("red", "Studio's change journal cannot be trusted",
                               problem + ". Nothing is undoable, and a "
                               "damaged history never reads as a clean one."))
        if self.sel_change not in [e.id for e in history.entries]:
            self.sel_change = history.entries[0].id if history.entries else None
        if not history.entries:
            rows.append(empty_box(
                "No changes yet",
                "Studio has no recorded change for this library. Your first "
                "reviewed change will appear here with its exact files, its "
                "copies and whether it can be undone."))
        for entry in history.entries:
            sel = entry.id == self.sel_change
            row = Row(sel=sel, seed=12, min_h=48,
                      on_click=lambda i=entry.id:
                          (setattr(self, "sel_change", i), self.render()),
                      name=entry.description,
                      desc=(entry.not_undoable_reason or "Undoable now."))
            row.setProperty("focus_id", f"row:change:{entry.id}")
            when = L(when_text(entry.created_utc), 12.5,
                     INK if sel else DIM2, 600 if sel else 500, wrap=True)
            when.setFixedWidth(118); row.box.addWidget(when)
            col = vbox(spacing=1)
            col.addWidget(L(entry.description, 14, INK if sel else W, 700,
                            wrap=True))
            col.addWidget(L(((f"{self._tw.short} and this PC"
                              if entry.touches_card
                              else "This PC only"))
                            + f" · record {entry.id} · journal {entry.state}"
                            + (f" · {human_bytes(entry.backup_bytes)} of copies"
                               if entry.backups else ""),
                            12, SEL_SUB if sel else DIM2, wrap=True))
            row.box.addLayout(col, 1)
            if not entry.closed:
                chip = Chip("Unfinished", "bad")
            elif entry.outcome == "rolled_back":
                chip = Chip("Put back", "mute", "undo")
            elif entry.kind == "undo":
                chip = Chip("Undo", "mute", "undo")
            elif entry.undone_by:
                chip = Chip("Undone", "mute", "undo")
            elif entry.undoable or entry.not_undoable_reason.startswith("Undo newer"):
                chip = Chip("Done", "ok")
            else:
                chip = Chip("Can't undo", "warn")
            row.box.addWidget(chip)
            if entry.undoable:
                row.box.addWidget(Btn("Undo…", icon="undo", small=True,
                                      focus_id=f"btn:undo:{entry.id}",
                                      desc="The exact undo Review, file by "
                                           "file. Nothing is written until "
                                           "you press the yellow button.",
                                      on_click=self._undo_review))
            else:
                why = L(entry.not_undoable_reason, 12,
                        INK if sel else DIM2, wrap=True)
                why.setFixedWidth(190); row.box.addWidget(why)
            rows.append(row)
        rows += self._stopped_rows(hvalue["stopped"], hvalue["options"])
        rows.append(section("Change copies on this PC",
                            f"{human_bytes(history.backups_total_bytes)} in all"))
        if not history.backups:
            rows.append(note("No per-change copies yet. A copy is made before "
                             "Studio replaces or removes a file; additions "
                             "need none. This is not a full restore point."))
        else:
            words = {"present": ("✓", C1, "Present and hash-checked"),
                     "missing": ("−", RED, "Missing"),
                     "changed": ("~", Y1, "Changed since Studio wrote it"),
                     "orphan": ("·", DIM, "On disk, named by no valid record"),
                     "symlink": ("×", RED, "A link, never read through")}
            rows.append(self._table([("Copies", [
                (words.get(b.state, ("·", DIM, b.state))[0],
                 words.get(b.state, ("·", DIM, b.state))[1], b.display,
                 words.get(b.state, ("·", DIM, b.state))[2]
                 + (f" · record {b.transaction_id}" if b.transaction_id else "")
                 + ("" if b.expected_size is None
                    else f" · expected {human_bytes(b.expected_size)}"),
                 human_bytes(b.size)) for b in history.backups])]))
            rows.append(note("PC copies only are hashed here. Missing, changed, "
                             "orphan and link copies are named, never hidden, "
                             "repaired or deleted."))
        rows += self._save_rows() + self._where_rows(history)
        chosen = next((e for e in history.entries
                       if e.id == self.sel_change), None)
        if chosen is not None:
            rail = help_rail("This change", [
                esc(chosen.description),
                f"<b>Record</b> {esc(chosen.id)} · {esc(when_text(chosen.created_utc))} "
                f"· journal {esc(chosen.state)}"
                + (f" · undoes {esc(chosen.undoes)}" if chosen.undoes else "")
                + (f" · undone by {esc(chosen.undone_by)}"
                   if chosen.undone_by else ""),
                "<b>Exact files:</b> "
                + esc("; ".join(chosen.files) or "none recorded"),
                esc(chosen.not_undoable_reason
                    or "Undoable now, after its own Review."),
                "Conversion is not journalled, so it never appears here. "
                "Undo never touches your saves."])
        return sub, self._main(rows), rail

    def _open_recovery(self, txid, action):
        self.recovery_id, self.recovery_action = txid, action
        self.go("recovery")

    def _recovery(self):
        sub = [self._stepbar("Back to Backups", "backups",
                             ["Choose", "Review", "Working", "Done"], 2)]
        rail = help_rail("What hasn't changed", [
            "Your saves, and every file the stopped change did not name.",
            "Studio decided what is here by reading each file, not by "
            "trusting its own notes. If anything did not match what it "
            "expected, it would not offer this button.",
            "The recovery is recorded in the same journal. A stop part way "
            "can resume in the same direction and never switch."])
        # The assessment and the options come from the per-layout
        # snapshot's 'history' scan (Phase 7, row 578), never from a
        # rehash on this thread; the snapshot's own error is what
        # this detail view surfaces (row 501).
        item, options = None, None
        if self.layout:
            hstate, hvalue = self._scan_get("history")
            if hstate == "pending":
                return sub, self._main([empty_box(
                    self._tw.checking,
                    "The stopped changes are being read in the "
                    "background. This page appears by itself when the "
                    "check finishes. Nothing has been written.")], actionbar(
                    Btn("Back", icon="undo",
                        on_click=lambda: self.go("backups")))), rail
            if hstate == "error":
                self.error = hvalue
                return sub, self._main([empty_box(
                    f"Studio could not check {self._tw.records}",
                    "The stopped changes could not be read: "
                    + str(hvalue) + ". Nothing was written. Go back to "
                    "Backups and look at what Studio can see now.")],
                    actionbar(Btn("Back", icon="undo",
                                  on_click=lambda: self.go("backups")))), rail
            item = next((i for i in hvalue["stopped"]
                         if i.get("id") == self.recovery_id), None)
            options = hvalue["options"].get(self.recovery_id)
        if item is None:
            return sub, self._main([empty_box(
                "That stopped change is not here any more",
                "Nothing was written. Go back to Backups and look at what "
                "Studio can see now.")], actionbar(
                Btn("Back", icon="undo",
                    on_click=lambda: self.go("backups")))), rail
        if not isinstance(options, dict):
            # Same protection as before (audit M10): a failure here
            # is a page in words, not an escape from the page builder.
            detail = (options[1] if isinstance(options, tuple)
                      else "the choices were not part of the last check")
            return sub, self._main([empty_box(
                "Studio could not work out the choices for that change",
                "The options could not be read: " + detail
                + ". Nothing was written. Go back to Backups and look "
                  "at what Studio can see now.")], actionbar(
                Btn("Back", icon="undo",
                    on_click=lambda: self.go("backups")))), rail
        choice = options[self.recovery_action]
        finish = self.recovery_action == "finish"
        rows = [L("<b>Nothing has been written yet.</b> "
                  + ("Finish the stopped change." if finish
                     else "Put it back how it was.")
                  + " This is the core assessment, not a separate plan: "
                    "every check is repeated under the writer lock, with "
                    "the card fingerprint, before any write."
                    if self._tw.short == "Card" else
                    "every check is repeated under the writer lock, with "
                    "the folder fingerprint, before any write.",
                  14.5, W, wrap=True),
                banner("y", self._RECOVERY_WORDS.get(item.get("state"),
                                                     "A change needs a look"),
                       item.get("detail", ""))]
        rows[0].setTextFormat(Qt.TextFormat.RichText)
        if item.get("operations"):
            rows.append(self._recovery_table(item))
        for text in choice["refusals"]:
            rows.append(banner("red", "This choice is refused", text))
        rows.append(note("Adds never clobber, a replace or remove is rehashed "
                         "just before it changes, and saves are never targets. "
                         "No step counts are reported for recovery, and there "
                         "is no cancel."))
        primary = Btn("Finish the change" if finish else "Put it back how it was",
                      "primary", "arrow" if finish else "undo",
                      focus_id="btn:apply-recovery",
                      on_click=self._do_recovery)
        primary.setEnabled(choice["available"])
        return sub, self._main(rows, actionbar(
            Btn("Back", icon="undo", on_click=lambda: self.go("backups")),
            "Your choice only. Studio never does this on its own.",
            primary)), rail

    def _do_recovery(self):
        layout, txid, action = self.layout, self.recovery_id, self.recovery_action

        def on_ok(result):
            self.done_text = (result.description + ". Files: "
                              + ", ".join(result.files) + ".")
            self.done_title = "WRITTEN"
            self.done_undo = action == "finish"
            self.plan_back = "backups"; self.go("done")

        self.plan_back = "backups"
        self._start_work("Finishing the change" if action == "finish"
                         else "Putting it back how it was",
                         lambda _emit: apply_recovery(layout, txid, action),
                         on_ok, "backups",
                         ["Choose", "Review", "Working", "Done"])

    def _copy_evidence(self, txid):
        layout = self.layout

        def on_ok(dest):
            self.done_text = (f"Evidence copied to {dest}. The original "
                              f"record, {self._tw.the} and the library were "
                              "not changed, and nothing was set aside or "
                              "deleted.")
            self.done_title = "COPIED"; self.done_undo = False
            self.plan_back = "backups"; self.go("done")

        self.plan_back = "backups"
        self._start_work("Copying the record",
                         lambda _emit: copy_recovery_evidence(layout, txid),
                         on_ok, "backups",
                         ["Choose", "Review", "Working", "Done"],
                         warn_title=self._tw.not_touched_title,
                         warn="Only the journal bytes and their assessment "
                              "are copied, into a new folder on this PC.")

    def _set_aside(self, txid):
        layout = self.layout

        def on_ok(dest):
            self.done_text = (f"The record was set aside to {dest}. It "
                              "named a change that never started, so no "
                              f"target file, save or other record changed, "
                              "and Studio can write again. The set-aside "
                              "folder stays on this PC; nothing was "
                              "deleted.")
            self.done_title = "SET ASIDE"; self.done_undo = False
            self.plan_back = "backups"; self.go("done")

        self.plan_back = "backups"
        self._start_work("Setting the record aside",
                         lambda _emit: set_aside_orphaned_journal(
                             layout, txid),
                         on_ok, "backups",
                         ["Choose", "Review", "Working", "Done"],
                         warn_title=self._tw.not_touched_title,
                         warn="Only the record's own bookkeeping moves, "
                              "into a set-aside folder on this PC, after "
                              "Studio proves the change never started.")


    # ------------------------------------------------------------- about
    def _about_sub(self, current):
        sub_w = QWidget(); sb = hbox(sub_w, (22, 10, 22, 0), 8)
        ic = QLabel(); ic.setPixmap(icon_pm("undo", C1, 15))
        ic.setStyleSheet("background:transparent;")
        back = Btn("Back", "ghost", on_click=lambda: self.go(self._about_return))
        back.setFixedHeight(26)
        sb.addWidget(ic); sb.addWidget(back)
        sb.addWidget(L("ABOUT & HELP", 14, W, 900, True, ls=.08)); sb.addStretch(1)
        pages = {"About": "about", "Tools": "about_tools",
                 "Windows warning": "about_windows",
                 "Troubleshooting": "about_troubleshooting"}
        return [sub_w, self._jump(list(pages), current,
                                  lambda i: self.go(pages[i]))]

    def _about(self):
        banner_lab = ScaledSvg(ASSETS / "encore-banner.svg", 620, 171)
        left = QWidget(); lb = vbox(left, spacing=7)
        lb.addWidget(section("What Studio doesn't do"))
        for text in ("Start the game, or change Encore's program",
                     "Write to your saves or options",
                     "Download, supply or change game files",
                     "Need an account, phone home, or send anything "
                     "from your PC (the only download in Studio is the "
                     "two free tools, when you ask for them)",
                     "Show loose-file mods as working",
                     "Put saves back for you, or change presets or loudness",
                     "Update itself, or update Encore for you"):
            lb.addWidget(L("•  " + text, 13.5, W, wrap=True))
        lb.addWidget(section("Made for"))
        lb.addWidget(L("JSRF Encore on a Switch SD card. Unofficial, made by "
                       "fans, not affiliated with SEGA. Studio contains no "
                       "game data, and players supply their own game and "
                       "their own music. ADX is a CRI Middleware format and "
                       "mark; Studio writes ADX-format files for "
                       "compatibility, ships no CRI code or binaries, and "
                       "implies no endorsement or affiliation.",
                       13.5, W, wrap=True))
        lb.addWidget(section("Updating Encore"))
        lb.addWidget(L(MANUAL_UPDATE_ABOUT_TEXT, 13.5, W, wrap=True))
        lb.addWidget(section("Updating Studio"))
        lb.addWidget(L("Studio does not check for updates and has no "
                       "updater. The only download in Studio is the two "
                       "free tools in Settings > Tools, fetched only when "
                       "you press the button. A newer Studio is a new "
                       "folder you extract yourself, from the official "
                       "release page, after the hash check under Windows "
                       "warning. Your library lives separately under "
                       "Documents, so replacing the app folder is not a "
                       "way to lose your tracks, designs or change "
                       "records.", 13.5, W, wrap=True))
        lb.addWidget(section("Taking the card out"))
        lb.addWidget(L("Studio cannot eject your card, and it will not claim "
                       "a removal was safe, because it has no way to check. "
                       "When a change is finished, use Safely Remove "
                       "Hardware in Windows and wait for Windows to say the "
                       "card can come out. If Windows says the card is still "
                       "in use, close anything showing its files and try "
                       "again. Written and read back is not proof of what is "
                       "on the flash: card readers can hold on to data, and "
                       "there is no checked-on-the-card tier in this "
                       "version.", 13.5, W, wrap=True))
        lb.addStretch(1)
        entries = self._entries() if self.layout else []
        count = sum(1 for e in entries if e.active_path is not None
                    and is_listable_adx(e.active_path))
        if self.layout:
            known, items = self._recovery_state()
            stopped_text = (f"Stopped changes: {len(items)}" if known
                            else "Stopped changes: could not check "
                                 + self._tw.records)
        else:
            stopped_text = "Stopped changes: 0"
        tracks_state = self._scan_get("tracks")[0] if self.layout else "ready"
        if tracks_state == "ready":
            tracks_line = (f"Tracks on card: {count} of {MAX_ACTIVE_TRACKS} "
                           f"· library entries: {len(entries)}"
                           if self._tw.short == "Card" else
                           f"Tracks in install: {count} of "
                           f"{MAX_ACTIVE_TRACKS} · library entries: "
                           f"{len(entries)}")
        elif tracks_state == "pending":
            tracks_line = ("Tracks on card: not checked yet"
                           if self._tw.short == "Card" else
                           "Tracks in install: not checked yet")
        else:
            tracks_line = ("Tracks on card: could not check"
                           if self._tw.short == "Card" else
                           "Tracks in install: could not check")
        help_text = "\n".join([
            f"Encore Studio {__version__} · {sys.platform}",
            ("Card: " if self._tw.short == "Card" or not self.layout
             else "Install folder: ")
            + ("chosen" if self.layout else "none chosen"),
            tracks_line,
            stopped_text,
            f"Fonts: {FONT_VERDICT}",
            f"High contrast: {HC_VERDICT}"])
        right = QWidget(); rb = vbox(right, spacing=7)
        rb.addWidget(section("Text for asking for help"))
        mono = panel(WELL, TBORD); mb = vbox(mono, (14, 12, 14, 12))
        mb.addWidget(L(help_text, 12, DIM, mono=True, wrap=True))
        rb.addWidget(mono)
        pair = QWidget(); pb = hbox(pair, spacing=12)
        pb.addWidget(Btn("Copy this text", icon="copy",
                         on_click=lambda: QApplication.clipboard().setText(help_text)))
        pb.addWidget(note("No names, paths or file names from your PC. "
                          "Read it before you share it."), 1)
        rb.addWidget(pair)
        rb.addWidget(section("Credits and licences"))
        for text in (
                "Design: Claude's Encore Studio boards, and the Encore "
                "Graffiti and B-side/Deck design direction Studio follows "
                "rather than redraws. Ideas from Duet, including the meter "
                "and label-strip ideas.",
                "Encore Studio · GPL-3.0-only",
                "JSRF Encore icon and banner artwork · GPL-3.0, from the "
                "Encore project",
                "Qt for Python (PySide6) and Qt · LGPL; the exact versions, "
                "components and licence texts belong in the release notices, "
                "pinned from the real folder that ships",
                "Python · PSF licence",
                "FFmpeg · audio decode and resampling. Studio bundles "
                "no FFmpeg: it uses one on this PC (on PATH or a file "
                "you pick), or the pinned copy it can download for you "
                "into its own tools folder when you ask in Settings > "
                "Tools. Studio is not an FFmpeg product.",
                "vgmstream-cli · reads looped tracks back so Studio can "
                "check the loop points it wrote. Supplied the same "
                "ways as FFmpeg; never bundled.",
                "Looping ADX: Studio writes the loop points itself, in its "
                "own code, on top of FFmpeg's ADX audio. No VGAudio, radx "
                "or CRI SDK tools are used or included.",
                "Character stats · ported from JSRF Blackbook by Miggas, "
                "MIT. The licence text is in the licences folder.",
                "Inter and Sedgwick Ave Display · OFL-1.1, bundled with "
                "their licence texts. The app downloads no fonts."):
            rb.addWidget(L(text, 13, W, wrap=True))
        rb.addStretch(1)
        cols = QWidget(); cb = hbox(cols, spacing=14)
        cb.addWidget(left, 1); cb.addWidget(right, 1)
        return self._about_sub("About"), self._main([banner_lab, cols]), None

    def _about_windows(self):
        """SmartScreen walkthrough, from docs/PACKAGING.md. Hash first,
        protection never turned off, no step Studio cannot stand behind."""
        command = ('Get-FileHash -LiteralPath ".\\THE-DOWNLOADED-FILE.zip" '
                   "-Algorithm SHA256")
        rows = [banner(
            "red", "Never turn protection off for Studio",
            "Never disable SmartScreen. Never disable antivirus. Never add "
            "a security exclusion for Encore Studio. No step here asks for "
            "any of that, and any copy of these instructions that does is "
            "not ours.")]
        left = QWidget(); lb = vbox(left, spacing=7)
        lb.addWidget(section("First, check the download"))
        lb.addWidget(L("Studio v1 is unsigned, so Windows cannot vouch for "
                       "who made it. The SHA-256 hash published beside the "
                       "download is how you check the zip on your PC is byte "
                       "for byte the zip that was published. It proves the "
                       "file matches that hash; by itself it does not prove "
                       "a file is safe, and it is only as trustworthy as the "
                       "page the hash came from.", 13.5, W, wrap=True))
        for i, text in enumerate((
                "Download the zip only from the official release page. Not "
                "a mirror, a re-upload, a chat message or a video "
                "description.",
                "On that same page, find the SHA-256 beside the download "
                "and keep it in view. A hash only inside the zip proves "
                "nothing.",
                "Open PowerShell and run the command below, replacing the "
                "file name with the exact name of your zip and the path "
                "with where it actually is.",
                "Compare the Hash PowerShell prints with the published "
                "SHA-256. Every character must match; upper or lower case "
                "does not matter. One different character is a different "
                "file.",
                "If it does not match, or the zip came from anywhere else, "
                "stop. Do not extract it and do not run it. Get a fresh "
                "copy from the official page and check that one. If a fresh "
                "official copy still does not match, report the file name, "
                "the hash PowerShell printed and where it came from, and "
                "wait."), 1):
            lb.addWidget(card_box(f"{i} · Hash check", text))
        mono = panel(WELL, TBORD); mb = vbox(mono, (14, 12, 14, 12), 8)
        mb.addWidget(L(command, 12, DIM, mono=True, wrap=True))
        mb.addWidget(Btn("Copy this command", icon="copy", small=True,
                         on_click=lambda: QApplication.clipboard().setText(command)),
                     0, Qt.AlignmentFlag.AlignLeft)
        lb.addWidget(mono)
        lb.addStretch(1)
        right = QWidget(); rb = vbox(right, spacing=7)
        rb.addWidget(section("Then, the blue Windows screen"))
        rb.addWidget(L("Because v1 is unsigned, Windows SmartScreen will "
                       "likely show a blue \"Windows protected your PC\" "
                       "screen the first time Studio runs. It means Windows "
                       "does not recognise the publisher. That is expected "
                       "for an unsigned tool, and it is exactly what a "
                       "tampered copy would show, which is why the hash "
                       "check comes first and is not optional.",
                       13.5, W, wrap=True))
        rb.addWidget(card_box(
            "Only go past it when both are true",
            "The zip came from the official release page, and the SHA-256 "
            "check matched the published hash exactly."))
        for i, text in enumerate((
                "On the \"Windows protected your PC\" screen, choose "
                "\"More info\".",
                "Check the app name shown is the Encore Studio executable "
                "from the folder you just extracted. If it names something "
                "else, stop.",
                "Choose \"Run anyway\"."), 1):
            rb.addWidget(card_box(f"{i} · SmartScreen", text))
        rb.addWidget(L("Button wording can vary a little between Windows "
                       "versions. If there is no \"Run anyway\", if antivirus "
                       "quarantines the file, or if anything names a specific "
                       "threat rather than an unrecognised publisher, stop "
                       "there. Do not turn protection off to get past it. "
                       "Report the file name, the SHA-256 PowerShell printed, "
                       "the official release it came from and the exact "
                       "warning text, and wait. A false positive is ours to "
                       "sort out with the scanner vendor, not yours to work "
                       "around.", 13.5, W, wrap=True))
        rb.addWidget(section("Two hashes, two jobs"))
        rb.addWidget(L("The Studio zip hash says the download matches the "
                       "published file. Encore's package list on the Folder "
                       "tab says files in a folder match the package they "
                       "came in. "
                       "Neither does the other's job, and neither is "
                       "\"verified safe\".", 13.5, W, wrap=True))
        rb.addStretch(1)
        cols = QWidget(); cb = hbox(cols, spacing=14)
        cb.addWidget(left, 1); cb.addWidget(right, 1)
        rows.append(cols)
        return (self._about_sub("Windows warning"), self._main(rows), None)

    def _about_troubleshooting(self):
        qa = [
            ("Studio refused my folder",
             "Studio works with an existing Encore folder only: the SD card "
             "itself, its switch folder, switch/jsrf-encore, or an Encore "
             "install folder on this PC. There is no "
             "fresh install, and Studio will not create the Encore folder, "
             "the app or your game to get around a refusal. A missing "
             "custom_tracks folder inside a real Encore folder is the one "
             "repair it offers, behind Review."),
            ("A file says Unknown. Is it broken?",
             "Not on that evidence. Unknown means a file does not match the "
             "package list Studio can see, which can just be a newer or "
             "older Encore. Studio does not call it corrupt or unsafe, it "
             "never hashes your game, and without a package list it shows "
             "no version."),
            ("FFmpeg not found",
             "Converting uses an FFmpeg on this PC: on PATH, a file you "
             "pick, or the pinned copy Studio can download for you in "
             "Settings > Tools when you press the button there. Without "
             "it, converting is refused and nothing is written. "
             "Importing a finished ADX still works."),
            ("My song plays once, then silence",
             "It was converted with Play once, which is the default. "
             "Convert it again and choose Loop the song if you want it "
             "to loop. Tracks shows Loops or Plays once for every file "
             "that checks out. The next track does not "
             "start on its own. " + LOOP_UNTESTED_NOTE),
            ("Can I play several songs back to back?",
             JOINED_TRACKS_GATED),
            ("Where are loudness and presets?",
             "Loudness control, presets, putting saves back for you, "
             "importing other people's mod packs and a holding folder are out of this "
             "version, rather than half-built. Save copies are made "
             "before every change; Backups says how to put one back."),
            ("How many tracks fit?",
             f"Only valid, listable ADX counts toward Encore's "
             f"{MAX_ACTIVE_TRACKS}; non-ADX and invalid ADX files take no "
             "slot. Past that many, the survivors follow arbitrary FAT "
             "directory order, not the alphabetically first ones, so "
             "Studio cannot promise which tracks the game will list. "
             "Names are limited to 95 bytes including .adx."),
            ("Changed on card, or not from this PC",
             "The card is the truth and the library is a claim about it. If "
             "both copies differ, Studio shows the drift and refuses "
             "rather than silently overwriting either side. A second "
             "computer without your library sees card tracks as not from "
             "this PC."),
            ("Undo refused",
             "Undo covers the files your latest finished change touched, "
             "on the PC that made it, with the same card in. It refuses in "
             "words when a copy it needs is gone or mismatched, a record is "
             "damaged, space is short, or the card changed since. Per-change "
             "copies are not a full restore point, and undo never touches "
             "your saves."),
            ("A stopped or damaged record",
             "Studio stops and shows what it observed, by hash. It never "
             "finishes or rolls back on its own: Backups offers finish or "
             "put-it-back only where every file proves the exact state, an "
             "evidence copy where the core can name the record, and the "
             "refusal in words otherwise. There is no set-aside that moves "
             "originals. Writes stay blocked rather than guessing."),
            ("Why does Review need so much space?",
             "New files are written beside the old ones, checked, and only "
             "then swapped in, so a volume briefly needs room for both. "
             "Card and PC space are checked separately, at the plan and "
             "again the moment you press the yellow button."),
            ("How do I get my graffiti or songs into the game?",
             "Graffiti makes a pack on this PC from a shelf PNG, for a "
             "stock slot. Mods makes a song pack the same way, your song "
             "in place of a stock song, and stages every pack: Put on "
             "card copies the pack to the card's mods folder behind Review, "
             "with backups and undo, and Take off card removes it. "
             + UNTESTED_NOTE + " Studio lists stock names from your game "
             "folder by name only."),
            ("How do I change a character's stats?",
             "Character stats, on Mods, reads each character's file in your "
             "own game folder and writes a changed copy into the pack My "
             "characters on this PC. Your game folder is never written. Put "
             "the pack on like any other. To go back, press All as in the "
             "game, save, and put the pack on again, or take it off. "
             + STATS_NOTE),
            ("Graffiti shelves",
             PREP_LABEL + " Designs stay in your library, originals are "
             "never changed, shelves show relative size only, and file "
             "dimensions are your file's, not an in-game size. Transparency "
             "data being present is not a proven clear background."),
            ("Can I use the keyboard?",
             "Tab and Shift+Tab move in visual order, Enter or Space "
             "selects, Up and Down move within a list of rows or designs, "
             "Esc backs out, F1 opens this help, and Ctrl+1 to Ctrl+5 jump "
             "between Folder, Tracks, Graffiti, Mods and Backups. The focus ring is "
             "rectangular even where the paint is slanted; selection is the "
             "yellow bar. While a write is running, navigation waits."),
            ("Is my library synced or backed up?",
             "Studio does not claim either. Records and copies live under "
             "the library folder, which other software may sync, and synced "
             "or network libraries, pulled cards, power loss and device "
             "caches are unproven. A missing or synced-away record must not "
             "read as a clean history, so an empty stopped list is what "
             "Studio can see, not a promise."),
            ("What should I send when I ask for help?",
             "The counts-only text on About, read before you share it, plus "
             "the exact refusal wording. No names, paths or file names from "
             "your PC are in that text, and Studio never sends anything "
             "anywhere itself."),
        ]
        cols = QWidget(); cb = hbox(cols, spacing=14)
        for half in (qa[::2], qa[1::2]):
            col = QWidget(); vb = vbox(col, spacing=8)
            for title, body in half:
                vb.addWidget(card_box(title, body))
            vb.addStretch(1); cb.addWidget(col, 1)
        rows = [section("Troubleshooting and honest limits",
                        "refusals in words, nothing guessed"), cols]
        return (self._about_sub("Troubleshooting"), self._main(rows), None)


class _Preview(_Focusable):
    def __init__(self, path, mode):
        super().__init__()
        self.path = Path(path) if path else None; self.mode = mode
        self.clicked = None
        self._pm_key = None; self._pm = None

    def _scaled_pixmap(self):
        """The design, decoded and scaled once per file version and tile
        size, not on every paint: a full-size PNG decoded per paint made
        hover and scrolling on Mods slow."""
        if self.path is None:
            return None
        try:
            st = self.path.stat()
            key = (st.st_mtime_ns, st.st_size, self.width(), self.height())
        except OSError:
            return None
        if key != self._pm_key:
            pm = QPixmap(str(self.path))
            if pm.isNull():
                self._pm = None
            else:
                self._pm = pm.scaled(max(1, self.width() - 16),
                                     max(1, self.height() - 10),
                                     Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
            self._pm_key = key
        return self._pm

    def _clickable(self):
        return self.clicked is not None

    def _activate(self):
        if self.clicked:
            self.clicked()

    def paintEvent(self, _):
        p = QPainter(self)
        if self.mode == "Checker":
            for y in range(0, self.height(), 8):
                for x in range(0, self.width(), 8):
                    p.fillRect(x, y, 8, 8, QColor("#c9ccd6" if (x // 8 + y // 8) % 2
                                                   else "#8f93a0"))
        else:
            p.fillRect(self.rect(), QColor("#1a1b22" if self.mode == "Dark"
                                           else "#f2efe6"))
        pm = self._scaled_pixmap()
        if pm is not None:
            p.drawPixmap((self.width() - pm.width()) // 2,
                         (self.height() - pm.height()) // 2, pm)
        if self.show_hover():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(FBORD.lighter(160), 1))
            p.drawRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1))
        if self.show_focus():
            focus_ring(p, QRectF(0, 0, self.width(), self.height()))


def main(argv=None) -> int:
    try:
        return _main_inner(argv)
    except BaseException as exc:  # noqa: BLE001 - pre-window reporter (M9)
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        try:
            from .startup_report import report_startup_failure
            report_startup_failure(exc)
        except Exception:
            pass
        return 1


def _install_excepthook(window):
    """Errors raised in a click handler must not vanish. In the .pyw
    build there is no console, so Qt's printed traceback goes nowhere
    and the button just appears to do nothing. Log one line, keep the
    previous hook's print where there is a console, and show the error
    on the window in plain words. Installed only by the real app, never
    by the tests."""
    previous = sys.excepthook

    def hook(etype, value, tb):
        if issubclass(etype, (KeyboardInterrupt, SystemExit)):
            return previous(etype, value, tb)
        _log_line(f"unhandled {etype.__name__}: {value}")
        if sys.stderr is not None:
            try:
                previous(etype, value, tb)
            except Exception:
                pass
        try:
            window.error = (f"Something went wrong: {value or etype.__name__}. "
                            "Nothing more was done. If the folder was "
                            "removed or changed, choose it again.")
            # One guarded retry at most (Dec 28, 2026 full review,
            # Blocker 2): render() no longer raises, so a scheduled
            # re-render lands on the error page; but if errors keep
            # arriving with no successful render between them, stop
            # scheduling and paint the static error page directly
            # instead of feeding the same failure back forever. A
            # successful render resets the strike count.
            strikes = getattr(window, "_hook_strikes", 0) + 1
            window._hook_strikes = strikes
            if strikes > 1:
                try:
                    window._render_error_page(value)
                except Exception:
                    pass  # even the static page failed; stay alive
            else:
                QTimer.singleShot(0, window.render)
        except RuntimeError:
            pass  # the window is already gone

    sys.excepthook = hook


def _main_inner(argv=None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    install_app_style(app)
    app.setWindowIcon(app_icon())
    app.setApplicationVersion(__version__)
    if high_contrast_requested(app.arguments()[1:]):
        apply_high_contrast(app.palette(), app.font().family())
    args = [a for a in app.arguments()[1:] if not a.startswith("-")]
    window = StudioWindow(card_path=args[0] if args else None)
    if smoke_requested(app.arguments()[1:]):
        # Build smoke run: show the window and quit on our own.
        # No excepthook and no first-launch tools prompt (Claude's
        # Phase 6 rebase ruling, sheet row 642): a smoke run proves
        # the built app launches, nothing more.
        window.show()
        # Close through the window, not app.quit: closeEvent joins
        # every background job the first render started (the tool
        # check, the scan and recovery checks), and
        # quitOnLastWindowClosed then ends app.exec() on its own.
        # app.quit would skip closeEvent and leave those jobs
        # unjoined (Claude's Phase 6 review, sheet row 1697).
        QTimer.singleShot(SMOKE_QUIT_MS, window.close)
        return app.exec()
    _install_excepthook(window)
    window.show()
    # First-launch tools prompt, only after the window is up (plan
    # Dec 19, 2026, section 5). It decides from local state alone.
    QTimer.singleShot(0, window.maybe_prompt_tools)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
