"""Packaging datas tests: every data file the package holds must be
declared in the PyInstaller spec, or the frozen build ships without
it while source runs work.

The case that taught this: tools.py reads its download pins from
Path(__file__).with_name("tool_pins.json"), which in the onedir
bundle is _internal/encore_studio/tool_pins.json. The spec's datas
list collected only the assets tree, and tool_pins.json sits at the
package root outside that tree, so every packaged build through
0.1.3 shipped without it and the in-app tool download was dead in
the bundle (Brandon's screenshot, Dec 28, 2026).

These tests build the collected-file list the way the spec declares
it: the spec's own top-level path assignments are evaluated, the
Analysis datas entries are resolved against them, and directories
are walked. The assertions then bind that list to the runtime's
expectations, taken from the package itself: every non-.py file
under src/encore_studio must travel, at its package-relative path.
Adding a data file to the package without declaring it in the spec
fails here, which is the point.

Both platform builds route through this one spec
(packaging/build-windows.ps1 and packaging/build-macos.sh), so the
one declaration covers both; a test pins that too.

Pure stdlib, no Qt: runs everywhere the suite runs.
"""
from __future__ import annotations

import ast
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "packaging" / "EncoreStudio.spec"
PACKAGE = ROOT / "src" / "encore_studio"


def _spec_namespace(tree: ast.Module) -> dict:
    """Evaluate the spec's top-level assignments in order, the way
    PyInstaller sees them, with SPECPATH standing in for the real one."""
    namespace: dict = {"os": os, "SPECPATH": str(ROOT / "packaging")}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name):
            continue
        try:
            namespace[target.id] = eval(  # noqa: S307 - our own spec file
                compile(ast.Expression(node.value), "<spec>", "eval"),
                {"__builtins__": {}},
                namespace,
            )
        except Exception:
            pass
    return namespace


def _collected_files() -> set[str]:
    """Bundle-relative paths the spec's datas list collects."""
    tree = ast.parse(SPEC.read_text(encoding="utf-8"))
    namespace = _spec_namespace(tree)
    datas = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Analysis":
            for keyword in node.keywords:
                if keyword.arg == "datas":
                    datas = keyword.value
    if datas is None:
        raise AssertionError("no datas list found in the spec's Analysis call")
    collected: set[str] = set()
    for entry in datas.elts:  # type: ignore[attr-defined]
        source_node, dest_node = entry.elts
        source = eval(  # noqa: S307 - our own spec file
            compile(ast.Expression(source_node), "<spec>", "eval"),
            {"__builtins__": {}},
            namespace,
        )
        dest = ast.literal_eval(dest_node)
        source_path = Path(source)
        if source_path.is_dir():
            for path in sorted(source_path.rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts:
                    rel = path.relative_to(source_path).as_posix()
                    collected.add(f"{dest}/{rel}")
        elif source_path.is_file():
            collected.add(f"{dest}/{source_path.name}")
        else:
            raise AssertionError(f"spec datas source does not exist: {source}")
    return collected


class PackagingDatasTests(unittest.TestCase):
    def test_tool_pins_travels_at_the_path_tools_py_expects(self):
        # tools.py: PINS_PATH = Path(__file__).with_name("tool_pins.json"),
        # so in the bundle the file must sit at encore_studio/tool_pins.json.
        tools_py = (PACKAGE / "tools.py").read_text(encoding="utf-8")
        self.assertIn('with_name("tool_pins.json")', tools_py)
        self.assertIn("encore_studio/tool_pins.json", _collected_files())

    def test_every_package_data_file_travels(self):
        collected = _collected_files()
        expected = set()
        for path in sorted(PACKAGE.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            if path.suffix == ".py":
                continue
            expected.add(path.relative_to(PACKAGE.parent).as_posix())
        self.assertTrue(expected, "package holds no data files to check")
        missing = expected - collected
        self.assertEqual(
            missing, set(),
            "data files in the package but not declared in the spec "
            "datas, so the frozen build ships without them: "
            + ", ".join(sorted(missing)),
        )

    def test_both_platform_builds_route_through_the_spec(self):
        for script in ("build-windows.ps1", "build-macos.sh"):
            text = (ROOT / "packaging" / script).read_text(encoding="utf-8")
            self.assertIn("EncoreStudio.spec", text, script)


if __name__ == "__main__":
    unittest.main()
