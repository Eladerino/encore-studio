"""Tools setup (plan Dec 19, 2026): settings file, tool registry,
pinned installer and the vgmstream loop check. Host tests, no network:
downloads are served by a fake opener from local zips, and probes are
faked except where a POSIX shell script can stand in for a tool."""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from encore_studio import settings as studio_settings
from encore_studio import tools
from encore_studio.common import Refusal


def fake_probe(name, path, timeout=None, deadline=None):
    """A tool answers if its file starts with the tool stem and does
    not carry the BADPROBE marker."""
    p = Path(path)
    if not p.name.casefold().startswith(tools._STEMS[name]):
        return None
    try:
        head = p.read_bytes()[:128]
    except OSError:
        return None
    if b"BADPROBE" in head:
        return None
    return "9.9-test"


def make_zip(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def pin_for(name: str, data: bytes, exe: str, licence_file: str,
            version: str = "v1") -> dict:
    return {name: {"version": version, "asset": "tool.zip",
                   "url": "https://github.com/test/test/releases/"
                          "download/v1/tool.zip",
                   "size": len(data),
                   "sha256": hashlib.sha256(data).hexdigest(),
                   "exe": exe, "licence": "Test licence",
                   "licence_file": licence_file}}


class FakeResponse:
    def __init__(self, data: bytes, url: str):
        self._buf = io.BytesIO(data)
        self._url = url

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def geturl(self) -> str:
        return self._url

    def close(self):
        pass


def opener_for(data: bytes, final_url: str | None = None):
    def open_it(url):
        return FakeResponse(data, final_url or url)
    return open_it


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.path = Path(self.td.name) / "settings.json"

    def tearDown(self):
        self.td.cleanup()

    def test_round_trip(self):
        studio_settings.set_tool_path("ffmpeg", "/somewhere/ffmpeg",
                                      self.path)
        self.assertEqual(studio_settings.tool_path("ffmpeg", self.path),
                         "/somewhere/ffmpeg")
        studio_settings.set_installed_record(
            "vgmstream", {"version": "r1", "path": "/x/vgmstream-cli",
                          "sha256": "a" * 64}, self.path)
        record = studio_settings.installed_record("vgmstream", self.path)
        self.assertEqual(record["version"], "r1")

    def test_missing_file_is_defaults(self):
        data = studio_settings.load_settings(self.path)
        self.assertIsNone(data["tools"]["ffmpeg"]["path"])
        self.assertFalse(data["tools"]["setup_prompt_seen"])

    def test_corrupt_file_is_defaults(self):
        self.path.write_text("{not json", encoding="utf-8")
        data = studio_settings.load_settings(self.path)
        self.assertIsNone(data["tools"]["vgmstream"]["path"])
        self.path.write_text('["a", "list"]', encoding="utf-8")
        self.assertFalse(studio_settings.setup_prompt_seen(self.path))

    def test_atomic_write_leaves_one_valid_file(self):
        studio_settings.mark_setup_prompt_seen(self.path)
        self.assertTrue(studio_settings.setup_prompt_seen(self.path))
        leftovers = [p.name for p in self.path.parent.iterdir()]
        self.assertEqual(leftovers, ["settings.json"])
        json.loads(self.path.read_text(encoding="utf-8"))


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        base = Path(self.td.name)
        self.settings_file = base / "settings.json"
        self.root = base / "tools"
        self.pick = base / "mine" / "ffmpeg"
        self.pick.parent.mkdir()
        self.pick.write_bytes(b"FAKE ffmpeg")
        installed = self.root / "ffmpeg" / "v1"
        installed.mkdir(parents=True)
        (installed / "ffmpeg").write_bytes(b"FAKE ffmpeg")
        self.bindir = base / "bin"
        self.bindir.mkdir()
        # shutil.which on Windows only finds names with a PATHEXT suffix
        on_path = self.bindir / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        on_path.write_bytes(b"FAKE ffmpeg")
        on_path.chmod(0o755)  # shutil.which only finds executables
        patcher = mock.patch.object(tools, "_probe", fake_probe)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.td.cleanup()

    def test_settings_pick_wins(self):
        studio_settings.set_tool_path("ffmpeg", str(self.pick),
                                      self.settings_file)
        status = tools.find_tool("ffmpeg", self.settings_file, self.root)
        self.assertTrue(status.ok)
        self.assertEqual(status.source, "your file")

    def test_tools_folder_beats_path(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.bindir)}):
            status = tools.find_tool("ffmpeg", self.settings_file,
                                     self.root)
        self.assertEqual(status.source, "Studio's tools folder")

    def test_path_is_last(self):
        empty_root = Path(self.td.name) / "empty"
        with mock.patch.dict(os.environ, {"PATH": str(self.bindir)}):
            status = tools.find_tool("ffmpeg", self.settings_file,
                                     empty_root)
        self.assertEqual(status.source, "PATH")

    def test_failed_probe_falls_through(self):
        self.pick.write_bytes(b"BADPROBE ffmpeg")
        studio_settings.set_tool_path("ffmpeg", str(self.pick),
                                      self.settings_file)
        status = tools.find_tool("ffmpeg", self.settings_file, self.root)
        self.assertEqual(status.source, "Studio's tools folder")

    def test_missing_pick_falls_through(self):
        studio_settings.set_tool_path("ffmpeg", str(self.pick),
                                      self.settings_file)
        self.pick.unlink()
        status = tools.find_tool("ffmpeg", self.settings_file, self.root)
        self.assertTrue(status.ok)
        self.assertNotEqual(status.source, "your file")

    def test_nothing_found(self):
        empty_root = Path(self.td.name) / "empty2"
        with mock.patch.dict(os.environ, {"PATH": str(self.td.name)}):
            status = tools.find_tool("vgmstream", self.settings_file,
                                     empty_root)
        self.assertFalse(status.ok)


@unittest.skipIf(os.name == "nt", "POSIX shell script tools")
class RealProbeTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def _script(self, name: str, body: str) -> Path:
        p = self.root / name
        p.write_text(body)
        p.chmod(0o755)
        return p

    def test_ffmpeg_probe_and_name_check(self):
        good = self._script("ffmpeg", "#!/bin/sh\necho 'ffmpeg version "
                                      "7.1-test'\n")
        self.assertEqual(tools._probe("ffmpeg", good), "7.1-test")
        wrong = self._script("notffmpeg", "#!/bin/sh\necho 'ffmpeg "
                                          "version 7.1-test'\n")
        self.assertIsNone(tools._probe("ffmpeg", wrong))

    def test_vgmstream_probe_reads_version(self):
        fake = self._script("vgmstream-cli",
                            "#!/bin/sh\necho 'vgmstream-cli r2168 - "
                            "usage'\n")
        self.assertEqual(tools._probe("vgmstream", fake), "r2168")


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        base = Path(self.td.name)
        self.settings_file = base / "settings.json"
        self.root = base / "tools"
        patcher = mock.patch.object(tools, "_probe", fake_probe)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.good_zip = make_zip({
            "ffmpeg.exe": b"FAKE ffmpeg bytes",
            "LICENSE.txt": b"test licence",
            "extra.dll": b"not extracted"})
        self.pins = pin_for("ffmpeg", self.good_zip, "ffmpeg.exe",
                            "LICENSE.txt")

    def tearDown(self):
        self.td.cleanup()

    def install(self, data=None, pins=None, **kw):
        return tools.install(
            "ffmpeg", opener=opener_for(data if data is not None
                                        else self.good_zip),
            pins=pins if pins is not None else self.pins,
            root=self.root, settings_file=self.settings_file, **kw)

    def test_good_install(self):
        result = self.install()
        exe = self.root / "ffmpeg" / "v1" / "ffmpeg.exe"
        self.assertEqual(result.exe_path, exe)
        self.assertTrue(exe.is_file())
        self.assertTrue((self.root / "ffmpeg" / "v1"
                         / "LICENSE.txt").is_file())
        self.assertFalse((self.root / "ffmpeg" / "v1"
                          / "extra.dll").exists())
        record = studio_settings.installed_record("ffmpeg",
                                                  self.settings_file)
        self.assertEqual(record["version"], "v1")
        self.assertEqual(record["path"], str(exe))
        partials = [p.name for p in self.root.iterdir()
                    if p.name.startswith(".partial")]
        self.assertEqual(partials, [])

    def test_hash_mismatch_refused_and_cleaned(self):
        bad = bytearray(self.good_zip)
        bad[-30] ^= 0xFF
        with self.assertRaises(Refusal) as cm:
            self.install(data=bytes(bad))
        self.assertEqual(cm.exception.code, "hash_mismatch")
        self.assertFalse((self.root / "ffmpeg").exists())

    def test_oversize_refused(self):
        pins = pin_for("ffmpeg", self.good_zip, "ffmpeg.exe",
                       "LICENSE.txt")
        pins["ffmpeg"]["size"] = 10
        pins["ffmpeg"]["sha256"] = "0" * 64
        with self.assertRaises(Refusal) as cm:
            self.install(pins=pins)
        self.assertEqual(cm.exception.code, "oversize")
        self.assertFalse((self.root / "ffmpeg").exists())

    def test_disallowed_redirect_host_refused(self):
        def evil(url):
            return FakeResponse(self.good_zip,
                                "https://example.com/tool.zip")
        with self.assertRaises(Refusal) as cm:
            tools.install("ffmpeg", opener=evil, pins=self.pins,
                          root=self.root,
                          settings_file=self.settings_file)
        self.assertEqual(cm.exception.code, "download_host")

    def test_offline_message(self):
        def dead(url):
            raise OSError("no route")
        with self.assertRaises(Refusal) as cm:
            tools.install("ffmpeg", opener=dead, pins=self.pins,
                          root=self.root,
                          settings_file=self.settings_file)
        self.assertEqual(cm.exception.code, "offline")
        self.assertIn("couldn't reach the download",
                      cm.exception.message)

    def test_dotdot_member_refused(self):
        evil_zip = make_zip({"ffmpeg.exe": b"FAKE ffmpeg",
                             "LICENSE.txt": b"x",
                             "../evil.exe": b"x"})
        pins = pin_for("ffmpeg", evil_zip, "ffmpeg.exe", "LICENSE.txt")
        with self.assertRaises(Refusal) as cm:
            self.install(data=evil_zip, pins=pins)
        self.assertEqual(cm.exception.code, "zip_member")
        self.assertFalse((self.root / "ffmpeg").exists())

    def test_probe_fail_cleaned(self):
        bad_zip = make_zip({"ffmpeg.exe": b"BADPROBE ffmpeg",
                            "LICENSE.txt": b"x"})
        pins = pin_for("ffmpeg", bad_zip, "ffmpeg.exe", "LICENSE.txt")
        with self.assertRaises(Refusal) as cm:
            self.install(data=bad_zip, pins=pins)
        self.assertEqual(cm.exception.code, "probe_failed")
        self.assertFalse((self.root / "ffmpeg").exists())

    def test_cancel_cleaned(self):
        event = threading.Event()
        event.set()
        with self.assertRaises(Refusal) as cm:
            self.install(cancel=event)
        self.assertEqual(cm.exception.code, "cancelled")
        self.assertFalse((self.root / "ffmpeg").exists())

    def test_failed_reinstall_keeps_existing_version(self):
        self.install()
        exe = self.root / "ffmpeg" / "v1" / "ffmpeg.exe"
        before = exe.read_bytes()
        bad = bytearray(self.good_zip)
        bad[-30] ^= 0xFF
        with self.assertRaises(Refusal):
            self.install(data=bytes(bad))
        self.assertEqual(exe.read_bytes(), before)

    def test_remove_installed(self):
        self.install()
        self.assertTrue(tools.remove_installed(
            "ffmpeg", self.root, self.settings_file))
        self.assertFalse((self.root / "ffmpeg").exists())
        self.assertIsNone(studio_settings.installed_record(
            "ffmpeg", self.settings_file))


@unittest.skipIf(os.name == "nt", "POSIX shell script vgmstream")
class LoopCheckTests(unittest.TestCase):
    META = ("vgmstream-cli r2168\nsample rate: 44100 Hz\n"
            "loop start: 22048 samples\nloop end: 66150 samples\n")

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        base = Path(self.td.name)
        self.settings_file = base / "settings.json"
        self.root = base / "tools"
        tool_dir = self.root / "vgmstream" / "r2168"
        tool_dir.mkdir(parents=True)
        self.fake = tool_dir / "vgmstream-cli"
        self.adx = base / "track.adx"
        self.adx.write_bytes(b"not a real adx; the fake never reads it")

    def tearDown(self):
        self.td.cleanup()

    def _write_fake(self, body: str):
        self.fake.write_text(body)
        self.fake.chmod(0o755)

    def test_match(self):
        self._write_fake("#!/bin/sh\nif [ \"$1\" = \"-m\" ]; then\n"
                         f"cat <<'EOF'\n{self.META}EOF\n"
                         "else\n echo 'vgmstream-cli r2168 usage'\nfi\n")
        check = tools.check_loop(self.adx, 22048, 66150,
                                 self.settings_file, self.root)
        self.assertEqual(check.state, "match")
        self.assertEqual((check.read_start, check.read_end),
                         (22048, 66150))

    def test_mismatch(self):
        self._write_fake("#!/bin/sh\nif [ \"$1\" = \"-m\" ]; then\n"
                         "echo 'loop start: 100 samples'\n"
                         "echo 'loop end: 200 samples'\n"
                         "else\n echo 'vgmstream-cli r2168 usage'\nfi\n")
        check = tools.check_loop(self.adx, 22048, 66150,
                                 self.settings_file, self.root)
        self.assertEqual(check.state, "mismatch")
        self.assertIn("22048", check.note)
        self.assertIn("100", check.note)

    def test_timeout_is_not_checked(self):
        self._write_fake("#!/bin/sh\nsleep 5\n")
        check = tools.check_loop(self.adx, 0, 10, self.settings_file,
                                 self.root, timeout=0.3)
        self.assertEqual(check.state, "not_checked")

    def test_missing_is_not_checked(self):
        check = tools.check_loop(self.adx, 0, 10, self.settings_file,
                                 Path(self.td.name) / "nowhere")
        self.assertEqual(check.state, "not_checked")


class PromptDecisionTests(unittest.TestCase):
    def _status(self, ok):
        return tools.ToolStatus("ffmpeg", ok, None, None, None, "")

    def test_matrix(self):
        both_ok = {"ffmpeg": self._status(True),
                   "vgmstream": self._status(True)}
        one_missing = {"ffmpeg": self._status(True),
                       "vgmstream": self._status(False)}
        self.assertFalse(tools.should_prompt_setup(both_ok, False))
        self.assertTrue(tools.should_prompt_setup(one_missing, False))
        self.assertFalse(tools.should_prompt_setup(one_missing, True))


class PinsTests(unittest.TestCase):
    def test_shipped_pins_validate(self):
        pins = tools.load_pins()
        for name in ("ffmpeg", "vgmstream"):
            pin = pins[name]
            host = pin["url"].split("/")[2]
            self.assertIn(host, tools.ALLOWED_HOSTS)
            self.assertEqual(len(pin["sha256"]), 64)
            self.assertGreater(pin["size"], 0)


class ConverterPickPersistenceTests(unittest.TestCase):
    """The Dec 17 bug the plan names: a picked FFmpeg was forgotten on
    restart because it lived in a module global. It lives in the
    settings file now."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        base = Path(self.td.name)
        env = {"ENCORE_STUDIO_SETTINGS_FILE": str(base / "settings.json"),
               "ENCORE_STUDIO_SETTINGS_DIR": str(base / "state")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.base = base

    def tearDown(self):
        self.td.cleanup()

    @unittest.skipIf(os.name == "nt", "POSIX shell script ffmpeg")
    def test_pick_survives_and_clears(self):
        from encore_studio import (clear_ffmpeg_path, ffmpeg_override,
                                   find_ffmpeg, set_ffmpeg_path)
        fake = self.base / "ffmpeg"
        fake.write_text("#!/bin/sh\necho 'ffmpeg version 7.1-test'\n")
        fake.chmod(0o755)
        set_ffmpeg_path(fake)
        self.assertEqual(find_ffmpeg(), str(fake))
        self.assertEqual(ffmpeg_override(), fake)
        clear_ffmpeg_path()
        self.assertIsNone(ffmpeg_override())


# The pinned vgmstream r2168 zip's real member list (captured from the
# release asset itself, Dec 28, 2026): a flat zip whose exe cannot
# start without the nine DLLs beside it. Brandon's packaged install
# failed its probe on exactly this: the installer used to extract
# only the exe and the licence file, so the exe had no DLLs in reach
# and died with Windows error 0xC0000135 (DLL not found) before
# printing anything.
VGM_DLLS = ["avcodec-vgmstream-63.dll", "avformat-vgmstream-63.dll",
            "avutil-vgmstream-61.dll", "libcelt-0061.dll",
            "libcelt-0110.dll", "libmpg123-0.dll", "libspeex-1.dll",
            "libvorbis.dll", "swresample-vgmstream-7.dll"]


def loader_probe(name, path, timeout=None, deadline=None):
    """fake_probe plus a stand-in for the Windows loader: the
    vgmstream exe only answers when every DLL it ships with sits
    beside it, the way the real exe refuses to start without them."""
    p = Path(path)
    if name == "vgmstream" and \
            any(not (p.parent / dll).is_file() for dll in VGM_DLLS):
        return None
    return fake_probe(name, path)


class VgmstreamDllInstallTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        base = Path(self.td.name)
        self.settings_file = base / "settings.json"
        self.root = base / "tools"
        patcher = mock.patch.object(tools, "_probe", loader_probe)
        patcher.start()
        self.addCleanup(patcher.stop)
        members = {"vgmstream-cli.exe": b"FAKE vgmstream bytes",
                   "COPYING": b"test licence",
                   "README.md": b"not extracted",
                   "USAGE.md": b"not extracted"}
        members.update({dll: b"fake dll" for dll in VGM_DLLS})
        self.zip = make_zip(members)

    def tearDown(self):
        self.td.cleanup()

    def pins(self, with_extras=True):
        pins = pin_for("vgmstream", self.zip, "vgmstream-cli.exe",
                       "COPYING", version="r2168")
        if with_extras:
            pins["vgmstream"]["also_extract"] = list(VGM_DLLS)
        return pins

    def install(self, pins):
        return tools.install(
            "vgmstream", opener=opener_for(self.zip), pins=pins,
            root=self.root, settings_file=self.settings_file)

    def test_install_extracts_the_dlls_the_exe_needs(self):
        result = self.install(self.pins())
        folder = self.root / "vgmstream" / "r2168"
        self.assertEqual(result.exe_path,
                         folder / "vgmstream-cli.exe")
        for dll in VGM_DLLS:
            self.assertTrue((folder / dll).is_file(), dll)
        self.assertTrue((folder / "COPYING").is_file())
        # The pin names exactly what is extracted: the zip's docs
        # stay in the zip.
        self.assertFalse((folder / "README.md").exists())
        self.assertFalse((folder / "USAGE.md").exists())

    def test_without_also_extract_the_probe_cannot_pass(self):
        # The pre-fix behaviour, kept as the regression witness: same
        # zip, a pin that names no DLLs, and the exe never starts.
        with self.assertRaises(Refusal) as cm:
            self.install(self.pins(with_extras=False))
        self.assertEqual(cm.exception.code, "probe_failed")
        self.assertFalse((self.root / "vgmstream").exists())

    def test_a_listed_dll_missing_from_the_zip_is_refused(self):
        pins = self.pins()
        pins["vgmstream"]["also_extract"] = list(VGM_DLLS) + \
            ["libmissing-0.dll"]
        with self.assertRaises(Refusal) as cm:
            self.install(pins)
        self.assertEqual(cm.exception.code, "zip_member")
        self.assertFalse((self.root / "vgmstream").exists())


class PinsExtrasValidationTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.path = Path(self.td.name) / "pins.json"
        self.good = tools.load_pins()

    def tearDown(self):
        self.td.cleanup()

    def load_with(self, extras):
        raw = json.loads(json.dumps(self.good))
        raw["vgmstream"]["also_extract"] = extras
        self.path.write_text(json.dumps(raw), encoding="utf-8")
        return tools.load_pins(self.path)

    def test_shipped_vgmstream_pin_names_its_dlls(self):
        self.assertEqual(self.good["vgmstream"]["also_extract"],
                         VGM_DLLS)
        self.assertNotIn("also_extract", self.good["ffmpeg"])

    def test_good_extras_validate(self):
        pins = self.load_with(["some.dll"])
        self.assertEqual(pins["vgmstream"]["also_extract"],
                         ["some.dll"])

    def test_bad_extras_refused(self):
        for bad in ("libvorbis.dll", ["../evil.dll"], [""],
                    ["vgmstream-cli.exe"], ["libvorbis.dll",
                                             "libvorbis.dll"]):
            with self.assertRaises(Refusal) as cm:
                self.load_with(bad)
            self.assertEqual(cm.exception.code, "pins", repr(bad))


class PinPathEscapeTests(unittest.TestCase):
    """A pin's asset, version, exe and licence path become paths under
    Studio's tools folder. None may climb out of it (row 1879 a)."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.base = Path(self.td.name)
        self.root = self.base / "studio" / "tools"
        self.settings_file = self.base / "settings.json"
        patcher = mock.patch.object(tools, "_probe", fake_probe)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.zip = make_zip({"ffmpeg.exe": b"FAKE ffmpeg bytes",
                             "LICENSE.txt": b"test licence"})
        self.path = self.base / "pins.json"
        self.good = tools.load_pins()

    def tearDown(self):
        self.td.cleanup()

    def outside_root(self):
        return sorted(str(p.relative_to(self.base))
                      for p in self.base.rglob("*")
                      if not str(p).startswith(str(self.root))
                      and p.name not in ("studio", "pins.json"))

    def install(self, pins):
        return tools.install("ffmpeg", opener=opener_for(self.zip),
                             pins=pins, root=self.root,
                             settings_file=self.settings_file)

    def test_climbing_version_is_refused_and_writes_nothing_outside(self):
        pins = pin_for("ffmpeg", self.zip, "ffmpeg.exe", "LICENSE.txt",
                       version="../../escaped")
        with self.assertRaises(Refusal) as cm:
            self.install(pins)
        self.assertEqual(cm.exception.code, "pins")
        self.assertEqual(self.outside_root(), [])

    def test_climbing_asset_is_refused_and_writes_nothing_outside(self):
        pins = pin_for("ffmpeg", self.zip, "ffmpeg.exe", "LICENSE.txt")
        pins["ffmpeg"]["asset"] = "../../../dropped.zip"
        with self.assertRaises(Refusal) as cm:
            self.install(pins)
        self.assertEqual(cm.exception.code, "pins")
        self.assertEqual(self.outside_root(), [])

    def test_load_pins_refuses_unsafe_paths(self):
        cases = [("version", "../x"), ("version", ".."),
                 ("version", "a/b"), ("version", "C:x"),
                 ("asset", "../x.zip"), ("asset", "dir/x.zip"),
                 ("asset", "..\\x.zip"), ("asset", "/abs.zip"),
                 ("exe", "../ffmpeg.exe"), ("exe", "/bin/ffmpeg.exe"),
                 ("exe", "C:/ffmpeg.exe"), ("exe", "a/./b.exe"),
                 ("licence_file", "../LICENSE"),
                 ("licence_file", "a\\LICENSE")]
        for key, value in cases:
            raw = json.loads(json.dumps(self.good))
            raw["ffmpeg"][key] = value
            self.path.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaises(Refusal, msg=f"{key}={value!r}") as cm:
                tools.load_pins(self.path)
            self.assertEqual(cm.exception.code, "pins", f"{key}={value!r}")

    def test_shipped_pins_still_load(self):
        self.assertIn("ffmpeg", tools.load_pins())


if __name__ == "__main__":
    unittest.main()
