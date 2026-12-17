"""Internal prototype only, not v1 and not exported by the package.

One plain-text mix.txt (jsrf-mix 1) as the source of truth.

Rendered crossfaded ADX works in principle today, subject to an unproven
long stream hardware gate. Native mix folders need playlist stages A to
C in Encore first, so a folder here is a Studio bundle and a recipe, not
an in-game playlist. Zip is transport only. A corrupt or missing track
refuses the whole mix, with the track and reason named.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .adx import track_name_problem, verify_adx
from .common import Refusal, conflict_key

MAX_MIX_TRACKS = 256
MAX_MANIFEST_BYTES = 256 * 1024


@dataclass
class MixTrack:
    file: str
    title: str = ""
    artist: str = ""
    duration_ms: int | None = None
    extra: dict = field(default_factory=dict)


@dataclass
class MixManifest:
    name: str
    kind: str = "pack"
    order: str = "listed"
    tracks: list[MixTrack] = field(default_factory=list)
    extra: dict = field(default_factory=dict)


def write_mix_manifest(manifest: MixManifest, path: str | Path) -> Path:
    lines = ["jsrf-mix 1", f"name={manifest.name}", f"kind={manifest.kind}",
             f"order={manifest.order}",
             "# Made with Encore Studio from the user's own files.",
             "# Share the recipe, not other people's music."]
    for key, value in manifest.extra.items():
        lines.append(f"{key}={value}")
    for t in manifest.tracks:
        lines += ["", "[track]", f"file={t.file}"]
        if t.title:
            lines.append(f"title={t.title}")
        if t.artist:
            lines.append(f"artist={t.artist}")
        if t.duration_ms is not None:
            lines.append(f"duration_ms={t.duration_ms}")
        for key, value in t.extra.items():
            lines.append(f"{key}={value}")
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def parse_mix_manifest(path: str | Path) -> MixManifest:
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise Refusal(f"Cannot read {p.name} ({exc.strerror or exc}).")
    if len(raw) > MAX_MANIFEST_BYTES:
        raise Refusal(f"{p.name} is far too large to be a mix list.")
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        raise Refusal(f"{p.name} is not plain UTF-8 text.")
    if not lines or not lines[0].startswith("jsrf-mix "):
        raise Refusal(f"{p.name} does not start with a jsrf-mix version line.")
    version = lines[0].split(None, 1)[1].strip()
    if version != "1":
        raise Refusal(f"This mix is jsrf-mix {version}, which needs a newer "
                      "Studio. It was not guessed at.", code="mix_version")
    manifest = MixManifest(name="")
    current: MixTrack | None = None
    for line in lines[1:]:
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if text == "[track]":
            current = MixTrack(file="")
            manifest.tracks.append(current)
            continue
        if "=" not in text:
            raise Refusal(f"{p.name}: a line Studio cannot read: {text!r}")
        key, value = (x.strip() for x in text.split("=", 1))
        if current is None:
            if key == "name":
                manifest.name = value
            elif key == "kind":
                manifest.kind = value
            elif key == "order":
                manifest.order = value
            else:
                manifest.extra[key] = value  # unknown keys are kept, not fatal
        else:
            if key == "file":
                current.file = value
            elif key == "title":
                current.title = value
            elif key == "artist":
                current.artist = value
            elif key == "duration_ms":
                try:
                    current.duration_ms = int(value)
                except ValueError:
                    raise Refusal(f"{p.name}: duration_ms is not a number ({value!r}).")
            else:
                current.extra[key] = value
    if not manifest.name:
        raise Refusal(f"{p.name} does not name the mix.")
    if not manifest.tracks:
        raise Refusal(f"{p.name} lists no tracks.")
    if len(manifest.tracks) > MAX_MIX_TRACKS:
        raise Refusal(f"{p.name} lists more than {MAX_MIX_TRACKS} tracks.")
    seen: dict[str, str] = {}
    for t in manifest.tracks:
        if not t.file or "/" in t.file or "\\" in t.file or t.file in (".", ".."):
            raise Refusal(f"{p.name}: track files are bare names in the mix "
                          f"folder, not paths ({t.file!r}).")
        problem = track_name_problem(t.file)
        if problem:
            raise Refusal(f"{p.name}: {t.file}: {problem}.")
        key = conflict_key(t.file)
        if key in seen:
            raise Refusal(f"{p.name}: {t.file} and {seen[key]} are the same "
                          "name on a card.")
        seen[key] = t.file
    return manifest


def validate_mix_folder(folder: str | Path) -> MixManifest:
    """Refuse the whole mix, by name, if any listed track is bad."""
    d = Path(folder)
    manifest = parse_mix_manifest(d / "mix.txt")
    for t in manifest.tracks:
        track = d / t.file
        if not track.is_file():
            raise Refusal(
                f"The mix {manifest.name!r} was refused whole: {t.file} is "
                "missing. Studio does not silently shorten a mix.",
                code="mix_missing_track")
        result = verify_adx(track)
        if not result.ok:
            raise Refusal(
                f"The mix {manifest.name!r} was refused whole: {t.file}: "
                f"{result.reason}.", code="mix_corrupt_track")
        if t.duration_ms is not None and result.info is not None:
            actual = int(result.info.duration_seconds * 1000)
            if abs(actual - t.duration_ms) > 2000:
                raise Refusal(
                    f"The mix {manifest.name!r} was refused whole: {t.file} "
                    f"runs about {actual} ms, but mix.txt says "
                    f"{t.duration_ms} ms, so the list and the folder do not "
                    "belong together.", code="mix_duration")
    return manifest
