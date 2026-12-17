"""Synthetic package manifest tests. Placeholder bytes only, no game
data, and no entry count assumed anywhere."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import make_card  # noqa: F401  (sets up sys.path)
from encore_studio import (
    Refusal, parse_package_manifest, verify_manifest, verify_package_manifest,
)
import encore_studio.manifest as manifest_module

PREFIX = "switch/jsrf-encore/"
FILES = {
    "LICENSE": ("license", b"synthetic licence\n"),
    "LICENSES/one.txt": ("licenses", b"one\n"),
    "LICENSES/two.txt": ("licenses", b"two\n"),
    "NOTICE": ("notice", b"synthetic notice\n"),
    "READ-ME-FIRST.txt": ("readme", b"read me\n"),
    "jsrf-encore.nro": ("nro", b"synthetic nro placeholder" * 20),
    "options.txt": ("options", b"synthetic=1\n"),
}


def manifest_dict(files=None):
    entries = []
    for relative, (role, data) in (FILES if files is None else files).items():
        entries.append({"path": PREFIX + relative, "role": role, "type": "file",
                        "size": len(data),
                        "sha256": hashlib.sha256(data).hexdigest()})
    entries.append({"path": PREFIX + "game/", "role": "game-dir",
                    "type": "directory", "size": None, "sha256": None})
    entries.append({"path": PREFIX + "package-manifest.json", "role": "manifest",
                    "type": "file", "size": None, "sha256": None})
    entries.sort(key=lambda e: e["path"])
    return {"format": "jsrf-encore-package-manifest", "format_version": 1,
            "version": "0.0.0-synthetic",
            "note": "Generated at staging. Integrity only, not authenticity.",
            "entries": entries}


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.game = Path(self.td.name) / "card" / "switch" / "jsrf-encore"
        (self.game / "game").mkdir(parents=True)
        for relative, (_role, data) in FILES.items():
            p = self.game / relative
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        self.write_manifest(manifest_dict())

    def tearDown(self):
        self.td.cleanup()

    def write_manifest(self, data):
        (self.game / "package-manifest.json").write_text(
            json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def test_exact_package_matches_integrity_wording_only(self):
        result = verify_package_manifest(self.game)
        self.assertTrue(result.ok, result.message)
        self.assertEqual(len(result.matched), len(FILES) + 2)
        self.assertEqual(result.extra, ())
        self.assertIn("files match the package they came in", result.message)
        self.assertIn("does not prove where the package came from", result.message)
        self.assertNotIn("authentic", result.message)
        self.assertNotIn("safe", result.message)

    def test_no_hard_coded_count(self):
        files = dict(FILES)
        files["LICENSES/three.txt"] = ("licenses", b"three\n")
        (self.game / "LICENSES" / "three.txt").write_bytes(b"three\n")
        self.write_manifest(manifest_dict(files))
        self.assertTrue(verify_package_manifest(self.game).ok)
        files.pop("LICENSES/one.txt")
        (self.game / "LICENSES" / "one.txt").unlink()
        self.write_manifest(manifest_dict(files))
        self.assertTrue(verify_package_manifest(self.game).ok)

    def test_missing_changed_and_case_folded_card(self):
        (self.game / "NOTICE").unlink()
        data = bytearray((self.game / "jsrf-encore.nro").read_bytes())
        data[0] ^= 0xFF  # same size, different contents
        (self.game / "jsrf-encore.nro").write_bytes(bytes(data))
        (self.game / "LICENSE").rename(self.game / "license")
        result = verify_package_manifest(self.game)
        self.assertFalse(result.ok)
        self.assertEqual([f.path for f in result.missing], ["NOTICE"])
        self.assertEqual([f.path for f in result.changed], ["jsrf-encore.nro"])
        self.assertIn("same size", result.changed[0].detail)
        self.assertIn("LICENSE", [f.path for f in result.matched])

    def test_options_and_runtime_extras_are_not_corruption(self):
        (self.game / "options.txt").write_text("changed by the player=1\n")
        (self.game / "save").mkdir()
        (self.game / "save" / "save.bin").write_bytes(b"synthetic save")
        (self.game / "custom_tracks").mkdir()
        (self.game / "custom_tracks" / "mine.adx").write_bytes(b"x")
        (self.game / "stderr.log").write_text("log\n")
        (self.game / "LICENSES" / "extra.txt").write_text("extra\n")
        result = verify_package_manifest(self.game)
        self.assertTrue(result.ok, result.message)
        self.assertEqual([f.role for f in result.expected_changes], ["options"])
        extras = {f.path: f.detail for f in result.extra}
        self.assertIn("save/", extras)
        self.assertIn("custom_tracks/", extras)
        self.assertNotIn("save/save.bin", extras)  # saves are not listed inside
        self.assertIn("not corruption", extras["stderr.log"])
        self.assertIn("LICENSES/extra.txt", extras)
        (self.game / "options.txt").unlink()
        self.assertTrue(verify_package_manifest(self.game).ok)

    def test_own_game_never_read_or_hashed_listed_or_extra(self):
        (self.game / "game" / "default.xbe").write_bytes(b"placeholder" * 10)
        (self.game / "game" / "my copy.iso").write_bytes(b"placeholder" * 10)
        (self.game / "game" / "Media").mkdir()
        (self.game / "game" / "Media" / "x.bin").write_bytes(b"placeholder")
        (self.game / "default.xbe").write_bytes(b"placeholder" * 3)
        (self.game / "LICENSES" / "sneaky.iso").write_bytes(b"placeholder" * 3)
        data = manifest_dict()
        for relative, role in (("default.xbe", "readme"),
                               ("LICENSES/sneaky.iso", "licenses")):
            blob = (self.game / relative).read_bytes()
            data["entries"].append({
                "path": PREFIX + relative, "role": role, "type": "file",
                "size": len(blob), "sha256": hashlib.sha256(blob).hexdigest()})
        data["entries"].sort(key=lambda e: e["path"])
        self.write_manifest(data)

        hashed = []
        real = manifest_module.sha256_file

        def counting(path):
            hashed.append(Path(path))
            return real(path)

        with mock.patch.object(manifest_module, "sha256_file", counting):
            result = verify_package_manifest(self.game)
        self.assertFalse(result.ok)
        self.assertEqual({f.path for f in result.refused},
                         {"default.xbe", "LICENSES/sneaky.iso"})
        for path in hashed:
            self.assertNotIn("game", path.parts[len(self.game.parts):], path)
            self.assertNotEqual(path.name.lower(), "default.xbe")
            self.assertFalse(path.name.lower().endswith(".iso"))
        self.assertNotIn("game/default.xbe", [f.path for f in result.extra])

    def test_unsorted_tolerated_and_flagged(self):
        data = manifest_dict()
        data["entries"].reverse()
        self.write_manifest(data)
        result = verify_package_manifest(self.game)
        self.assertTrue(result.ok)
        self.assertIn("not sorted", result.warnings[0])

    def test_missing_manifest_keeps_warning_level_check(self):
        (self.game / "package-manifest.json").unlink()
        with self.assertRaises(Refusal) as cm:
            verify_package_manifest(self.game)
        self.assertEqual(cm.exception.code, "manifest_missing")
        self.assertIn("warning-level", str(cm.exception))

    def test_structural_refusals(self):
        def entry(data, role):
            return next(e for e in data["entries"] if e["role"] == role)

        cases = {}

        def case(name):
            data = copy.deepcopy(manifest_dict())
            cases[name] = data
            return data

        entry(case("traversal"), "nro")["path"] = PREFIX + "../evil.nro"
        entry(case("absolute"), "nro")["path"] = "/switch/jsrf-encore/x.nro"
        entry(case("drive"), "nro")["path"] = "C:/switch/jsrf-encore/x.nro"
        entry(case("backslash"), "nro")["path"] = PREFIX + "sub\\x.nro"
        entry(case("outside"), "nro")["path"] = "switch/other/x.nro"
        entry(case("bad role"), "nro")["role"] = "program"
        entry(case("bad type"), "nro")["type"] = "symlink"
        entry(case("bad hash"), "nro")["sha256"] = "XYZ"
        entry(case("upper hash"), "nro")["sha256"] = "A" * 64
        entry(case("bad size"), "nro")["size"] = -1
        entry(case("bool size"), "nro")["size"] = True
        entry(case("non-null self"), "manifest")["size"] = 12
        entry(case("non-null game"), "game-dir")["sha256"] = "a" * 64
        entry(case("game not directory"), "game-dir")["type"] = "file"
        entry(case("licences outside"), "licenses")["path"] = PREFIX + "one.txt"
        entry(case("nro nested"), "nro")["path"] = PREFIX + "sub/x.nro"
        entry(case("reserved"), "readme")["path"] = PREFIX + "CON.txt"
        data = case("duplicate folded")
        dup = copy.deepcopy(entry(data, "license"))
        dup["path"] = PREFIX + "license"
        data["entries"].append(dup)
        case("format")["format"] = "something-else"
        case("format version")["format_version"] = 2
        case("version missing")["version"] = ""
        case("unknown key")["surprise"] = 1
        data = case("no game-dir")
        data["entries"] = [e for e in data["entries"] if e["role"] != "game-dir"]
        data = case("entry key")
        entry(data, "nro")["mode"] = 420

        for name, data in cases.items():
            with self.assertRaises(Refusal, msg=name) as cm:
                parse_package_manifest(json.dumps(data))
            self.assertEqual(cm.exception.code, "manifest_invalid", name)
        with self.assertRaises(Refusal):
            parse_package_manifest("not json")

    def test_missing_game_folder_is_missing_not_read(self):
        (self.game / "game").rmdir()
        result = verify_manifest(
            parse_package_manifest(json.dumps(manifest_dict())), self.game)
        self.assertEqual([f.role for f in result.missing], ["game-dir"])


if __name__ == "__main__":
    unittest.main()
