"""Converter: FFmpeg preparation, then ADX that plays once or loops.

FFmpeg decodes, trims, fades and resamples, and writes the ADX frames.
FFmpeg's own ADX header has no loop fields, so for a looping track Studio
copies those frames byte for byte behind a standard version 3 loop header
(see adx.with_loop) and checks the result with its own reader. When a
vgmstream-cli is available, Studio also asks it to read the loop back
and refuses the file if the loop points differ (see tools.py). Encore
reads loops from the file, as its custom_tracks README says. Looping has
not been played on a Switch by Studio's makers yet, and the app says so.

Joined tracks render the chosen songs into one crossfaded ADX, which can
also loop. Encore plays a custom track by swapping it in for one game
music stream, so a joined track is one menu entry with no skip inside
it. Studio caps a joined track at MAX_JOINED_SECONDS, a cautious limit
until a long one has been played on a Switch.

V1 has no loudness control and makes no loudness claim. The private
loudnorm prototype below is uncalled history.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import queue
import subprocess
import sys
import threading
import time
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import tools as _tools
from .adx import (NO_LOOP_WARNING, RATE, SAMPLES_PER_BLOCK, track_name_problem,
                  verify_adx, with_loop)
from .common import Refusal, conflict_key, sha256_file

_PLACEHOLDER_LUFS_PROTOTYPE = -14.0  # uncalled, uncalibrated, not a v1 control
LOOPING_ENCODERS = ("VGAudioCli", "radx_encode", "radx")


@dataclass(frozen=True)
class ConvertOptions:
    trim_start: float = 0.0
    trim_end: float | None = None
    fade_in: float = 0.0
    fade_out: float = 0.0
    overwrite: bool = False


LOOP_UNTESTED_NOTE = (
    "Looping has not been played on a Switch by Studio's makers yet. If a "
    "loop sounds wrong in Encore, convert the song again to play once.")
MAX_JOINED_SECONDS = 30 * 60
MAX_JOINED_SONGS = 40


@dataclass(frozen=True)
class LoopRequest:
    """Where the loop goes, in seconds on the converted track's own
    timeline (after trim). None for end means the end of the track."""
    start_seconds: float = 0.0
    end_seconds: float | None = None


@dataclass(frozen=True)
class ConvertResult:
    path: Path
    looping: bool
    warnings: tuple[str, ...]
    verify_reason: str


def find_ffmpeg() -> str | None:
    """The FFmpeg Studio will use, from the tools registry (plan
    Dec 19, 2026): the player's picked file first, then the copy in
    Studio's own tools folder, then PATH. The first copy that passes
    its probe wins. A picked file that has gone away is dropped from
    the settings rather than reported or run."""
    status = _tools.find_tool("ffmpeg")
    return status.path if status.ok else None


def ffmpeg_override() -> Path | None:
    """The user's current pick, or None. Lets the UI say honestly that
    an earlier pick is still in use when a new pick is refused. The
    pick lives in the settings file now, so it survives a restart."""
    return _tools.user_tool_path("ffmpeg")


def set_ffmpeg_path(path: str | Path) -> FfmpegStatus:
    """Use an FFmpeg executable the user picked themselves. The pick
    is verified by running its -version probe before anything else
    uses it (see tools.set_user_tool), a pick that does not answer
    like FFmpeg is refused and not kept, and a good pick is kept in
    the settings file so it survives a restart."""
    _tools.set_user_tool("ffmpeg", path)
    return ffmpeg_status()


def clear_ffmpeg_path() -> None:
    _tools.forget_user_tool("ffmpeg")


@dataclass(frozen=True)
class FfmpegStatus:
    available: bool
    path: str | None
    detail: str
    looping_available: bool = False


def ffmpeg_status(tool_status=None) -> FfmpegStatus:
    """The Convert screen state, before any file is chosen. The tools
    registry decides which FFmpeg counts: the player's pick, Studio's
    downloaded copy, or one on PATH. Studio bundles no FFmpeg.

    One probe scan per status (audit H1): with no snapshot handed in,
    find_ffmpeg() probes the registry exactly once and the source is
    read from where that path lives, never by probing again. A
    caller holding a ToolStatus snapshot (the UI's cached one) passes
    it in and no probing happens at all."""
    if tool_status is not None:
        if not tool_status.ok:
            return FfmpegStatus(
                False, None,
                "FFmpeg was not found on this PC. Encore Studio needs FFmpeg "
                "for conversion and does not bundle one. Studio can download "
                "the pinned FFmpeg for you in Settings > Tools, or you can "
                "put FFmpeg on PATH or choose its file here. "
                "Staging finished ADX tracks still works without it.")
        path = tool_status.path
        source = tool_status.source
    else:
        path = find_ffmpeg()
        if path is None:
            return FfmpegStatus(
                False, None,
                "FFmpeg was not found on this PC. Encore Studio needs FFmpeg "
                "for conversion and does not bundle one. Studio can download "
                "the pinned FFmpeg for you in Settings > Tools, or you can "
                "put FFmpeg on PATH or choose its file here. "
                "Staging finished ADX tracks still works without it.")
        source = None
    picked = ffmpeg_override()
    if picked is not None and str(picked) == path:
        lead = "FFmpeg is the file you picked. "
    elif source == "Studio's tools folder" or (
            source is None
            and str(_tools._settings.tools_root()) in str(Path(path).parent)):
        lead = "FFmpeg is the copy Studio downloaded for you. "
    else:
        lead = "FFmpeg is on this PC. "
    return FfmpegStatus(
        True, path, lead +
        "Studio can make a track that plays once or one that loops. "
        + LOOP_UNTESTED_NOTE, looping_available=True)


@dataclass(frozen=True)
class AudioProbe:
    path: Path
    name: str
    size: int
    duration_seconds: float


def encoder_status() -> dict:
    """Studio's loop header writer is built in; it needs only FFmpeg."""
    return {"ffmpeg": find_ffmpeg(), "looping_builtin": True,
            "note": "Loops are written by Studio itself over FFmpeg's ADX frames. "
                    + LOOP_UNTESTED_NOTE}


@dataclass(frozen=True)
class LoopingEncoderConfig:
    """Kept for older callers. No outside encoder is run."""
    kind: str
    path: Path
    sha256: str


def _loop_samples(loop: LoopRequest, duration: float) -> tuple[int, int | None]:
    for label, value in (("loop start", loop.start_seconds),
                         ("loop end", loop.end_seconds)):
        if value is not None and (not isinstance(value, (int, float))
                                  or not math.isfinite(value) or value < 0):
            raise Refusal(f"The {label} time is not a usable number of "
                          "seconds, so nothing was converted.")
    start = int(round(loop.start_seconds * RATE))
    end = None if loop.end_seconds is None else int(round(loop.end_seconds * RATE))
    if start >= int(duration * RATE) or (end is not None and end <= start):
        raise Refusal("The loop must start before it ends, inside the "
                      "converted track. Nothing was converted.")
    if end is not None and loop.end_seconds > duration + 0.05:
        raise Refusal("The loop end is past the end of the converted "
                      "track. Nothing was converted.")
    return start, end


def _apply_loop(scratch: Path, start: int, end: int | None) -> None:
    data = scratch.read_bytes()
    samples = int.from_bytes(data[12:16], "big")
    if end is not None:
        end = min(end, samples)
    try:
        looped = with_loop(data, start, end)
    except ValueError as exc:
        raise Refusal(f"Studio could not write the loop: {exc}. Nothing "
                      "was converted.", code="loop_failed")
    scratch.write_bytes(looped)


def encode_looping_adx(prepared_wav: str | Path, destination: str | Path,
                       loop_start_samples: int, loop_end_samples: int | None = None,
                       config=None) -> ConvertResult:
    """A prepared 44100 Hz stereo WAV in, a verified looping ADX out.

    The FFmpeg ADX frames are kept as they are and given a version 3
    loop header. config is accepted for older callers and ignored:
    no outside encoder is run."""
    src, dest = Path(prepared_wav), Path(destination)
    _check_destination(dest, False)
    scratch = dest.parent / f".encore-studio-loop-{uuid.uuid4().hex}.tmp"
    try:
        _run([_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
              "-vn", "-ar", str(RATE), "-ac", "2", "-c:a", "adpcm_adx",
              "-f", "adx", str(scratch)])
        _apply_loop(scratch, int(loop_start_samples), loop_end_samples)
        result = verify_adx(scratch)
        if not result.ok or result.info.loop is None:
            raise Refusal("The looping track failed Studio's own check"
                          + (f": {result.reason}." if not result.ok else "."))
        note = _vgm_loop_gate(scratch, result.info.loop)
        _commit(scratch, dest, False)
    finally:
        if scratch.exists():
            scratch.unlink()
    return ConvertResult(dest, True, (LOOP_UNTESTED_NOTE, note),
                         result.reason)


def _ffmpeg() -> str:
    path = find_ffmpeg()
    if not path:
        raise Refusal("FFmpeg was not found. Encore Studio needs FFmpeg "
                      "for conversion. Studio can download it in "
                      "Settings > Tools, or you can choose its file on "
                      "the Convert screen.", code="no_ffmpeg")
    return path


def _vgm_loop_gate(scratch: Path, loop) -> str:
    """The vgmstream read-back for a freshly looped file (plan Dec 19,
    2026, section 6). Returns the note that belongs in the result. A
    mismatch refuses the file, so nothing is kept; "not checked" is a
    note, never a failure."""
    check = _tools.check_loop(scratch, loop.start_sample, loop.end_sample)
    if check.state == "mismatch":
        raise Refusal("The loop check failed, so the track was not "
                      "kept. " + check.note, code="loop_check_mismatch")
    return check.note


RUN_TIMEOUT_SECONDS = 300.0
PROBE_TIMEOUT_SECONDS = 30.0


def _run(args: list[str], timeout: float = RUN_TIMEOUT_SECONDS) -> subprocess.CompletedProcess:
    """One bounded FFmpeg run (audit H4). A generous overall cap, so a
    hung FFmpeg is a refusal in words, never an endless wait."""
    try:
        result = subprocess.run(args, capture_output=True, text=True,
                                encoding="utf-8", errors="replace",
                                timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Refusal("FFmpeg took too long and was stopped. Nothing "
                      "was written.", code="ffmpeg_timeout")
    except OSError as exc:
        raise Refusal(f"FFmpeg could not be run: {exc}",
                      code="ffmpeg_failed")
    if result.returncode != 0:
        tail = "\n".join(result.stderr.splitlines()[-8:])
        raise Refusal(f"FFmpeg failed:\n{tail}", code="ffmpeg_failed")
    return result


def probe_duration(path: str | Path, timeout: float = PROBE_TIMEOUT_SECONDS) -> float:
    try:
        result = subprocess.run([_ffmpeg(), "-hide_banner", "-i", str(path)],
                                capture_output=True, text=True,
                                encoding="utf-8", errors="replace",
                                timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Refusal(f"Could not read the duration of {Path(path).name}: "
                      "FFmpeg took too long to answer.",
                      code="ffmpeg_timeout")
    except OSError as exc:
        raise Refusal(f"Could not read the duration of {Path(path).name}: "
                      f"FFmpeg could not be run ({exc}).")
    # Anchored to FFmpeg's own indented "  Duration: HH:MM:SS.ss," line:
    # the input path and the Metadata block print first, and a tag
    # value or file name can contain the same words.
    m = re.search(r"^\s+Duration: (\d+):(\d+):([\d.]+),",
                  result.stderr, re.M)
    if not m:
        raise Refusal(f"Could not read the duration of {Path(path).name}. "
                      "It may not be an audio file FFmpeg understands.")
    h, mnt, s = m.groups()
    return int(h) * 3600 + int(mnt) * 60 + float(s)


def probe_audio(path: str | Path) -> AudioProbe:
    """Only the facts Studio can prove about a source: name, size and
    the duration FFmpeg reports. No stream list is invented."""
    p = Path(path)
    if p.is_symlink() or not p.is_file():
        raise Refusal(f"{p.name}: that file is not there as a plain file.")
    return AudioProbe(p, p.name, p.stat().st_size, probe_duration(p))


def _run_with_progress(args, duration, progress_callback, cancel_event,
                       stall_seconds: float = 60.0, on_stalled=None):
    """Real FFmpeg progress and cancel, through -progress.

    progress_callback gets a fraction from the encoded timeline,
    never a time-remaining guess. cancel_event is any object with
    is_set(); it is polled roughly every 250 ms whether or not
    FFmpeg prints anything (audit H4), and a set cancel terminates
    FFmpeg, then kills it after a 5 s grace (row 518), so a silent
    or hung FFmpeg can always be stopped from the Working page.
    There is no fixed overall timeout: long songs are legitimate.
    Instead, if FFmpeg reports no progress for `stall_seconds`,
    on_stalled (if given) is called once so the page can say it has
    stopped reporting and offer Cancel; nothing is killed on its own.
    """
    if cancel_event is not None and cancel_event.is_set():
        raise Refusal("Conversion was cancelled before it started. "
                      "Nothing was written.", code="cancelled")
    err = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
    try:
        proc = subprocess.Popen(args + ["-progress", "pipe:1", "-nostats"],
                                stdout=subprocess.PIPE, stderr=err,
                                text=True, encoding="utf-8",
                                errors="replace")
    except OSError as exc:
        err.close()
        raise Refusal(f"FFmpeg could not be run: {exc}",
                      code="ffmpeg_failed")
    lines: queue.Queue = queue.Queue()

    def _drain():
        try:
            for line in proc.stdout:
                lines.put(line)
        except Exception:
            pass
        lines.put(None)

    drainer = threading.Thread(target=_drain, daemon=True)
    drainer.start()

    def notify(value):
        if progress_callback is not None:
            try:
                progress_callback(value)
            except Exception:
                pass  # progress is a courtesy, never a conversion input

    def stop_process():
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    last_progress = time.monotonic()
    stalled = False
    try:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                stop_process()
                raise Refusal("Conversion was cancelled. No track was "
                              "written.", code="cancelled")
            try:
                line = lines.get(timeout=0.25)
            except queue.Empty:
                if (not stalled and stall_seconds
                        and time.monotonic() - last_progress >= stall_seconds):
                    stalled = True
                    if on_stalled is not None:
                        try:
                            on_stalled()
                        except Exception:
                            pass
                if proc.poll() is not None and lines.empty():
                    break
                continue
            if line is None:
                break
            last_progress = time.monotonic()
            key, sep, value = line.strip().partition("=")
            if progress_callback is not None and sep and duration > 0:
                if key in ("out_time_us", "out_time_ms"):
                    try:
                        seconds = int(value) / 1_000_000
                    except ValueError:
                        continue
                    notify(min(max(seconds / duration, 0.0), 1.0))
                elif key == "progress" and value == "end":
                    notify(1.0)
        proc.wait()
        err.seek(0); stderr = err.read()
    except BaseException:
        stop_process()
        raise
    finally:
        try:
            proc.stdout.close()
        except Exception:
            pass
        err.close()
    if proc.returncode != 0:
        tail = "\n".join(stderr.splitlines()[-8:])
        raise Refusal(f"FFmpeg failed:\n{tail}", code="ffmpeg_failed")


def _loudnorm_filter(path: Path, target: float, pre: str) -> str:
    """Internal prototype only. No v1 caller, option or claim reaches it."""
    chain = (pre + "," if pre else "") + \
        f"loudnorm=I={target}:TP=-1.0:LRA=11:print_format=json"
    result = _run([_ffmpeg(), "-hide_banner", "-i", str(path), "-vn",
                   "-af", chain, "-f", "null", "-"])
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", result.stderr, re.S)
    if not m:
        raise Refusal("Loudness measurement failed, so nothing was converted.")
    d = json.loads(m.group(0))
    if d["input_i"] in ("-inf", "inf"):
        raise Refusal("That track appears silent, so Studio will not normalize silence.")
    return (f"loudnorm=I={target}:TP=-1.0:LRA=11"
            f":measured_I={d['input_i']}:measured_TP={d['input_tp']}"
            f":measured_LRA={d['input_lra']}:measured_thresh={d['input_thresh']}"
            f":offset={d['target_offset']}:linear=true")


def _build_filter(path: Path, options: ConvertOptions, duration: float):
    for label, value in (("start", options.trim_start),
                         ("end", options.trim_end),
                         ("fade in", options.fade_in),
                         ("fade out", options.fade_out)):
        if value is not None and (not isinstance(value, (int, float))
                                  or not math.isfinite(value) or value < 0):
            raise Refusal(f"The {label} time is not a usable number of "
                          "seconds, so nothing was converted.")
    parts: list[str] = []
    start = options.trim_start or 0.0
    if start or options.trim_end is not None:
        seg = f"atrim=start={start}" + \
            (f":end={options.trim_end}" if options.trim_end is not None else "")
        parts += [seg, "asetpts=PTS-STARTPTS"]
        duration = (options.trim_end if options.trim_end is not None else duration) - start
    if duration <= 0:
        raise Refusal("The trim leaves nothing to convert.")
    if options.fade_in:
        parts.append(f"afade=t=in:st=0:d={options.fade_in}")
    if options.fade_out:
        parts.append(f"afade=t=out:st={max(duration - options.fade_out, 0)}:d={options.fade_out}")
    parts.append(f"aresample={RATE}")
    parts.append("aformat=channel_layouts=stereo")
    return ",".join(parts), duration


def _check_destination(dest: Path, overwrite: bool) -> None:
    problem = track_name_problem(dest.name)
    if problem:
        raise Refusal(f"{dest.name}: {problem}.")
    siblings = [e.name for e in dest.parent.iterdir()
                if conflict_key(e.name) == conflict_key(dest.name)] \
        if dest.parent.is_dir() else []
    if siblings and (not overwrite or siblings != [dest.name]):
        raise Refusal(f"{siblings[0]} already exists under that name once "
                      "case and Unicode spelling are folded, so it was "
                      "not overwritten.")


def _warnings(options: ConvertOptions) -> tuple[str, ...]:
    return (NO_LOOP_WARNING,)


def prepare_wav(source: str | Path, destination: str | Path,
                options: ConvertOptions | None = None) -> Path:
    """Decode, resample to 44100 Hz stereo, trim and fade. Levels are left alone.

    This is the shared first stage for both the no-loop mode and the
    future looping encoder.
    """
    options = options or ConvertOptions()
    src, dest = Path(source), Path(destination)
    filt, _ = _build_filter(src, options, probe_duration(src))
    dest.parent.mkdir(parents=True, exist_ok=True)
    _run([_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
          "-vn", "-af", filt, "-ar", str(RATE), "-ac", "2",
          "-c:a", "pcm_s16le", str(dest)])
    return dest


def _commit(scratch: Path, dest: Path, overwrite: bool) -> None:
    _check_destination(dest, overwrite)  # folded race, again
    if overwrite:
        os.replace(scratch, dest)
        return
    try:
        if sys.platform.startswith("win"):
            os.rename(scratch, dest)
        else:
            os.link(scratch, dest)
            scratch.unlink()
    except FileExistsError:
        raise Refusal(f"{dest.name} appeared while converting, so "
                      "it was not overwritten.")
    except OSError:
        # No hard links here (FAT/exFAT, some shares): copy instead,
        # and never leave a half-written track behind at the target.
        try:
            b = open(dest, "xb")
        except FileExistsError:
            raise Refusal(f"{dest.name} appeared while converting, so "
                          "it was not overwritten.")
        except OSError as exc:
            raise Refusal(f"{dest.name} could not be written: {exc}",
                          code="write_failed")
        try:
            with b, open(scratch, "rb") as a:
                shutil.copyfileobj(a, b)
                b.flush()
                os.fsync(b.fileno())
        except BaseException as exc:
            try:
                dest.unlink()
            except OSError:
                pass
            if isinstance(exc, OSError):
                raise Refusal(f"{dest.name} could not be written, so "
                              f"nothing was kept: {exc}",
                              code="write_failed")
            raise


def convert_track(source: str | Path, destination: str | Path,
                  options: ConvertOptions | None = None,
                  loop: LoopRequest | None = None,
                  acknowledge_no_loop: bool = False,
                  progress_callback=None,
                  cancel_event=None, on_stalled=None) -> ConvertResult:
    """Convert into a scratch file beside the target, add a loop header
    when asked, verify, then commit without clobbering unless overwrite
    was chosen. A cancel or failure leaves no partial track at the
    target. This is a PC conversion, not a journalled card change;
    staging the result goes through the install Review."""
    if loop is None and not acknowledge_no_loop:
        raise Refusal("This track has no loop. " + NO_LOOP_WARNING +
                      " Confirm the play-once mode, or choose a loop.",
                      code="no_loop_not_acknowledged")
    options = options or ConvertOptions()
    src, dest = Path(source), Path(destination)
    if src.is_symlink() or not src.is_file():
        raise Refusal(f"{src.name}: that file is not there as a plain file.")
    if dest.is_symlink():
        raise Refusal(f"{dest.name} is a link, so Studio will not write through it.")
    if src.resolve() == dest.resolve(strict=False):
        raise Refusal("The converted track cannot replace its own source.")
    _check_destination(dest, options.overwrite)
    filt, duration = _build_filter(src, options, probe_duration(src))
    loop_points = _loop_samples(loop, duration) if loop is not None else None
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Not an .adx name: a crash must not leave a listable-looking track
    # in the library. The format is stated instead of inferred.
    scratch = dest.parent / f".encore-studio-convert-{uuid.uuid4().hex}.tmp"
    try:
        _run_with_progress(
            [_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
             "-vn", "-af", filt, "-ar", str(RATE), "-ac", "2",
             "-c:a", "adpcm_adx", "-f", "adx", str(scratch)],
            duration, progress_callback, cancel_event, on_stalled=on_stalled)
        if cancel_event is not None and cancel_event.is_set():
            # Cancel asked after FFmpeg's last progress line still counts.
            raise Refusal("Conversion was cancelled. No track was written.",
                          code="cancelled")
        if loop_points is not None:
            _apply_loop(scratch, *loop_points)
        result = verify_adx(scratch)
        if not result.ok:
            raise Refusal(f"Converted output failed Studio's own check: {result.reason}.")
        if loop_points is not None and result.info.loop is None:
            raise Refusal("The converted track lost its loop, so it was not kept.")
        note = _vgm_loop_gate(scratch, result.info.loop) \
            if loop_points is not None else None
        _commit(scratch, dest, options.overwrite)
    finally:
        if scratch.exists():
            scratch.unlink()
    if loop_points is not None:
        return ConvertResult(dest, True, (LOOP_UNTESTED_NOTE, note),
                             result.reason)
    return ConvertResult(dest, False, _warnings(options), result.reason)


def convert_track_no_loop(source: str | Path, destination: str | Path,
                          options: ConvertOptions | None = None,
                          acknowledge_no_loop: bool = False,
                          progress_callback=None,
                          cancel_event=None) -> ConvertResult:
    """The play-once conversion, kept for existing callers."""
    if not acknowledge_no_loop:
        raise Refusal("FFmpeg output has no loop points. " + NO_LOOP_WARNING +
                      " Confirm the no-loop mode to continue.",
                      code="no_loop_not_acknowledged")
    return convert_track(source, destination, options, None, True,
                         progress_callback, cancel_event)


JOINED_UNTESTED_NOTE = (
    "A joined track is one menu entry in Encore: the songs play as one, "
    "with no skip inside it. Joined tracks longer than a few minutes have "
    "not been played on a Switch by Studio's makers yet.")


def render_joined_track(sources: list[str | Path], destination: str | Path,
                        crossfade_seconds: float = 4.0,
                        loop: bool = False,
                        overwrite: bool = False,
                        progress_callback=None,
                        cancel_event=None, on_stalled=None) -> ConvertResult:
    """Render two or more songs into one crossfaded ADX in the library.

    Every source is decoded by FFmpeg (ADX tracks included), joined with
    a real crossfade, and written as one track that plays once by
    default (the row 91 gate: Loop is a choice, never the default). A missing or unreadable song refuses the whole join with
    its name. The result is capped at MAX_JOINED_SECONDS."""
    srcs = [Path(x) for x in sources]
    if len(srcs) < 2:
        raise Refusal("A joined track needs at least two songs.")
    if len(srcs) > MAX_JOINED_SONGS:
        raise Refusal(f"A joined track can hold up to {MAX_JOINED_SONGS} songs.")
    if (not isinstance(crossfade_seconds, (int, float)) or
            not math.isfinite(crossfade_seconds) or not 0 <= crossfade_seconds <= 12):
        raise Refusal("The crossfade must be between 0 and 12 seconds.")
    dest = Path(destination)
    if dest.is_symlink():
        raise Refusal(f"{dest.name} is a link, so Studio will not write through it.")
    _check_destination(dest, overwrite)
    for src in srcs:
        if src.is_symlink() or not src.is_file():
            raise Refusal(f"{src.name}: that song is not there as a plain "
                          "file, so nothing was joined.")
        if src.resolve() == dest.resolve(strict=False):
            raise Refusal("A joined track cannot replace one of its own songs.")
    durations = []
    for src in srcs:
        d = probe_duration(src)
        if d < crossfade_seconds + 0.5:
            raise Refusal(f"{src.name} is too short for a {crossfade_seconds:g} "
                          "second crossfade, so nothing was joined.")
        durations.append(d)
    total = sum(durations) - crossfade_seconds * (len(srcs) - 1)
    if total > MAX_JOINED_SECONDS:
        raise Refusal(f"Those songs come to {total / 60:.1f} minutes joined. "
                      f"A joined track can be up to {MAX_JOINED_SECONDS // 60} "
                      "minutes for now, so nothing was joined.",
                      code="joined_too_long")
    args = [_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y"]
    for src in srcs:
        args += ["-i", str(src)]
    prep = "".join(f"[{i}:a:0]aresample={RATE},aformat=sample_fmts=fltp:"
                   f"channel_layouts=stereo[s{i}];" for i in range(len(srcs)))
    chain, last = "", "s0"
    for i in range(1, len(srcs)):
        out = f"j{i}"
        if crossfade_seconds > 0:
            chain += f"[{last}][s{i}]acrossfade=d={crossfade_seconds}:c1=tri:c2=tri[{out}];"
        else:
            chain += f"[{last}][s{i}]concat=n=2:v=0:a=1[{out}];"
        last = out
    graph = (prep + chain).rstrip(";")
    dest.parent.mkdir(parents=True, exist_ok=True)
    scratch = dest.parent / f".encore-studio-join-{uuid.uuid4().hex}.tmp"
    try:
        _run_with_progress(args + ["-filter_complex", graph, "-map", f"[{last}]",
                                   "-ar", str(RATE), "-ac", "2", "-c:a", "adpcm_adx",
                                   "-f", "adx", str(scratch)],
                           total, progress_callback, cancel_event,
                           on_stalled=on_stalled)
        if cancel_event is not None and cancel_event.is_set():
            raise Refusal("Joining was cancelled. No track was written.",
                          code="cancelled")
        if loop:
            _apply_loop(scratch, 0, None)
        result = verify_adx(scratch)
        if not result.ok:
            raise Refusal(f"The joined track failed Studio's own check: {result.reason}.")
        if loop and result.info.loop is None:
            raise Refusal("The joined track lost its loop, so it was not kept.")
        gate_note = _vgm_loop_gate(scratch, result.info.loop) if loop else None
        _commit(scratch, dest, overwrite)
    finally:
        if scratch.exists():
            scratch.unlink()
    notes = (JOINED_UNTESTED_NOTE,) + ((LOOP_UNTESTED_NOTE, gate_note)
                                       if loop else (NO_LOOP_WARNING,))
    return ConvertResult(dest, loop, notes, result.reason)


def render_mix_no_loop(sources: list[str | Path], destination: str | Path,
                       crossfade_seconds: float = 4.0,
                       options: ConvertOptions | None = None,
                       acknowledge_no_loop: bool = False) -> ConvertResult:
    """Older name for a joined track that plays once."""
    if not acknowledge_no_loop:
        raise Refusal("A joined track without a loop plays once. " + NO_LOOP_WARNING +
                      " Confirm the play-once mode to continue.",
                      code="no_loop_not_acknowledged")
    return render_joined_track(sources, destination, crossfade_seconds, loop=False,
                               overwrite=(options or ConvertOptions()).overwrite)
