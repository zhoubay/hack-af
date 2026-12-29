"""Isolated checks for the segment bonus using synthetic, fixed local evidence."""
import importlib.util
import os
from pathlib import Path
import unittest

if __name__ != "__main__" and os.environ.get("HACK_AF_PREDICTOR_TESTS") != "1":
    raise unittest.SkipTest("Run predictor regressions in the isolated NumPy runner")

import numpy as np


SOURCE = Path(__file__).resolve().parents[1] / "submission" / "predict.py"
SPEC = importlib.util.spec_from_file_location("segment_faces_predict", SOURCE)
predict = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(predict)


class SegmentFaceTests(unittest.TestCase):

    def test_same_composition_can_change_helix_decision(self):
        # Eight local scores total 1.52, below the 1.8 start cost.
        h, e = np.full(8, 0.21), np.zeros(8)
        self.assertEqual(predict.decode("AQQAAQQA", h, e), "H" * 8)
        self.assertEqual(predict.decode("AAAAQQQQ", h, e), "C" * 8)

    def test_same_composition_can_change_strand_decision(self):
        # Six local scores total 1.50, below the 1.87 start and length costs.
        h, e = np.zeros(6), np.full(6, 0.40)
        self.assertEqual(predict.decode("AQAQAQ", h, e), "E" * 6)
        self.assertEqual(predict.decode("AAAQQQ", h, e), "C" * 6)

    def test_strand_bonus_uses_exclusive_stop_and_is_capped(self):
        mask = np.array([0, 0, 1, 0, 1, 0, 1], dtype=float)
        bonus = predict.face_bonus(mask, 3, 8, 180)
        # At width four, alternating sites give power 4 and expectation 4/3.
        self.assertAlmostEqual(bonus[4, 5], 0.225)
        self.assertAlmostEqual(bonus[6, 7], 0.45)
        self.assertEqual(bonus[4, 4], 0.0)

    def test_no_bonus_for_nearly_uniform_or_uniform_segments(self):
        for minority in (0, 1):
            mask = np.zeros(12)
            mask[3] = minority
            for sites in (mask, 1 - mask):
                with np.errstate(divide="raise", invalid="raise"):
                    self.assertFalse(predict.face_bonus(sites, 6, 25, 100).any())


if __name__ == "__main__":
    unittest.main()
