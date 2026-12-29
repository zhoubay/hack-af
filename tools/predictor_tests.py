"""Run standalone predictor regressions inside the isolated NumPy runner."""
import os
import unittest


if __name__ == "__main__":
    os.environ["HACK_AF_PREDICTOR_TESTS"] = "1"
    suite = unittest.defaultTestLoader.discover("tests", pattern="test_predictor_*.py")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.testsRun or result.skipped:
        raise SystemExit("Expected predictor tests to run without skips")
    raise SystemExit(0 if result.wasSuccessful() else 1)
