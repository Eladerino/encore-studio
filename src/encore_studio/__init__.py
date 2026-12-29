"""Encore Studio core: a UI-free mod stager library.

Never a loader: it does not launch the game, inject anything, patch the
NRO, or run mod code. No account, no telemetry. Network use happens only when the player asks: downloading the two
free tools (FFmpeg and vgmstream-cli), each hash-checked against the
pins shipped in the package (see tools.py), and the click-only check
for a newer Studio release, which downloads nothing (see updates.py).

The library is on the PC under Documents by default and keeps the master;
the card holds an active copy.
"""

# The one application version, and the only place it is written.
# The release workflow refuses a version that differs from this
# (release.yml check job), build-windows.ps1 refuses the same
# mismatch, and the app reports this string in About and to Qt
# (setApplicationVersion). Bump it in the commit that prepares
# a release; nothing else stamps or invents a version.
__version__ = "0.1.3"

from .adx import (AdxInfo, AdxResult, LoopInfo, is_listable_adx, read_loop,
                  verify_adx, with_loop)
from .settings import (installed_record, load_settings,
                       mark_setup_prompt_seen, save_settings,
                       set_installed_record, settings_dir, settings_path,
                       setup_prompt_seen, tools_root)
from .settings import set_tool_path as set_tool_pick
from .settings import tool_path as tool_pick
from .tools import (InstallResult, LoopCheck, ToolStatus, check_loop,
                    find_tool, forget_user_tool, load_pins, set_user_tool,
                    should_prompt_setup, user_tool_path)
from .tools import install as install_tool
from .tools import remove_installed as remove_installed_tool
from .updates import (UPDATE_HOSTS, UpdateCheckError, check_for_update,
                      find_update, parse_version)
from .archive import ArchiveReport, extract_zip_safely, inspect_zip
from .common import (JOINED_TRACKS_GATED, MANUAL_UPDATE_ABOUT_TEXT,
                     DriftRefusal, GatedRefusal, Refusal)
from .converter import (
    AudioProbe, ConvertOptions, ConvertResult, FfmpegStatus,
    LoopingEncoderConfig, convert_track_no_loop, encode_looping_adx,
    clear_ffmpeg_path, encoder_status, ffmpeg_override, ffmpeg_status,
    find_ffmpeg, prepare_wav, probe_audio,
    set_ffmpeg_path,
    render_mix_no_loop, LoopRequest, convert_track, render_joined_track,
    MAX_JOINED_SECONDS, LOOP_UNTESTED_NOTE, JOINED_UNTESTED_NOTE,
)
from .detection import (
    CheckLine, Layout, TargetWords, UnpackNote, checklist,
    classify_own_game, detect_layout, target_words, unpack_note,
)
from .graffiti import (MAX_PNG_BYTES, MAX_PNG_SIDE, PREP_LABEL, SHELF_LABELS,
                       GraffitiEntry,
                       GraffitiShelf, inspect_png, list_graffiti_shelves,
                       plan_graffiti_import)
from .library import LIBRARY_FOLDER_NAME, default_library_dir, documents_dir
from .manifest import (
    MANIFEST_NAME, ManifestEntry, ManifestFinding, ManifestResult,
    ManifestSummary, PackageManifest, load_package_manifest,
    manifest_summary, parse_package_manifest, verify_manifest,
    verify_package_manifest,
)
# mix.py is internal prototype history, deliberately not exported:
# joined tracks are made by converter.render_joined_track instead.
from .titles import (
    MASTER_NAME as TITLES_MASTER_NAME,
    STAGED_NAME as TITLES_STAGED_NAME,
    TitleEntry, TitlesTable, banner_preview, find_orphans,
    guess_title_artist, load_master,
    parse_titles_bytes, parse_titles_file, render_titles, save_master,
    set_entry as set_title_entry, stale_sha_warnings,
)
from .transactions import (
    BackupInfo, FolderRepairPlan, HistoryEntry, HistoryReport, Plan,
    TrackEntry, TransactionResult, ZipTrackImport, apply_missing_folder_repair,
    apply_plan, apply_recovery, apply_undo_plan, assess_recovery,
    backups_inventory, card_fingerprint, copy_recovery_evidence,
    display_path, find_unclosed_journals, list_tracks, plan_adopt_unmanaged,
    plan_disable_tracks, plan_enable_tracks, plan_install_tracks,
    plan_missing_folder_repair, plan_remove_library_tracks,
    plan_rename_track, plan_track_changes, plan_undo_last, prepare_zip_track_import,
    recovery_options, save_backup_status, set_aside_orphaned_journal,
    source_problem, startup_status,
    titles_scan,
    transaction_history, undo_last,
)

__all__ = [name for name in dir() if not name.startswith("_")]
