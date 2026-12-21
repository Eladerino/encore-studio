"""Update check tests (Phase 5, Dec 21, 2026).

The check is click-only, sends nothing but the one request, compares
versions numerically, and ignores pre-releases unless the running
build is itself a pre-release. Every test here stubs the HTTP layer:
no test touches the network. The core half (updates.py) needs no Qt;
the header half skips cleanly where PySide6 is absent.
"""
from __future__ import annotations

import io
import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from encore_studio import __version__
from encore_studio import updates

try:
    from PySide6.QtWidgets import QApplication, QLabel
    from PySide6.QtCore import QEventLoop, QTimer
    HAVE_QT = True
except Exception:
    HAVE_QT = False


def release(tag, prerelease=False, draft=False, url=None):
    return {"tag_name": tag, "prerelease": prerelease, "draft": draft,
            "html_url": url or
            f"https://github.com/Eladerino/encore-studio/releases/tag/{tag}"}


class FakeResponse:
    def __init__(self, body, url=updates.RELEASES_URL):
        self._body = body if isinstance(body, bytes) else \
            json.dumps(body).encode("utf-8")
        self._url = url

    def read(self, _n=-1):
        return self._body

    def geturl(self):
        return self._url

    def close(self):
        pass


def opener_returning(payload):
    return lambda url: FakeResponse(payload)


class ParseVersionTests(unittest.TestCase):
    def test_numeric_parts_and_v_prefix(self):
        self.assertEqual(updates.parse_version("0.1.10"), (0, 1, 10))
        self.assertEqual(updates.parse_version("v0.1.9"), (0, 1, 9))
        self.assertEqual(updates.parse_version("v1.2"), (1, 2))

    def test_unparseable_is_none(self):
        self.assertIsNone(updates.parse_version("latest"))
        self.assertIsNone(updates.parse_version(""))
        self.assertIsNone(updates.parse_version(None))
        self.assertIsNone(updates.parse_version("0.1.x"))


class FindUpdateTests(unittest.TestCase):
    def test_newer_release_is_the_update(self):
        found = updates.find_update(
            [release(f"v{__version__}"), release("v0.2.0")],
            current=__version__)
        self.assertIsNotNone(found)
        self.assertEqual(found["version"], "0.2.0")
        self.assertEqual(
            found["url"],
            "https://github.com/Eladerino/encore-studio/releases/tag/v0.2.0")

    def test_equal_and_older_are_up_to_date(self):
        self.assertIsNone(updates.find_update(
            [release(f"v{__version__}")], current=__version__))
        self.assertIsNone(updates.find_update(
            [release("v0.1.0")], current=__version__))
        self.assertIsNone(updates.find_update([], current=__version__))

    def test_numeric_compare_019_vs_0110(self):
        # A text compare would call 0.1.9 newer than 0.1.10.
        found = updates.find_update([release("v0.1.10")], current="0.1.9")
        self.assertIsNotNone(found)
        self.assertEqual(found["version"], "0.1.10")
        self.assertIsNone(updates.find_update(
            [release("v0.1.9")], current="0.1.10"))

    def test_drafts_never_count(self):
        self.assertIsNone(updates.find_update(
            [release("v9.9.9", draft=True)], current=__version__))

    def test_prerelease_ignored_for_a_release_build(self):
        self.assertIsNone(updates.find_update(
            [release(f"v{__version__}"), release("v0.2.0", prerelease=True)],
            current=__version__))

    def test_prerelease_counts_for_a_prerelease_build(self):
        # The running build's own release is marked pre-release, so
        # pre-releases count for it.
        found = updates.find_update(
            [release(f"v{__version__}", prerelease=True),
             release("v0.2.0", prerelease=True)],
            current=__version__)
        self.assertIsNotNone(found)
        self.assertEqual(found["version"], "0.2.0")

    def test_no_matching_release_means_not_a_prerelease_build(self):
        # A dev/source run has no release of its own in the list, so
        # pre-releases do not count for it.
        self.assertIsNone(updates.find_update(
            [release("v0.2.0", prerelease=True)], current=__version__))

    def test_untrusted_release_url_is_skipped(self):
        bad = release("v0.2.0", url="https://example.com/fake")
        self.assertIsNone(updates.find_update([bad], current=__version__))


class FetchTests(unittest.TestCase):
    def test_check_for_update_with_stubbed_opener(self):
        opener = opener_returning([release("v0.2.0")])
        found = updates.check_for_update(opener=opener,
                                         current=__version__)
        self.assertEqual(found["version"], "0.2.0")

    def test_timeout_is_a_check_error(self):
        def opener(url):
            raise TimeoutError("timed out")
        with self.assertRaises(updates.UpdateCheckError):
            updates.check_for_update(opener=opener, current=__version__)

    def test_http_error_is_a_check_error(self):
        def opener(url):
            raise urllib.error.HTTPError(url, 503, "unavailable", {}, None)
        with self.assertRaises(updates.UpdateCheckError):
            updates.check_for_update(opener=opener, current=__version__)

    def test_garbage_json_is_a_check_error(self):
        with self.assertRaises(updates.UpdateCheckError):
            updates.check_for_update(
                opener=lambda url: FakeResponse(b"not json {"),
                current=__version__)
        with self.assertRaises(updates.UpdateCheckError):
            updates.check_for_update(
                opener=lambda url: FakeResponse(b'{"not": "a list"}'),
                current=__version__)

    def test_redirect_off_the_trusted_hosts_is_refused(self):
        handler = updates._GuardedRedirects()
        with self.assertRaises(updates.UpdateCheckError):
            handler.redirect_request(None, io.BytesIO(), 302, "Found", {},
                                     "https://example.com/elsewhere")

    def test_landing_off_the_trusted_hosts_is_a_check_error(self):
        opener = lambda url: FakeResponse([], url="https://example.com/x")
        with self.assertRaises(updates.UpdateCheckError):
            updates.check_for_update(opener=opener, current=__version__)


@unittest.skipUnless(HAVE_QT, "PySide6 not available on this machine")
class HeaderUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _window(self):
        from encore_studio import qt_app as qa
        return qa.StudioWindow()

    def _texts(self, win):
        return [w.text() for w in win.findChildren(QLabel)]

    def _buttons(self, win):
        from encore_studio import qt_app as qa
        return {b.accessibleName(): b
                for b in win.findChildren(qa.Btn)}

    def _pump_until(self, predicate, timeout_ms=5000):
        loop = QEventLoop()
        timer = QTimer(); timer.setInterval(25)
        timer.timeout.connect(
            lambda: loop.quit() if predicate() else None)
        timer.start()
        QTimer.singleShot(timeout_ms, loop.quit)
        loop.exec()
        timer.stop()
        self.assertTrue(predicate())

    def test_version_shows_in_the_header_in_both_frame_modes(self):
        from encore_studio import qt_app as qa
        for hc in (False, True):
            was = qa.HC
            qa.HC = hc
            try:
                win = self._window()
                try:
                    self.assertIn(f"Encore Studio v{__version__}",
                                  self._texts(win))
                    self.assertIn("Check for updates", self._buttons(win))
                finally:
                    win.close()
            finally:
                qa.HC = was

    def test_no_request_at_window_construction(self):
        calls = []

        def opener(url):
            calls.append(url)
            return FakeResponse([])

        win = self._window()
        try:
            win._update_opener = opener
            self.app.processEvents()
            self.assertEqual(calls, [])
            self.assertEqual(win._update_state, "idle")
        finally:
            win.close()

    def _click_check(self, win, opener):
        win._update_opener = opener
        self._buttons(win)["Check for updates"].click()
        self._pump_until(lambda: win._update_state != "checking")

    def test_newer_release_becomes_the_update_offer(self):
        win = self._window()
        try:
            self._click_check(win, opener_returning([release("v0.2.0")]))
            self.assertEqual(win._update_state, "update")
            buttons = self._buttons(win)
            self.assertIn("Update available: v0.2.0", buttons)
            from encore_studio import qt_app as qa
            with mock.patch.object(qa, "QDesktopServices") as services:
                buttons["Update available: v0.2.0"].click()
                opened = services.openUrl.call_args[0][0]
                self.assertEqual(
                    opened.toString(),
                    "https://github.com/Eladerino/encore-studio"
                    "/releases/tag/v0.2.0")
        finally:
            win.close()

    def test_up_to_date_says_so_and_the_control_returns(self):
        win = self._window()
        try:
            self._click_check(
                win, opener_returning([release(f"v{__version__}")]))
            self.assertEqual(win._update_state, "current")
            self.assertIn("You're up to date", self._texts(win))
            self.assertIn("Check for updates", self._buttons(win))
        finally:
            win.close()

    def test_failure_is_one_plain_line_and_never_up_to_date(self):
        def opener(url):
            raise TimeoutError("timed out")

        win = self._window()
        try:
            self._click_check(win, opener)
            self.assertEqual(win._update_state, "failed")
            self.assertIn("Couldn't check for updates", self._texts(win))
            self.assertNotIn("You're up to date", self._texts(win))
            self.assertIn(f"Encore Studio v{__version__}", self._texts(win))
            self.assertIn("Check for updates", self._buttons(win))
        finally:
            win.close()


if __name__ == "__main__":
    unittest.main()
