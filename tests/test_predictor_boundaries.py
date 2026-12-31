"""Boundary rules on invented labels only. Run inside the isolated test runner."""
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

if __name__ != "__main__" and os.environ.get("HACK_AF_PREDICTOR_TESTS") != "1":
    raise unittest.SkipTest("Run predictor regressions in the isolated NumPy runner")

SOURCE = Path(__file__).resolve().parents[1] / "submission" / "predict.py"
SPEC = importlib.util.spec_from_file_location("boundary_predict", SOURCE)
model = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(model)


class BoundaryTests(unittest.TestCase):
    def check(self, labels, expected, prolines=()):
        sequence = ''.join('P' if i in prolines else 'S' for i in range(len(labels)))
        actual = model.extend_helix_ends(sequence, labels)
        self.assertEqual(actual, expected)
        self.assertEqual(len(actual), len(labels))
        self.assertEqual(model.extend_helix_ends(sequence[::-1], labels[::-1]), expected[::-1])

    def test_threshold_and_radius(self):
        short = 'CCC' + 'H'*17 + 'CCC'
        self.check(short, short)
        self.check('CCC' + 'H'*18 + 'CCC', 'C' + 'H'*22 + 'C')

    def test_termini_do_not_wrap(self):
        self.check('H'*18 + 'CCCCC', 'H'*20 + 'CCC')
        self.check('C' + 'H'*18, 'H'*19)
        self.check('H'*23, 'H'*23)
        self.check('CE'*20, 'CE'*20)

    def test_proline_is_a_barrier_on_each_side(self):
        labels = 'CCC' + 'H'*18 + 'CCC'
        self.check(labels, 'CCC' + 'H'*19 + 'CC', (2, 22))
        self.check(labels, 'CC' + 'H'*19 + 'CCC', (1, 21))

    def test_stop_at_strands_and_other_runs(self):
        self.check('CE' + 'H'*18 + 'CEC', 'CE' + 'H'*19 + 'EC')
        self.check('H'*18 + 'C' + 'H'*7 + 'CC', 'H'*26 + 'CC')

    def test_no_cascade_or_repeated_pass(self):
        self.check('H'*18 + 'CC' + 'H'*17 + 'CCC', 'H'*37 + 'CCC')
        self.check('H'*18 + 'CCCC' + 'H'*18, 'H'*40)
        self.check('H'*18 + 'CCCCC' + 'H'*18, 'H'*20 + 'C' + 'H'*20)

    def test_final_labels_are_used_once(self):
        original = 'CCCC' + 'H'*18 + 'CCCC'
        with patch.object(model, 'revise_segments', return_value=original):
            self.assertEqual(model.secondary('S'*26), 'CC' + 'H'*22 + 'CC')


if __name__ == "__main__":
    unittest.main()
