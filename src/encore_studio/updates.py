"""Click-only check for a newer Encore Studio release (Phase 5).

The player asks, Studio answers: this module is only ever called from
the header's "Check for updates" click. Nothing here runs at startup,
on a timer, or in the background, and the check sends nothing but the
one HTTPS request itself: no credentials, no identifiers, no
telemetry, and the answer is kept only in memory for the session.
Nothing is downloaded; when a newer release exists the player is
handed that release's page and downloads it themselves, exactly as
the About page's manual instructions describe.

Transport mirrors the tools installer (tools.py): urllib, a guarded
redirect handler, a short timeout, and a check that the response
really landed on a trusted host. The host set differs from the tools
installer's on purpose: the releases list lives on api.github.com,
which is not a release-asset host, so this check trusts exactly
api.github.com (the request) and github.com (redirects and the
release pages it hands back). The tools set in tools.ALLOWED_HOSTS
is unchanged.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request

from . import __version__

# The check's own guarded host set (see the module docstring for why
# this is not tools.ALLOWED_HOSTS).
UPDATE_HOSTS = frozenset({"api.github.com", "github.com"})

RELEASES_URL = ("https://api.github.com/repos/Eladerino/encore-studio"
                "/releases?per_page=100")
TIMEOUT_SECONDS = 10
MAX_REPLY_BYTES = 2_000_000


class UpdateCheckError(Exception):
    """The check could not be completed. The UI shows one plain line
    for every failure shape; a failed check is never an up-to-date
    answer."""


def parse_version(text) -> tuple[int, ...] | None:
    """The numeric parts of a version or tag ("v0.1.10" -> (0, 1, 10)),
    or None when the text is not a plain numeric version. A suffix
    after - or + is not part of the numeric compare."""
    if not isinstance(text, str):
        return None
    core = text.strip().lstrip("vV").split("-", 1)[0].split("+", 1)[0]
    parts = core.split(".")
    if not parts or any(not (p.isascii() and p.isdigit()) for p in parts):
        return None
    return tuple(int(p) for p in parts)


def _newer(candidate: tuple[int, ...], current: tuple[int, ...]) -> bool:
    """Numeric tuple compare, padded: 0.1.10 > 0.1.9, 0.2 == 0.2.0."""
    width = max(len(candidate), len(current))
    return (candidate + (0,) * (width - len(candidate))
            > current + (0,) * (width - len(current)))


class _GuardedRedirects(urllib.request.HTTPRedirectHandler):
    """Refuse any redirect to a host outside UPDATE_HOSTS, mirroring
    tools._GuardedRedirects for this check's own host set."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        host = urllib.request.urlparse(newurl).hostname or ""
        if host not in UPDATE_HOSTS:
            raise UpdateCheckError(
                "the update check was redirected to "
                f"{host or 'an unnamed host'}, which Studio does "
                "not trust")
        return super().redirect_request(req, fp, code, msg, headers,
                                        newurl)


def _default_opener(url: str):
    opener = urllib.request.build_opener(_GuardedRedirects())
    request = urllib.request.Request(
        url, headers={"User-Agent": "Encore-Studio"})
    return opener.open(request, timeout=TIMEOUT_SECONDS)


def fetch_releases(opener=None) -> list:
    """One GET of the releases list. Any failure (offline, timeout,
    HTTP error, a reply that is not a JSON list of releases) raises
    UpdateCheckError; nothing is retried."""
    host = urllib.request.urlparse(RELEASES_URL).hostname or ""
    if host not in UPDATE_HOSTS:
        raise UpdateCheckError("the update address is not trusted")
    try:
        response = (opener or _default_opener)(RELEASES_URL)
    except UpdateCheckError:
        raise
    except Exception as exc:
        raise UpdateCheckError(f"the update check failed: {exc}")
    try:
        final = response.geturl() if hasattr(response, "geturl") \
            else RELEASES_URL
        if (urllib.request.urlparse(final).hostname or "") \
                not in UPDATE_HOSTS:
            raise UpdateCheckError(
                "the update check landed on an untrusted host")
        body = response.read(MAX_REPLY_BYTES + 1)
    except UpdateCheckError:
        raise
    except Exception as exc:
        raise UpdateCheckError(f"the update check failed: {exc}")
    finally:
        try:
            response.close()
        except Exception:
            pass
    if len(body) > MAX_REPLY_BYTES:
        raise UpdateCheckError("the update reply was too large")
    try:
        data = json.loads(body.decode("utf-8"))
    except Exception:
        raise UpdateCheckError("the update reply could not be read")
    if not isinstance(data, list) or \
            any(not isinstance(item, dict) for item in data):
        raise UpdateCheckError("the update reply could not be read")
    return data


RELEASE_PAGE_PREFIX = "/Eladerino/encore-studio/releases/"


def _is_release_page(url) -> bool:
    """Only a release page of Studio's own repository, over https on
    github.com itself, is ever handed to the browser (Claude ruling,
    Sheet row 566): never api.github.com, never another repository."""
    if not isinstance(url, str):
        return False
    parts = urllib.parse.urlsplit(url)
    return (parts.scheme == "https" and parts.hostname == "github.com"
            and parts.port is None and not parts.username
            and parts.path.startswith(RELEASE_PAGE_PREFIX))


def find_update(releases: list, current: str | None = None) -> dict | None:
    """The newest release that counts for this build, or None.

    Drafts never count. Pre-releases count only when the running
    build is itself a pre-release, decided from the list itself: the
    release whose tag matches the running version is marked
    pre-release. A build with no matching release (a dev or source
    run) is not a pre-release build, so pre-releases do not count
    for it. Versions compare numerically, and only a strictly newer
    release counts.
    """
    current = __version__ if current is None else current
    cur = parse_version(current)
    if cur is None:
        raise UpdateCheckError(
            f"the running version {current!r} could not be read")
    running_pre = any(
        parse_version(rel.get("tag_name")) == cur
        and bool(rel.get("prerelease"))
        for rel in releases)
    best = None
    for rel in releases:
        if rel.get("draft"):
            continue
        if rel.get("prerelease") and not running_pre:
            continue
        parsed = parse_version(rel.get("tag_name"))
        if parsed is None or not _newer(parsed, cur):
            continue
        url = rel.get("html_url")
        if not _is_release_page(url):
            continue
        if best is None or _newer(parsed, best[0]):
            best = (parsed, rel)
    if best is None:
        return None
    rel = best[1]
    return {"version": rel["tag_name"].strip().lstrip("vV"),
            "tag": rel["tag_name"], "url": rel["html_url"]}


def check_for_update(opener=None, current: str | None = None) -> dict | None:
    """Fetch the releases list once and answer: the update dict from
    find_update, or None when this build is up to date. Raises
    UpdateCheckError on any failure."""
    return find_update(fetch_releases(opener), current)
