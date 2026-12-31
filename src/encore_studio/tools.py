"""The two free tools Studio uses: FFmpeg and vgmstream-cli.

Plan: STUDIO-TOOLS-SETUP-PLAN-2026-12-19.md (Drive), sections 1, 3,
4 and 6. This replaces the Dec 17 supply call ("v1 bundles no FFmpeg,
downloads nothing"): Studio still bundles neither tool, but it can now
fetch each one, on the player's own yes, from the project's own
release, hash-checked against the pin in tool_pins.json before the zip
is opened, into Studio's own per-user tools folder. Nothing is
installed system-wide, no PATH or registry edits, no admin, and
nothing downloaded is run before its hash check and probe pass.

Lookup order per tool (first that passes its probe wins):
1. the file the player picked (kept in the settings file, so a pick
   survives a restart; today it was forgotten);
2. Studio's own tools folder (the pinned install);
3. PATH.

vgmstream-cli has one job: after a looped conversion, Studio asks it
to read the file back and compares the loop start and end with what
Studio wrote. A mismatch refuses the file. A crash or timeout counts
as "not checked", never as a failure.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import time
import sys
import urllib.error
import urllib.request
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import settings as _settings
from .common import Refusal, sha256_file

ALLOWED_HOSTS = frozenset({
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})

_LABELS = {"ffmpeg": "FFmpeg", "vgmstream": "vgmstream-cli"}
_PATH_NAMES = {"ffmpeg": ("ffmpeg",), "vgmstream": ("vgmstream-cli",)}
_STEMS = {"ffmpeg": "ffmpeg", "vgmstream": "vgmstream"}
PINS_PATH = Path(__file__).with_name("tool_pins.json")

OFFLINE_MESSAGE = ("Studio couldn't reach the download. Nothing was "
                   "changed. You can try again later or choose your "
                   "own copy.")
HASH_MESSAGE = ("The download didn't match the expected file, so "
                "Studio deleted it and won't use it.")
PROBE_MESSAGE = ("The downloaded tool didn't start correctly, so "
                 "Studio removed it.")

LOOP_CHECKED_NOTE = ("Loop checked by vgmstream: its reading of the "
                     "loop points matches what Studio wrote.")


@dataclass(frozen=True)
class ToolStatus:
    name: str
    ok: bool
    path: str | None
    source: str | None  # "your file" / "Studio's tools folder" / "PATH"
    version: str | None
    detail: str


@dataclass(frozen=True)
class InstallResult:
    name: str
    version: str
    exe_path: Path
    sha256: str


@dataclass(frozen=True)
class LoopCheck:
    state: str  # "match" / "mismatch" / "not_checked"
    note: str
    read_start: int | None = None
    read_end: int | None = None


# ------------------------------------------------------------------ pins

_PLAIN_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}")


def _plain_part(text: str) -> bool:
    """One plain file or folder name: letters, digits and . _ + -,
    starting with a letter or digit, and never a .. climb."""
    return bool(_PLAIN_PART.fullmatch(text)) and ".." not in text


def load_pins(pins_path: Path | None = None) -> dict:
    """The shipped download pins, validated. A damaged pin file means
    no downloads, said plainly; lookup of tools already present is not
    affected (callers only reach for pins when installing)."""
    target = Path(pins_path) if pins_path is not None else PINS_PATH
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refusal("Studio's download list is missing or damaged, "
                      "so it cannot download tools. Choosing your own "
                      f"copy still works. ({exc})", code="pins")
    pins = {}
    for name in _LABELS:
        entry = raw.get(name) if isinstance(raw, dict) else None
        if not isinstance(entry, dict):
            raise Refusal(f"Studio's download list has no entry for "
                          f"{_LABELS[name]}, so it cannot download it.",
                          code="pins")
        for key in ("version", "asset", "url", "exe", "licence",
                    "licence_file"):
            if not isinstance(entry.get(key), str) or not entry[key]:
                raise Refusal(f"Studio's download list entry for "
                              f"{_LABELS[name]} is incomplete, so it "
                              "cannot download it.", code="pins")
        if not isinstance(entry.get("size"), int) or entry["size"] <= 0:
            raise Refusal(f"Studio's download list entry for "
                          f"{_LABELS[name]} has no usable size, so it "
                          "cannot download it.", code="pins")
        sha = entry.get("sha256")
        if not isinstance(sha, str) or len(sha) != 64:
            raise Refusal(f"Studio's download list entry for "
                          f"{_LABELS[name]} has no usable checksum, "
                          "so it cannot download it.", code="pins")
        # The asset and the version become path parts under Studio's
        # tools folder (the download is saved as partial/<asset>, the
        # install goes to tools/<tool>/<version>, and a replaced
        # version is moved aside and deleted). Each must be one plain
        # name, so no pin can steer a write, a replace or a delete
        # outside that folder. The exe and licence paths are members
        # inside the zip, held to the member rules.
        for key in ("asset", "version"):
            if not _plain_part(entry[key]):
                raise Refusal(f"Studio's download list entry for "
                              f"{_LABELS[name]} has an unusable {key}, "
                              "so it cannot download it.", code="pins")
        for key in ("exe", "licence_file"):
            if _member_problem(entry[key]) is not None or \
                    any(part in ("", ".") for part in entry[key].split("/")):
                raise Refusal(f"Studio's download list entry for "
                              f"{_LABELS[name]} has an unusable {key} "
                              "path, so it cannot download it.",
                              code="pins")
        if not entry["url"].startswith("https://"):
            raise Refusal(f"Studio's download list entry for "
                          f"{_LABELS[name]} is not an https address, "
                          "so it will not be used.", code="pins")
        extras = entry.get("also_extract", [])
        if not isinstance(extras, list) or \
                any(not isinstance(m, str) or not m
                    or _member_problem(m) is not None
                    or m in (entry["exe"], entry["licence_file"])
                    for m in extras) or \
                len(set(extras)) != len(extras):
            raise Refusal(f"Studio's download list entry for "
                          f"{_LABELS[name]} has an unusable extra "
                          "files list, so it cannot download it.",
                          code="pins")
        pins[name] = entry
    return pins


# ----------------------------------------------------------------- probes

PROBE_PER_CANDIDATE_SECONDS = 10.0
PROBE_TOTAL_SECONDS = 30.0


def _probe(name: str, path: str | Path,
           timeout: float = PROBE_PER_CANDIDATE_SECONDS,
           deadline: float | None = None) -> str | None:
    """Run the tool's probe; return its version string, or None.

    Bounded twice (Claude ruling, row 518): at most `timeout` seconds
    for this candidate, and nothing starts once the caller's total
    probing deadline has passed. No shell, stdin closed (plan
    section 1). The file name must also start with the tool's stem:
    a renamed anything is not run as a tool."""
    p = Path(path)
    if not p.name.casefold().startswith(_STEMS[name]):
        return None

    def budget() -> float | None:
        left = timeout
        if deadline is not None:
            left = min(left, deadline - time.monotonic())
        return left if left > 0 else None

    if name == "ffmpeg":
        left = budget()
        if left is None:
            return None
        out = _run_probe([str(p), "-hide_banner", "-version"], left)
        if out is None:
            return None
        lines = out.splitlines()
        if not lines or not lines[0].startswith("ffmpeg version"):
            return None
        parts = lines[0].split()
        return parts[2] if len(parts) > 2 else "unknown"
    left = budget()
    if left is None:
        return None
    out = _run_probe([str(p)], left)
    if out is None or "vgmstream" not in out.casefold():
        left = budget()
        if left is None:
            return None
        out = _run_probe([str(p), "-h"], left)
    if out is None or "vgmstream" not in out.casefold():
        return None
    m = re.search(r"\br(\d{3,})\b", out)
    if not m:
        return None
    return f"r{m.group(1)}"


def _run_probe(args: list[str], timeout: float = PROBE_PER_CANDIDATE_SECONDS) -> str | None:
    try:
        result = subprocess.run(args, capture_output=True, text=True,
                                encoding="utf-8", errors="replace",
                                timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (result.stdout or "") + (result.stderr or "")


# ----------------------------------------------------------------- lookup

def _candidates(name: str, settings_file: Path | None,
                root: Path | None):
    """(path, source) pairs in lookup order, unprobed."""
    seen = set()

    def add(path, source):
        if path is None:
            return
        key = str(path)
        if key not in seen:
            seen.add(key)
            yield (Path(path), source)

    picked = _settings.tool_path(name, settings_file)
    if picked:
        yield from add(picked, "your file")
    record = _settings.installed_record(name, settings_file)
    if record:
        yield from add(record["path"], "Studio's tools folder")
    base = Path(root) if root is not None else _settings.tools_root()
    tool_dir = base / name
    if tool_dir.is_dir():
        exe_names = {f"{_STEMS[name]}.exe", _STEMS[name],
                     "vgmstream-cli.exe", "vgmstream-cli"}
        try:
            versions = sorted((d for d in tool_dir.iterdir() if d.is_dir()),
                              key=lambda d: d.name, reverse=True)
        except OSError:
            versions = []
        for version_dir in versions:
            for candidate in sorted(version_dir.rglob("*")):
                if candidate.is_file() and \
                        candidate.name.casefold() in exe_names:
                    yield from add(candidate, "Studio's tools folder")
    for which_name in _PATH_NAMES[name]:
        yield from add(shutil.which(which_name), "PATH")


def find_tool(name: str, settings_file: Path | None = None,
              root: Path | None = None,
              deadline_seconds: float = PROBE_TOTAL_SECONDS) -> ToolStatus:
    """The first copy of the tool that passes its probe, in the plan's
    order. A copy that is missing or fails its probe is skipped, never
    reported as working. Probing as a whole is bounded: 10 s per
    candidate inside a 30 s total deadline (row 518), so a folder of
    stale candidates that all hang cannot stall the caller for the
    sum of their timeouts."""
    # The deadline is passed explicitly, never through module state:
    # two lookups can run at once (a tool check worker beside a
    # conversion), and a shared global restored out of order would
    # leave a past deadline that silently fails every later probe.
    deadline = time.monotonic() + deadline_seconds
    for candidate, source in _candidates(name, settings_file, root):
        if not candidate.is_file():
            continue
        if time.monotonic() >= deadline:
            break
        version = _probe(name, candidate, deadline=deadline)
        if version is not None:
            return ToolStatus(name, True, str(candidate), source, version,
                              f"{_LABELS[name]} {version}, from {source}.")
    return ToolStatus(name, False, None, None, None,
                      f"{_LABELS[name]} was not found, or none of the "
                      "copies Studio found would start.")


def set_user_tool(name: str, path: str | Path,
                  settings_file: Path | None = None) -> ToolStatus:
    """Keep a tool file the player picked themselves, after its probe.

    A pick that does not answer like the tool is refused and not kept;
    an earlier good pick stays in place."""
    label = _LABELS[name]
    p = Path(path)
    if not p.is_file():
        raise Refusal(f"That {label} file is not there, so Studio will "
                      "not use it.", code="no_tool")
    if not p.name.casefold().startswith(_STEMS[name]):
        raise Refusal(f"That file is not named like {label}, so Studio "
                      f"will not run it as {label}.", code="no_tool")
    if _probe(name, p) is None:
        raise Refusal(f"That file did not answer like {label}, so "
                      "Studio will not use it.", code="no_tool")
    _settings.set_tool_path(name, str(p), settings_file)
    return find_tool(name, settings_file)


def forget_user_tool(name: str, settings_file: Path | None = None) -> None:
    _settings.set_tool_path(name, None, settings_file)


def user_tool_path(name: str, settings_file: Path | None = None) -> Path | None:
    """The player's pick, or None. A pick whose file has gone away is
    dropped from the settings rather than reported as in use."""
    picked = _settings.tool_path(name, settings_file)
    if not picked:
        return None
    p = Path(picked)
    if not p.is_file():
        try:
            _settings.set_tool_path(name, None, settings_file)
        except OSError:
            pass  # a status read must not fail over a settings write
        return None
    return p


def should_prompt_setup(statuses: dict, prompt_seen: bool) -> bool:
    """First-launch decision, as a pure function (plan section 5):
    show the prompt once, only while a tool is missing."""
    if prompt_seen:
        return False
    return any(not status.ok for status in statuses.values())


# ------------------------------------------------------------- loop check

_LOOP_START = re.compile(r"^loop start:\s*(\d+)", re.M)
_LOOP_END = re.compile(r"^loop end:\s*(\d+)", re.M)


def check_loop(path: str | Path, written_start: int, written_end: int,
               settings_file: Path | None = None,
               root: Path | None = None, timeout: float = 30) -> LoopCheck:
    """Ask vgmstream to read a looped file back and compare loop points.

    Equal: the loop is checked. Different: mismatch, and the caller
    refuses the file. vgmstream missing, crashing or timing out counts
    as "not checked", never as a failure (plan section 6)."""
    status = find_tool("vgmstream", settings_file, root)
    if not status.ok:
        return LoopCheck("not_checked",
                         "The loop was not checked by vgmstream: "
                         + status.detail)
    try:
        result = subprocess.run([status.path, "-m", str(path)],
                                capture_output=True, text=True,
                                encoding="utf-8", errors="replace",
                                timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return LoopCheck("not_checked",
                         "The loop was not checked by vgmstream: it "
                         "took too long to answer.")
    except OSError as exc:
        return LoopCheck("not_checked",
                         "The loop was not checked by vgmstream: it "
                         f"could not be run ({exc}).")
    out = (result.stdout or "") + (result.stderr or "")
    if result.returncode != 0:
        return LoopCheck("not_checked",
                         "The loop was not checked by vgmstream: it "
                         "reported an error reading the file.")
    start_m = _LOOP_START.search(out)
    end_m = _LOOP_END.search(out)
    if start_m is None or end_m is None:
        return LoopCheck(
            "mismatch",
            f"Studio wrote loop start {written_start} and loop end "
            f"{written_end}, but vgmstream reported no loop points "
            "in the file.",
            None, None)
    read_start, read_end = int(start_m.group(1)), int(end_m.group(1))
    if (read_start, read_end) == (written_start, written_end):
        return LoopCheck("match", LOOP_CHECKED_NOTE, read_start, read_end)
    return LoopCheck(
        "mismatch",
        f"Studio wrote loop start {written_start} and loop end "
        f"{written_end}, but vgmstream read loop start {read_start} "
        f"and loop end {read_end}.",
        read_start, read_end)


# ---------------------------------------------------------------- install

def _cancelled(cancel) -> bool:
    if cancel is None:
        return False
    if hasattr(cancel, "is_set"):
        return bool(cancel.is_set())
    return bool(cancel())


class _GuardedRedirects(urllib.request.HTTPRedirectHandler):
    """Only github.com and its release-asset hosts may be redirect
    targets (plan section 4). Anything else stops the download."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        host = urllib.request.urlparse(newurl).hostname or ""
        if host not in ALLOWED_HOSTS:
            raise Refusal("The download tried to send Studio to "
                          f"{host or 'an unnamed host'}, which is not "
                          "one of the release hosts Studio trusts, so "
                          "it was stopped. Nothing was changed.",
                          code="download_host")
        return super().redirect_request(req, fp, code, msg, headers,
                                        newurl)


def _default_opener(url: str):
    opener = urllib.request.build_opener(_GuardedRedirects())
    request = urllib.request.Request(
        url, headers={"User-Agent": "Encore-Studio"})
    return opener.open(request, timeout=30)


def _download(url: str, dest: Path, size_cap: int, progress, cancel,
              opener) -> int:
    """Stream url to dest, stopping past the pinned size. Returns the
    byte count. The caller checks the count and the hash."""
    host = urllib.request.urlparse(url).hostname or ""
    if host not in ALLOWED_HOSTS:
        raise Refusal("The download address is not one of the release "
                      "hosts Studio trusts, so nothing was downloaded. "
                      "Nothing was changed.", code="download_host")
    try:
        response = opener(url)
    except Refusal:
        raise
    except Exception:
        raise Refusal(OFFLINE_MESSAGE, code="offline")
    # Defence in depth on top of the redirect handler: wherever the
    # download actually landed must be a trusted release host too.
    final = response.geturl() if hasattr(response, "geturl") else url
    if (urllib.request.urlparse(final).hostname or "") not in ALLOWED_HOSTS:
        try:
            response.close()
        except Exception:
            pass
        raise Refusal("The download tried to send Studio to "
                      f"{urllib.request.urlparse(final).hostname or 'an unnamed host'}, "
                      "which is not one of the release hosts Studio "
                      "trusts, so it was stopped. Nothing was changed.",
                      code="download_host")
    total = 0
    try:
        with open(dest, "wb") as fh:
            while True:
                if _cancelled(cancel):
                    raise Refusal("The download was cancelled. Nothing "
                                  "was changed.", code="cancelled")
                try:
                    chunk = response.read(256 * 1024)
                except Exception:
                    raise Refusal(OFFLINE_MESSAGE, code="offline")
                if not chunk:
                    break
                total += len(chunk)
                if total > size_cap:
                    raise Refusal("The download was larger than the "
                                  "file Studio expected, so it was "
                                  "stopped and deleted. Nothing was "
                                  "changed.", code="oversize")
                fh.write(chunk)
                if progress is not None:
                    progress(total, size_cap)
    finally:
        try:
            response.close()
        except Exception:
            pass
    return total


def _member_problem(name: str) -> str | None:
    if "\\" in name:
        return "a member path with a backslash"
    if name.startswith("/"):
        return "a member path starting at the root"
    if re.match(r"^[A-Za-z]:", name):
        return "a member path with a drive letter"
    if any(part == ".." for part in name.split("/")):
        return "a member path that climbs out of its folder"
    return None


def install(name: str, progress=None, cancel=None, opener=None,
            pins: dict | None = None, root: Path | None = None,
            settings_file: Path | None = None) -> InstallResult:
    """Download, verify and install one pinned tool (plan section 4).

    Hash checked before the zip is opened; only the members the pin
    names are extracted: the exe, the licence file, and the pin's
    also_extract list (the library files the exe needs beside it to
    start at all: vgmstream-cli ships as an exe plus DLLs, and an exe
    extracted without them cannot run, so its probe can never pass).
    The extracted exe is probed; only then is the version folder
    swapped in and recorded. Any failure deletes the partial work
    and keeps nothing."""
    label = _LABELS[name]
    pin = (pins if pins is not None else load_pins())[name]
    base = Path(root) if root is not None else _settings.tools_root()
    base.mkdir(parents=True, exist_ok=True)
    partial = base / f".partial-{uuid.uuid4().hex}"
    partial.mkdir()
    try:
        # Checked again here, not only in load_pins: install() also
        # takes a pins dict from its caller.
        if not _plain_part(pin["asset"]) or not _plain_part(pin["version"]):
            raise Refusal(f"Studio's download list entry for {label} "
                          "names a file or folder outside its tools "
                          "folder, so nothing was downloaded.",
                          code="pins")
        archive = partial / pin["asset"]
        got = _download(pin["url"], archive, pin["size"], progress,
                        cancel, opener or _default_opener)
        if got != pin["size"]:
            raise Refusal("The download stopped early, so Studio "
                          "deleted it and won't use it. Nothing was "
                          "changed.", code="short_download")
        if sha256_file(archive) != pin["sha256"]:
            raise Refusal(HASH_MESSAGE, code="hash_mismatch")
        staged = partial / "staged"
        staged.mkdir()
        try:
            with zipfile.ZipFile(archive) as zf:
                names = zf.namelist()
                for member in names:
                    problem = _member_problem(member)
                    if problem:
                        raise Refusal(f"The downloaded zip holds "
                                      f"{problem}, so Studio deleted "
                                      "it and won't use it.",
                                      code="zip_member")
                wanted_members = (pin["exe"], pin["licence_file"],
                                  *pin.get("also_extract", []))
                for wanted in wanted_members:
                    if wanted not in names:
                        raise Refusal("The downloaded zip does not "
                                      f"hold the {label} file Studio "
                                      "expected, so it was deleted and "
                                      "won't be used.", code="zip_member")
                    out = staged / wanted
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(wanted) as src, open(out, "wb") as fh:
                        shutil.copyfileobj(src, fh)
        except zipfile.BadZipFile:
            raise Refusal("The download was not a readable zip file, "
                          "so Studio deleted it and won't use it.",
                          code="zip_member")
        exe = staged / pin["exe"]
        if sys.platform.startswith("win"):
            pass  # the exe runs as extracted on its own platform
        else:
            try:
                exe.chmod(0o755)
            except OSError:
                pass
        if _probe(name, exe) is None:
            raise Refusal(PROBE_MESSAGE, code="probe_failed")
        target = base / name / pin["version"]
        target.parent.mkdir(parents=True, exist_ok=True)
        aside = None
        if target.exists():
            aside = base / f".old-{uuid.uuid4().hex}"
            os.replace(target, aside)
        try:
            os.replace(staged, target)
        except OSError as exc:
            if aside is not None:
                os.replace(aside, target)
            raise Refusal(f"Studio could not put {label} in its tools "
                          f"folder ({exc}). Nothing was kept.",
                          code="install_failed")
        if aside is not None:
            shutil.rmtree(aside, ignore_errors=True)
        final_exe = target / pin["exe"]
        try:
            _settings.set_installed_record(
                name, {"version": pin["version"], "path": str(final_exe),
                       "sha256": pin["sha256"]}, settings_file)
        except OSError:
            # The tool is in place and verified; lookup finds it in
            # Studio's tools folder without the record, so a settings
            # file Studio could not write is not an install failure.
            pass
        return InstallResult(name, pin["version"], final_exe,
                             pin["sha256"])
    finally:
        shutil.rmtree(partial, ignore_errors=True)


def remove_installed(name: str, root: Path | None = None,
                     settings_file: Path | None = None) -> bool:
    """Delete Studio's own copies of a tool and forget the record.
    The player's own picked file is never touched by this."""
    base = Path(root) if root is not None else _settings.tools_root()
    tool_dir = base / name
    existed = tool_dir.is_dir() or \
        _settings.installed_record(name, settings_file) is not None
    if tool_dir.is_dir():
        shutil.rmtree(tool_dir, ignore_errors=True)
    _settings.set_installed_record(name, None, settings_file)
    return existed
