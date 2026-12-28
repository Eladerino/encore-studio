"""Phase 6 tests: the macOS release asset and the frameless shadow.

Sheet rows 518/566. Two halves:

- The release workflow gains the macOS arm64 asset in the same run
  as the Windows zip, both gated on the all-OS tests, with a smoke
  launch of the built .app and a Gatekeeper note in the release
  notes. What can be proven at a desk is the shape of the workflow
  and scripts, the release-notes text with and without a Mac hash,
  and the .icns packing. The macOS build itself can only run on a
  Mac; its first real run is a workflow dry run, and these tests do
  not claim otherwise.
- The frameless window's drop shadow on Windows comes from DWM
  extending the frame into the client area by one pixel. What can
  be proven headless is the decision logic and the fail-safe call;
  the shadow itself needs a real Windows desktop and is stated as
  owed in the checkpoint, not claimed here.

Needs PySide6 for the Qt parts, so those skip cleanly where Qt is
absent and run where the app runs (and in CI).
"""
from __future__ import annotations

import importlib.util
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication  # noqa: F401
    HAVE_QT = True
except Exception:
    HAVE_QT = False


def _load_packaging(name):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "packaging" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class ShadowModeTests(unittest.TestCase):
    def test_windows_frameless_uses_dwm(self):
        from encore_studio import qt_app as qa
        self.assertEqual(qa.shadow_mode("win32", frameless=True), "dwm")

    def test_native_frame_needs_no_shadow_work(self):
        from encore_studio import qt_app as qa
        self.assertEqual(qa.shadow_mode("win32", frameless=False), "none")

    def test_other_platforms_deferred(self):
        # The painted margin is deferred until a second platform
        # ships frameless (row 566), so these are 'none' for now.
        from encore_studio import qt_app as qa
        self.assertEqual(qa.shadow_mode("darwin", frameless=True), "none")
        self.assertEqual(qa.shadow_mode("linux", frameless=True), "none")

    def test_dwm_margin_is_one_pixel(self):
        from encore_studio import qt_app as qa
        self.assertEqual(qa.DWM_SHADOW_MARGIN, 1)
        self.assertEqual(qa.dwm_margins(), (1, 1, 1, 1))

    def test_extend_frame_fails_safe(self):
        # Off Windows the call is a plain False; on Windows a bogus
        # window handle is a failed call, still False, never a raise.
        from encore_studio import qt_app as qa

        class _Window:
            def winId(self):
                return 0

        self.assertFalse(
            qa.extend_frame_for_shadow(_Window(), platform="linux"))
        self.assertFalse(
            qa.extend_frame_for_shadow(_Window(), platform="darwin"))
        self.assertFalse(
            qa.extend_frame_for_shadow(_Window(), platform="win32",
                                       frameless=False))

    def test_frameless_window_asks_for_shadow_on_show(self):
        from encore_studio import qt_app as qa
        app = QApplication.instance() or QApplication([])
        # Another test file may have switched the module into high
        # contrast for this process (test_hc_tokens does); the frame
        # choice is read from that flag at construction, so set it
        # back to the default just for the construction, then restore.
        was_hc = qa.HC
        qa.HC = False
        try:
            window = qa.StudioWindow()
        finally:
            qa.HC = was_hc
        self.assertTrue(window._frameless)
        self.assertFalse(window._shadow_asked)
        window.show()
        app.processEvents()
        self.assertTrue(window._shadow_asked)
        window.close()
        app.processEvents()


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class SmokeFlagTests(unittest.TestCase):
    def test_smoke_requested(self):
        from encore_studio import qt_app as qa
        self.assertTrue(qa.smoke_requested(["--smoke"]))
        self.assertTrue(qa.smoke_requested(["card", "--smoke"]))
        self.assertFalse(qa.smoke_requested([]))
        self.assertFalse(qa.smoke_requested(["--high-contrast"]))
        self.assertFalse(qa.smoke_requested(["smoke"]))

    def test_smoke_closes_through_close_event_and_joins_jobs(self):
        # Claude's Phase 6 review (row 1697): a smoke run must end
        # by closing the window, not by app.quit, so closeEvent runs
        # and joins the background jobs the first render started.
        # A spy closeEvent in a subprocess records that it ran and
        # that no job thread was still alive once it had run.
        env = dict(os.environ)
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["PYTHONPATH"] = str(ROOT / "src")
        code = (
            "from encore_studio import qt_app as qa\n"
            "seen = []\n"
            "orig = qa.StudioWindow.closeEvent\n"
            "def spy(self, e):\n"
            "    orig(self, e)\n"
            "    jobs = qa._jobs_of(self)\n"
            "    seen.append([j.thread.is_alive() for j in jobs])\n"
            "qa.StudioWindow.closeEvent = spy\n"
            "rc = qa.main(['EncoreStudio', '--smoke'])\n"
            "live = any(t for ts in seen for t in ts)\n"
            "print('SMOKE_CLOSE_SPY rc=%s closes=%s live=%s'\n"
            "      % (rc, len(seen), live))\n")
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(ROOT), env=env, capture_output=True, text=True,
            timeout=90)
        self.assertEqual(proc.returncode, 0,
                         f"stdout: {proc.stdout}\nstderr: {proc.stderr}")
        self.assertIn("live=False", proc.stdout)
        closes = [line for line in proc.stdout.splitlines()
                  if line.startswith("SMOKE_CLOSE_SPY")]
        self.assertEqual(len(closes), 1)
        self.assertNotIn("closes=0", closes[0])

    def test_smoke_run_exits_zero(self):
        # The real thing, in a subprocess: the app starts, shows its
        # window, and quits on its own under --smoke. This is the
        # same launch the release workflow's macOS job performs on
        # the built .app, against the source tree.
        env = dict(os.environ)
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["PYTHONPATH"] = str(ROOT / "src")
        proc = subprocess.run(
            [sys.executable, "-c",
             "from encore_studio.qt_app import main; "
             "raise SystemExit(main(['EncoreStudio', '--smoke']))"],
            cwd=str(ROOT), env=env, capture_output=True, text=True,
            timeout=90)
        self.assertEqual(proc.returncode, 0,
                         f"stdout: {proc.stdout}\nstderr: {proc.stderr}")


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class IcnsTests(unittest.TestCase):
    def test_pack_icns_shape(self):
        make_icon = _load_packaging("make_icon")
        data = make_icon.pack_icns([(16, b"aaaa"), (512, b"bbbbbb")])
        self.assertEqual(data[:4], b"icns")
        self.assertEqual(struct.unpack(">I", data[4:8])[0], len(data))
        # First entry: OSType icp4 (16 px), length covers header+PNG.
        self.assertEqual(data[8:12], b"icp4")
        self.assertEqual(struct.unpack(">I", data[12:16])[0], 4 + 8)
        self.assertIn(b"ic09", data)  # 512 px entry present

    def test_icns_sizes_have_types(self):
        make_icon = _load_packaging("make_icon")
        for size in make_icon.ICNS_SIZES:
            self.assertIn(size, make_icon._ICNS_TYPES)


class ReleaseNotesTests(unittest.TestCase):
    def _notes(self, extra):
        notes = _load_packaging("release_notes")
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "notes.md"
            rc = notes.main(["--version", "9.9.9",
                             "--sha256", "a" * 64,
                             "--commit", "deadbeef",
                             "--out", str(out), *extra])
            self.assertEqual(rc, 0)
            return out.read_text(encoding="utf-8")

    def test_windows_only_notes_unchanged_in_shape(self):
        text = self._notes([])
        self.assertIn("EncoreStudio-9.9.9-windows.zip", text)
        self.assertIn("Windows only", text)
        self.assertNotIn("Gatekeeper", text)
        self.assertNotIn("macos-arm64", text)

    def test_mac_notes_carry_both_downloads_and_gatekeeper(self):
        text = self._notes(["--mac-sha256", "b" * 64])
        self.assertIn("EncoreStudio-9.9.9-windows.zip", text)
        self.assertIn("EncoreStudio-9.9.9-macos-arm64.zip", text)
        self.assertIn("B" * 64, text)
        self.assertIn("Gatekeeper", text)
        self.assertIn("right-click", text)
        self.assertNotIn("Windows only", text)

    def test_mac_notes_tools_line_is_per_platform(self):
        # Claude's Phase 6 review (row 1697): the in-app download
        # is Windows-only, so with a Mac zip present the tools line
        # must say so per platform instead of promising a download
        # Mac users cannot use. The Windows-only notes keep the
        # original line untouched.
        flat = " ".join(self._notes(["--mac-sha256", "b" * 64]).split())
        self.assertIn("On Windows, Studio downloads them only when "
                      "you ask", flat)
        self.assertIn("On a Mac, install FFmpeg yourself (and "
                      "vgmstream-cli too, if you want it) and choose "
                      "it in Settings > Tools", flat)
        win = self._notes([])
        self.assertIn("Studio downloads them only\nwhen you ask, "
                      "hash-checked against its pinned versions.", win)
        self.assertNotIn("On a Mac, install FFmpeg", win)

    def test_mac_notes_gatekeeper_leads_with_open_anyway(self):
        # Row 1697: System Settings > Privacy & Security > Open
        # Anyway is the route that works on every recent macOS
        # (macOS 15+ no longer lets right-click > Open past the
        # check), so it leads; right-click Open stays, labelled
        # for older macOS.
        text = self._notes(["--mac-sha256", "b" * 64])
        self.assertIn("Privacy & Security", text)
        self.assertIn("Open Anyway", text)
        self.assertIn("On older macOS, right-click", text)
        self.assertLess(text.index("Open Anyway"),
                        text.index("right-click"))

    def test_bad_mac_hash_refused(self):
        notes = _load_packaging("release_notes")
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(SystemExit):
                notes.main(["--version", "9.9.9", "--sha256", "a" * 64,
                            "--mac-sha256", "not-a-hash",
                            "--commit", "deadbeef",
                            "--out", str(Path(td) / "n.md")])


class WorkflowShapeTests(unittest.TestCase):
    def test_release_workflow_builds_both_assets_in_one_run(self):
        yml = (ROOT / ".github" / "workflows" / "release.yml").read_text(
            encoding="utf-8")
        self.assertIn("build-mac:", yml)
        self.assertIn("EncoreStudio-$VERSION-macos-arm64.zip", yml)
        self.assertIn("macos-latest", yml)
        self.assertIn("build-macos.sh", yml)
        self.assertIn("--smoke", yml)
        # One release, both assets, gated on both builds.
        self.assertIn("needs: [build, build-mac, notes]", yml)
        self.assertIn('"$mac_zip" "$mac_zip.sha256"', yml)

    def test_build_macos_script_shape(self):
        script = ROOT / "packaging" / "build-macos.sh"
        self.assertTrue(script.is_file())
        text = script.read_text(encoding="utf-8")
        self.assertIn("EncoreStudio.app", text)
        self.assertIn("macos-arm64", text)
        self.assertIn("ditto", text)
        self.assertIn("collect_licences.py", text)

    def test_spec_wraps_a_bundle_on_darwin(self):
        spec = (ROOT / "packaging" / "EncoreStudio.spec").read_text(
            encoding="utf-8")
        self.assertIn('sys.platform == "darwin"', spec)
        self.assertIn("BUNDLE", spec)
        self.assertIn("EncoreStudio.app", spec)


if __name__ == "__main__":
    unittest.main()
