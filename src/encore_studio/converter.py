"""Converter boundary: FFmpeg preparation, labelled no-loop output, and
a gated looping encoder stage.

FFmpeg cannot write looping ADX. Its ADX encoder writes no loop fields,
so FFmpeg output here is an explicit no-loop mode only: the track plays
once, then silence. Looping needs VGAudioCli (primary) or radx after
FFmpeg. This module never downloads binaries, never runs an unknown
encoder, never uses a CRI SDK tool, and never forges or patches loop
headers. Until a looping encoder is configured, hash verified, and its
command line and output are proven, that stage refuses clearly.

V1 has no loudness control and makes no loudness claim. The private
loudnorm prototype below is uncalled history, with a placeholder value
that was never calibrated by ear and is not a game-mix target. Joined
tracks are likewise gated whole in v1 (see render_mix_no_loop); the
private render prototype is not part of the v1 API.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .adx import NO_LOOP_WARNING, RATE, track_name_problem, verify_adx
from .common import (JOINED_TRACKS_GATED, GatedRefusal, Refusal,
                     conflict_key, sha256_file)

_PLACEHOLDER_LUFS_PROTOTYPE = -14.0  # uncalled, uncalibrated, not a v1 control
LOOPING_ENCODERS = ("VGAudioCli", "radx_encode", "radx")


@dataclass(frozen=True)
class ConvertOptions:
    trim_start: float = 0.0
    trim_end: float | None = None
    fade_in: float = 0.0
    fade_out: float = 0.0
    overwrite: bool = False


@dataclass(frozen=True)
class ConvertResult:
    path: Path
    looping: bool
    warnings: tuple[str, ...]
    verify_reason: str


_ffmpeg_override: Path | None = None


def find_ffmpeg() -> str | None:
    global _ffmpeg_override
    if _ffmpeg_override is not None:
        if _ffmpeg_override.is_file():
            return str(_ffmpeg_override)
        # The picked file is gone (moved, drive unplugged, deleted):
        # drop the pick rather than report or run a path that is not
        # there, and fall back to PATH. Validation ran when the pick
        # was made; existence is re-checked on every lookup.
        _ffmpeg_override = None
    return shutil.which("ffmpeg")


def ffmpeg_override() -> Path | None:
    """The user's current pick, or None. Lets the UI say honestly that
    an earlier pick is still in use when a new pick is refused."""
    return _ffmpeg_override


def set_ffmpeg_path(path: str | Path) -> FfmpegStatus:
    """Use an FFmpeg executable the user picked themselves (Dec 17
    supply call: v1 bundles no FFmpeg; PATH or a user-picked file).
    The pick is verified by running its -version before anything else
    uses it, and a pick that does not answer like FFmpeg is refused
    and not kept. Nothing is downloaded and nothing is searched."""
    global _ffmpeg_override
    p = Path(path)
    if not p.is_file():
        raise Refusal("That FFmpeg file is not there, so Studio will not "
                      "use it.", code="no_ffmpeg")
    if not p.name.casefold().startswith("ffmpeg"):
        raise Refusal("That file is not named like FFmpeg, so Studio will "
                      "not run it as FFmpeg.", code="no_ffmpeg")
    try:
        result = subprocess.run([str(p), "-hide_banner", "-version"],
                                capture_output=True, text=True, timeout=15,
                                stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Refusal(f"Studio could not run that file as FFmpeg ({exc}), "
                      "so it will not use it.", code="no_ffmpeg")
    first = (result.stdout or "").splitlines()
    if result.returncode != 0 or not first or \
            not first[0].startswith("ffmpeg version"):
        raise Refusal("That file did not answer like FFmpeg, so Studio "
                      "will not use it.", code="no_ffmpeg")
    _ffmpeg_override = p
    return ffmpeg_status()


def clear_ffmpeg_path() -> None:
    global _ffmpeg_override
    _ffmpeg_override = None


@dataclass(frozen=True)
class FfmpegStatus:
    available: bool
    path: str | None
    detail: str
    looping_available: bool = False


def ffmpeg_status() -> FfmpegStatus:
    """The Convert screen state, before any file is chosen. FFmpeg from
    PATH or a file the user picked: Studio bundles no FFmpeg, downloads
    nothing, and looping stays gated whatever is found."""
    path = find_ffmpeg()
    if path is None:
        return FfmpegStatus(
            False, None,
            "FFmpeg was not found on this PC. Encore Studio needs FFmpeg "
            "for conversion, does not bundle one and does not download "
            "it for you. If you have FFmpeg, choose its file here. "
            "Staging finished ADX tracks still works without it.")
    picked = _ffmpeg_override is not None
    return FfmpegStatus(
        True, path,
        ("FFmpeg is the file you picked. " if picked else
         "FFmpeg is on this PC. ") +
        "Its ADX has no loop points: a converted "
        "track plays once, then silence. Looping stays gated until a "
        "verified looping encoder is proven.")


@dataclass(frozen=True)
class AudioProbe:
    path: Path
    name: str
    size: int
    duration_seconds: float


def encoder_status() -> dict:
    """What is on PATH. Presence is not verification."""
    found = {name: shutil.which(name) for name in LOOPING_ENCODERS}
    return {"ffmpeg": find_ffmpeg(), "looping_on_path": found,
            "looping_verified": False,
            "note": ("A looping encoder on PATH is not a verified encoder. "
                     "Looping output stays gated until one is configured, "
                     "hash verified, and proven.")}


@dataclass(frozen=True)
class LoopingEncoderConfig:
    kind: str  # "vgaudio" or "radx"
    path: Path
    sha256: str


def encode_looping_adx(prepared_wav: str | Path, destination: str | Path,
                       loop_start_samples: int, loop_end_samples: int | None = None,
                       config: LoopingEncoderConfig | None = None) -> ConvertResult:
    """Pluggable gated stage. Refuses until a verified encoder exists.

    The interface is fixed now (prepared 44100 Hz stereo WAV in, loop
    points in samples on that timeline, verified ADX out) so a proven
    VGAudioCli or radx stage can slot in without changing callers. No
    command line is guessed here.
    """
    if config is None:
        status = encoder_status()
        present = [n for n, p in status["looping_on_path"].items() if p]
        detail = (f"Found on PATH but not verified: {', '.join(present)}. "
                  if present else "No VGAudioCli or radx was found on PATH. ")
        raise GatedRefusal(
            "Looping ADX is not available in this build. FFmpeg cannot write "
            "loop points, and Studio will not forge a loop header. " + detail +
            "Looping needs a configured, hash verified VGAudioCli (primary) "
            "or radx, proven end to end. The labelled no-loop mode works now: "
            "the track plays once, then silence.")
    if config.kind not in ("vgaudio", "radx"):
        raise GatedRefusal(f"Unknown looping encoder kind: {config.kind}. "
                           "Only VGAudioCli or radx are planned.")
    if not Path(config.path).is_file():
        raise GatedRefusal("The configured looping encoder is not there, so "
                           "looping output is refused.")
    if sha256_file(Path(config.path)) != config.sha256.lower():
        raise GatedRefusal("The configured looping encoder does not match its "
                           "recorded SHA-256, so Studio will not run it.")
    raise GatedRefusal(
        "A looping encoder is configured and matches its hash, but its "
        "command line, header version choice and loop seam have not been "
        "proven for Encore yet, so this build still refuses to run it. "
        "That proof is a named gate, not a guess.")


def _ffmpeg() -> str:
    path = find_ffmpeg()
    if not path:
        raise Refusal("FFmpeg was not found. Encore Studio needs FFmpeg for "
                      "conversion and does not download it for you.",
                      code="no_ffmpeg")
    return path


def _run(args: list[str]) -> subprocess.CompletedProcess:
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode != 0:
        tail = "\n".join(result.stderr.splitlines()[-8:])
        raise Refusal(f"FFmpeg failed:\n{tail}", code="ffmpeg_failed")
    return result


def probe_duration(path: str | Path) -> float:
    result = subprocess.run([_ffmpeg(), "-hide_banner", "-i", str(path)],
                            capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", result.stderr)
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


def _run_with_progress(args, duration, progress_callback, cancel_event):
    """Real FFmpeg progress and cancel, through -progress.

    progress_callback gets a fraction from the encoded timeline,
    never a time-remaining guess. cancel_event is any object with
    is_set(); when set, FFmpeg is terminated and the caller removes
    its own scratch file, so no partial track is left at the target.
    """
    if cancel_event is not None and cancel_event.is_set():
        raise Refusal("Conversion was cancelled before it started. "
                      "Nothing was written.", code="cancelled")
    # stderr goes to a scratch file, never a pipe nobody drains while
    # stdout is read: a chatty FFmpeg error stream would fill the pipe
    # and deadlock the conversion (and its cancel) outright.
    err = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(args + ["-progress", "pipe:1", "-nostats"],
                            stdout=subprocess.PIPE, stderr=err,
                            text=True)
    def notify(value):
        if progress_callback is not None:
            try:
                progress_callback(value)
            except Exception:
                pass  # progress is a courtesy, never a conversion input
    try:
        for line in proc.stdout:
            if cancel_event is not None and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                raise Refusal("Conversion was cancelled. No track was "
                              "written.", code="cancelled")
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
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        raise
    finally:
        proc.stdout.close()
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


def convert_track_no_loop(source: str | Path, destination: str | Path,
                          options: ConvertOptions | None = None,
                          acknowledge_no_loop: bool = False,
                          progress_callback=None,
                          cancel_event=None) -> ConvertResult:
    """Explicit no-loop conversion into a scratch file beside the
    target, verified, then committed without clobbering unless
    overwrite was chosen. A cancel or failure leaves no partial track
    at the target. This is a PC conversion, not a journalled card
    change; staging the result goes through the install Review."""
    if not acknowledge_no_loop:
        raise Refusal("FFmpeg output has no loop points. " + NO_LOOP_WARNING +
                      " Confirm the no-loop mode to continue.",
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
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Not an .adx name: a crash must not leave a listable-looking track
    # in the library. The format is stated instead of inferred.
    scratch = dest.parent / f".encore-studio-convert-{uuid.uuid4().hex}.tmp"
    try:
        _run_with_progress(
            [_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
             "-vn", "-af", filt, "-ar", str(RATE), "-ac", "2",
             "-c:a", "adpcm_adx", "-f", "adx", str(scratch)],
            duration, progress_callback, cancel_event)
        if cancel_event is not None and cancel_event.is_set():
            # Cancel asked after FFmpeg's last progress line still counts.
            raise Refusal("Conversion was cancelled. No track was written.",
                          code="cancelled")
        result = verify_adx(scratch)
        if not result.ok:
            raise Refusal(f"Converted output failed Studio's own check: {result.reason}.")
        _check_destination(dest, options.overwrite)  # folded race, again
        if options.overwrite:
            os.replace(scratch, dest)
        else:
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
                with open(scratch, "rb") as a, open(dest, "xb") as b:
                    shutil.copyfileobj(a, b)
                    b.flush()
                    os.fsync(b.fileno())
    finally:
        if scratch.exists():
            scratch.unlink()
    return ConvertResult(dest, False, _warnings(options), result.reason)


def render_mix_no_loop(sources: list[str | Path], destination: str | Path,
                       crossfade_seconds: float = 4.0,
                       options: ConvertOptions | None = None,
                       acknowledge_no_loop: bool = False) -> ConvertResult:
    """V1 joined-track render path: refuses, always, before any check
    that could imply a usable length. No bound is proven, so none is
    stated. The prototype below stays private history."""
    raise GatedRefusal(JOINED_TRACKS_GATED)


def _render_mix_no_loop_prototype(sources: list[str | Path], destination: str | Path,
                       crossfade_seconds: float = 4.0,
                       options: ConvertOptions | None = None,
                       acknowledge_no_loop: bool = False) -> ConvertResult:
    """Internal prototype only, not v1: one rendered crossfaded ADX.

    Unproven on hardware at any claimed bound. No v1 caller reaches it.
    """
    if not acknowledge_no_loop:
        raise Refusal("A rendered FFmpeg mix has no loop points. " + NO_LOOP_WARNING +
                      " Confirm the no-loop mode to continue.",
                      code="no_loop_not_acknowledged")
    if len(sources) < 2:
        raise Refusal("A rendered mix needs at least two tracks.")
    options = options or ConvertOptions()
    dest = Path(destination)
    _check_destination(dest, options.overwrite)
    plain = ConvertOptions()
    with tempfile.TemporaryDirectory() as td:
        wavs = []
        for i, raw in enumerate(sources):
            w = Path(td) / f"{i:02d}.wav"
            prepare_wav(raw, w, plain)
            wavs.append(w)
        current = wavs[0]
        for i, w in enumerate(wavs[1:], 1):
            nxt = Path(td) / f"mix{i}.wav"
            _run([_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
                  "-i", str(current), "-i", str(w), "-filter_complex",
                  f"[0][1]acrossfade=d={crossfade_seconds}:c1=tri:c2=tri",
                  "-ar", str(RATE), "-ac", "2", str(nxt)])
            current = nxt
        dest.parent.mkdir(parents=True, exist_ok=True)
        _run([_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
              "-i", str(current), "-vn", "-ar", str(RATE), "-ac", "2",
              "-c:a", "adpcm_adx", str(dest)])
    result = verify_adx(dest)
    if not result.ok:
        raise Refusal(f"Rendered mix failed Studio's own check: {result.reason}.")
    warnings = _warnings(options) + (
        "A long rendered mix has not been proven on hardware yet. Custom "
        "tracks ride a carrier stream, and a file longer than that carrier "
        "is an open gate, so no length is promised.",
        "One stream means no skip, exclude or per-song name inside the mix.",
    )
    return ConvertResult(dest, False, warnings, result.reason)
