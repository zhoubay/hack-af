"""Whole-chain selection by contact contrast. Run in the isolated runner."""
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

if __name__ != "__main__" and os.environ.get("HACK_AF_PREDICTOR_TESTS") != "1":
    raise unittest.SkipTest("Run predictor regressions in the isolated NumPy runner")

import numpy as np


SOURCE = Path(__file__).resolve().parents[1] / "submission" / "predict.py"
SPEC = importlib.util.spec_from_file_location("core_predict", SOURCE)
predict = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(predict)


def model(*pairs):
    """Eight synthetic CA sites, separated except at the listed pairs."""
    chain = np.zeros((8, 4, 3))
    chain[:, 1, 0] = 40.0 * np.arange(8)
    for i, j, length in pairs:
        chain[j, 1, 0] = chain[i, 1, 0] + length
    return chain


class CoreChoiceTests(unittest.TestCase):
    def test_contact_preference_follows_sequence_even_against_majority(self):
        left = model((0, 6, 7.0))
        right = model((1, 7, 7.0))
        # Four identical maps would win a median-distance vote.
        chains = [left] * 4 + [right]
        self.assertIs(predict.core_choice("EAEEEEEA", chains), right)
        self.assertIs(predict.core_choice("AEEEEEAE", chains), left)

    def test_extra_polar_contacts_do_not_win_by_density(self):
        dense = model((0, 6, 7.0), (1, 7, 7.0))
        selective = model((0, 6, 7.0))
        self.assertIs(predict.core_choice("AEEEEEAE", [dense, selective]), selective)

    def test_a_mixed_contact_counts_at_both_ends(self):
        mixed = model((0, 6, 7.0))
        empty = model()
        self.assertIs(predict.core_choice("AEEEEEEE", [empty, mixed]), mixed)
        self.assertIs(predict.core_choice("AAAAAAEA", [empty, mixed]), empty)

    def test_separation_and_distance_cutoffs_are_inclusive(self):
        local = model((0, 5, 7.0))
        outside = model((0, 6, 8.01))
        boundary = model((0, 6, 8.0))
        self.assertIs(predict.core_choice("AEEEEAAE", [local, outside, boundary]), boundary)

    def test_positive_ties_keep_the_earliest_intact_chain(self):
        first = model((0, 6, 7.0))
        moved = first[:, :, [1, 2, 0]] + np.array([17.0, -5.0, 8.0])
        empty = model()
        self.assertIs(predict.core_choice("AEEEEEAE", [empty, first, moved]), first)
        self.assertIs(predict.core_choice("AEEEEEAE", [empty, moved, first]), moved)

    def test_no_positive_signal_preserves_first_draw(self):
        first = model((1, 7, 7.0))
        self.assertIs(predict.core_choice("AEEEEEAE", [first, model()]), first)
        for seq in ("A" * 8, "E" * 8):
            self.assertIs(predict.core_choice(seq, [first, model((0, 6, 7.0))]), first)

    def test_seeded_first_draw_and_repeatability(self):
        seq = predict.AA * 3
        baseline = predict.build(seq, predict.secondary(seq), np.random.default_rng(42))
        with patch.object(predict, "core_choice", wraps=predict.core_choice) as choose:
            initial = predict.predict(seq, 42)
        choose.assert_called_once()
        draws = choose.call_args.args[1]
        self.assertEqual(len(draws), 5)
        np.testing.assert_array_equal(draws[0], baseline)
        predict.predict(seq, 43)
        self.assertEqual(initial, predict.predict(seq, 42))
        self.assertEqual(sum(line.startswith("ATOM  ") for line in initial.splitlines()), 4*len(seq))


if __name__ == "__main__":
    unittest.main()
