"""Distinguish explicit four-site proposals from independent sampling."""
import importlib.util
import os
from pathlib import Path
import unittest

if __name__ != "__main__" and os.environ.get("HACK_AF_PREDICTOR_TESTS") != "1":
    raise unittest.SkipTest("Run predictor regressions in the isolated NumPy runner")

import numpy as np


SOURCE = Path(__file__).resolve().parents[1] / "submission" / "predict.py"
SPEC = importlib.util.spec_from_file_location("turn_predict", SOURCE)
predict = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(predict)


class LastChoice:
    """Make all independent draws visible by avoiding state zero."""

    def integers(self, high, size):
        return np.full(size, high - 1, dtype=int)


class ShortTurnTests(unittest.TestCase):

    def test_disjoint_rows_keep_surrounding_draws(self):
        ids = predict.candidates("A"*7, "C"*7, LastChoice(), False)
        expected = np.full((48, 7), 9)
        for start in range(4):
            expected[6*start:6*(start+1), start:start+4] = 0
        np.testing.assert_array_equal(ids, expected)

    def test_no_context_needs_only_one_copy(self):
        ids = predict.candidates("AAAA", "CCCC", LastChoice(), False)
        np.testing.assert_array_equal(ids[0], 0)
        np.testing.assert_array_equal(ids[1:], 9)

    def test_special_residues_and_regular_segment_stop_windows(self):
        for aa, code in (("P", 7), ("G", 3)):
            ids = predict.candidates("AAA" + aa + "AAAAA", "CCCCCCEEE", LastChoice(), False)
            expected = np.tile([9, 9, 9, code, 9, 9, 6, 6, 6], (48, 1))
            np.testing.assert_array_equal(ids, expected)

    def test_regular_run_and_random_stream_are_unchanged(self):
        rng = np.random.default_rng(17)
        reference = np.random.default_rng(17)
        ids = predict.candidates("A"*10, "CCCC" + "H"*6, rng, False)
        for _ in range(4):
            reference.integers(11, size=48)
        for i in range(4, 10):
            expected = np.array([0, 0, 0, 1, 2])[reference.integers(5, size=48)]
            np.testing.assert_array_equal(ids[:, i], expected)
        np.testing.assert_array_equal(rng.integers(100, size=48), reference.integers(100, size=48))

    def test_retry_uses_original_sampler(self):
        ids = predict.candidates("A"*7, "C"*7, LastChoice(), True)
        np.testing.assert_array_equal(ids[:, :3], len(predict.STATES) - 1)
        np.testing.assert_array_equal(ids[:, 3:], 9)


if __name__ == "__main__":
    unittest.main()
