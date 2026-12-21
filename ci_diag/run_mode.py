"""Diagnostic only (do not merge): run the suite under a GC mode.

gcoff: cyclic GC disabled for the whole run.
gcforce: a full collection on the main thread after every test's
cleanups, so cyclic garbage is freed at a known point.
"""
import gc
import sys
import unittest

mode = sys.argv[1]
if mode == "gcoff":
    gc.disable()
elif mode == "gcforce":
    _orig = unittest.TestCase.doCleanups

    def doCleanups(self):
        result = _orig(self)
        gc.collect()
        return result
    unittest.TestCase.doCleanups = doCleanups

unittest.main(module=None, argv=["diag", "discover", "-s", "tests"],
              verbosity=2)
