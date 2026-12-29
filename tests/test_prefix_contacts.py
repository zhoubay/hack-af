"""Synthetic checks for the R005 contact reward across a block join."""
import importlib.util
import os
from pathlib import Path
import unittest

if __name__ != "__main__" and os.environ.get("HACK_AF_PREDICTOR_TESTS") != "1":
    raise unittest.SkipTest("Run predictor regressions in the isolated NumPy runner")

import numpy as np


SOURCE = Path(__file__).resolve().parents[1] / "submission" / "predict.py"
SPEC = importlib.util.spec_from_file_location("prefix_predict", SOURCE)
predict = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(predict)


class PrefixContactTests(unittest.TestCase):
    def setUp(self):
        # Only the first CA is six or more positions before the next site.
        self.old = np.zeros((6, 4, 3))
        self.old[:, 1] = [[11, 0, 0], [-6, 5, 0], [-6, -5, 0],
                          [0, 0, 8], [0, 0, -8], [1, 0, 0]]

    def order(self, points):
        options = np.zeros((len(points), 1, 4, 3))
        options[:, 0, 1] = points
        return predict.rank(self.old, options, np.ones(1)).tolist()

    def test_contact_can_outweigh_centroid_distance(self):
        # Squared radii 17 and 25. Only the second earns the 64-unit bonus.
        self.assertEqual(self.order([[1, 4, 0], [5, 0, 0]]), [1, 0])

    def test_local_contact_is_ignored(self):
        # Keep the same point cloud but move the contact to a gap of five.
        self.old[[0, 1]] = self.old[[1, 0]]
        self.assertEqual(self.order([[1, 4, 0], [5, 0, 0]]), [0, 1])

    def test_contact_reward_plateaus(self):
        # Move the centroid to x=1.5. The contact at 5 A would win without
        # saturation (11 units of extra bonus against 8 units of radius cost).
        self.old[1:3, 1, 0] = -1.5
        self.assertEqual(self.order([[6, 0, 0], [5, 0, 0]]), [1, 0])


if __name__ == "__main__":
    unittest.main()
