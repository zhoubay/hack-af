"""Synthetic checks for choosing a whole walk in the isolated predictor suite."""
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

if __name__ != "__main__" and os.environ.get("HACK_AF_PREDICTOR_TESTS") != "1":
    raise unittest.SkipTest("Run predictor regressions in the isolated NumPy runner")

import numpy as np


SOURCE = Path(__file__).resolve().parents[1] / "submission" / "predict.py"
SPEC = importlib.util.spec_from_file_location("consensus_predict", SOURCE)
predict = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(predict)


class ConsensusTests(unittest.TestCase):
    def test_longer_gap_breaks_tie_and_preserves_first_matching_walk(self):
        # All gap-four distances equal one. Gap-eight distances are zero
        # for the first walk and two for both poses of the second.
        folded = np.zeros((16, 4, 3))
        folded[:, 1, 0] = np.repeat([0, 1, 0, 1], 4)
        straight = np.zeros_like(folded)
        straight[:, 1, 0] = np.repeat([0, 1, 2, 3], 4)
        rotated = straight[:, :, [2, 0, 1]] + [12, 5, -4]
        self.assertIs(predict.consensus([folded, straight, rotated]), straight)

    def test_failed_walks_do_not_vote(self):
        complete = np.zeros((8, 4, 3))
        with patch.object(predict, "build", side_effect=[None] * 8 + [complete]):
            self.assertIs(predict.sample_backbone("A" * 8, "C" * 8, None), complete)

    def test_all_failures_keep_original_helix(self):
        with patch.object(predict, "build", return_value=None) as build:
            result = predict.sample_backbone("A" * 8, "C" * 8, None)
        self.assertEqual(build.call_count, 9)
        expected = predict.extend(np.zeros(3), np.eye(3), np.zeros((1, 8), int))[0][0]
        np.testing.assert_array_equal(result, expected)


if __name__ == "__main__":
    unittest.main()
