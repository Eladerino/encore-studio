"""Degenerate fingerprints fail closed (Dec 28, 2026 full review, S5).

card_fingerprint is the volume size plus the directory inodes of
the card root, switch and Encore folders. Filesystems that report
inode 0 for directories — a documented FAT/exFAT behaviour, on the
very filesystems cards use — collapse the fingerprint to the
volume size alone, so two different cards of the same size compare
identical and the wrong-card guard behind apply, undo and recovery
fails OPEN. Adapted from the review's executed proof
(work/review-proofs-A/p8_fingerprint_weak_inodes.py), which produced
identical fingerprints for two different cards against the pre-fix
tree.

Now an all-zero inode set is no fingerprint (None), which every
consumer already treats as fail closed. Real-filesystem behaviour
is unchanged: distinct inodes give distinct dicts, and a partly
zero set (one folder reporting 0 among real values) still yields
the dict it always did.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import make_card

from encore_studio import Refusal, detect_layout
import encore_studio.transactions as tx

Usage = namedtuple("usage", "total used free")


def _stat_with_inodes(mapping):
    real_stat = Path.stat

    def fake(self, **kw):
        st = real_stat(self, **kw)
        ino = mapping.get(str(self), st.st_ino)
        return os.stat_result((st.st_mode, ino, st.st_dev, st.st_nlink,
                               st.st_uid, st.st_gid, st.st_size,
                               int(st.st_atime), int(st.st_mtime),
                               int(st.st_ctime)))

    return fake


class DegenerateFingerprintTests(unittest.TestCase):
    def _two_cards(self):
        base = Path(tempfile.mkdtemp())
        make_card(base / "cardA")
        make_card(base / "cardB")
        la = detect_layout(base / "cardA", library_base=base / "libA")
        lb = detect_layout(base / "cardB", library_base=base / "libB")
        return la, lb

    def test_all_zero_inodes_are_no_fingerprint(self):
        la, lb = self._two_cards()
        zero = lambda self, **kw: os.stat_result(
            (0o40755, 0, 0, 1, 0, 0, 0, 0, 0, 0))
        with mock.patch.object(Path, "stat", zero), \
                mock.patch.object(
                    tx.shutil, "disk_usage",
                    lambda p: Usage(32 * 1024**3, 0, 32 * 1024**3)):
            fa, fb = tx.card_fingerprint(la), tx.card_fingerprint(lb)
            # No identical acceptable fingerprints: both are the
            # fail-closed None, and the guard refuses against any
            # real expected fingerprint.
            self.assertIsNone(fa)
            self.assertIsNone(fb)
            with self.assertRaises(Refusal):
                tx._check_fingerprint(
                    la, {"version": 1, "root": 11, "switch": 22,
                         "encore": 33, "volume_bytes": 32 * 1024**3})

    def test_real_filesystems_unchanged(self):
        la, lb = self._two_cards()
        fa, fb = tx.card_fingerprint(la), tx.card_fingerprint(lb)
        self.assertIsNotNone(fa)
        self.assertIsNotNone(fb)
        self.assertNotEqual(fa, fb)
        tx._check_fingerprint(la, fa)  # the matching card passes

    def test_partly_zero_inodes_still_fingerprint(self):
        la, _lb = self._two_cards()
        real = tx.card_fingerprint(la)
        mapping = {str(la.sd_root): 0,
                   str(la.switch_dir): real["switch"],
                   str(la.game_dir): real["encore"]}
        with mock.patch.object(Path, "stat", _stat_with_inodes(mapping)):
            fp = tx.card_fingerprint(la)
        self.assertIsNotNone(fp)
        self.assertEqual(fp["root"], 0)
        self.assertEqual(fp["switch"], real["switch"])
        self.assertEqual(fp["encore"], real["encore"])
        self.assertEqual(fp["volume_bytes"], real["volume_bytes"])


if __name__ == "__main__":
    unittest.main()
