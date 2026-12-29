"""Regression checks for the separate R005 compactness and tip centers."""
import importlib.util
import os
from pathlib import Path
import unittest

# Offline discovery must never import submission code, even on a host with NumPy.
if __name__ != "__main__" and os.environ.get("HACK_AF_PREDICTOR_TESTS") != "1":
    raise unittest.SkipTest("Run predictor regressions in the isolated NumPy runner")

import numpy as np


SOURCE = Path(__file__).resolve().parents[1] / "submission" / "predict.py"
SPEC = importlib.util.spec_from_file_location("r005_predict", SOURCE)
predict = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(predict)


def options_from_ca(points):
    ca = np.asarray(points, dtype=float)
    options = np.zeros((len(ca), ca.shape[1], 4, 3))
    options[:, :, 1, :] = ca
    return options


class FirstBlockRankTests(unittest.TestCase):

    def test_compactness_uses_candidate_centroid(self):
        # Both tips are beyond the penalty radius. No nonadjacent
        # CA pair incurs a packing penalty. With unit weights the
        # centered sums are 56 and 63, versus 160 and 148 at origin.
        options = options_from_ca([
            [[0, 0, 0], [4, 0, 0], [8, 0, 0], [8, 4, 0]],
            [[0, 0, 0], [4, 0, 0], [4, 4, 0], [6, 8, 0]],
        ])
        old = np.empty((0, 4, 3))
        order = predict.rank(old, options, np.ones(4))
        np.testing.assert_array_equal(order, [0, 1])

    def test_tip_still_uses_origin(self):
        # Synthetic translated fragments isolate the tip term.
        # Translation leaves centered compactness and pair distances
        # unchanged. Only candidate 0 ends at the origin.
        options = options_from_ca([
            [[-8, 0, 0], [-4, 0, 0], [0, 0, 0]],
            [[0, 0, 0], [4, 0, 0], [8, 0, 0]],
        ])
        order = predict.rank(np.empty((0, 4, 3)), options, np.ones(3))
        np.testing.assert_array_equal(order, [1, 0])

    def test_nonempty_prefix_keeps_prefix_center(self):
        # Both options have identical internal geometry and clear
        # nonadjacent distances. The nearer block should rank first.
        old = np.zeros((1, 4, 3))
        options = options_from_ca([
            [[8, 0, 0], [12, 0, 0], [16, 0, 0]],
            [[4, 0, 0], [8, 0, 0], [12, 0, 0]],
        ])
        order = predict.rank(old, options, np.ones(3))
        np.testing.assert_array_equal(order, [1, 0])


if __name__ == "__main__":
    unittest.main()
