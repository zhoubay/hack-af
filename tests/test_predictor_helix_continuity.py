"""Synthetic helix propagation and continuity checks, independent of the panel."""
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

if __name__ != "__main__" and os.environ.get("HACK_AF_PREDICTOR_TESTS") != "1":
    raise unittest.SkipTest("Run predictor regressions in the isolated NumPy runner")

import numpy as np


SOURCE = Path(__file__).resolve().parents[1] / "submission" / "predict.py"
SPEC = importlib.util.spec_from_file_location("continuity_predict", SOURCE)
model = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(model)


class HelixContinuityTests(unittest.TestCase):
    def test_near_trans_only_for_helical_states(self):
        for i, (phi, psi) in enumerate(model.STATES):
            omega = 179. if i < 3 else 180.
            expected = (model.rotation(111.2, phi) @ model.rotation(116.2, psi)
                        @ model.rotation(121.7, omega))
            np.testing.assert_allclose(model.FRAME[i], expected)
            np.testing.assert_allclose(model.FRAME[i].T @ model.FRAME[i], np.eye(3),
                                       atol=1e-12)

    def test_axis_step_and_bonds(self):
        coords = model.extend(np.zeros(3), np.eye(3), np.zeros((1, 80), int))[0][0]
        ca = coords[:, 1]
        rise = np.linalg.norm(ca[-1] - ca[0]) / (len(ca) - 1)
        self.assertTrue(1.49 < rise < 1.52)
        np.testing.assert_allclose(np.linalg.norm(coords[1:, 0] - coords[:-1, 2], axis=1),
                                   1.329, atol=1e-10)

    def test_two_cores_gap_and_flank_boundaries(self):
        for gap in (1, 2, 3, 7):
            core = np.array([True]*13 + [False]*gap + [True]*13)
            for width in (5, 6):
                labels = 'C'*(13-width) + 'H'*(width+gap+13)
                expected = labels
                if gap >= 3 and width >= 6:
                    expected = labels[:13] + 'C'*gap + labels[-13:]
                self.assertEqual(model.refine_helices('A'*len(core), labels, core), expected)

    def test_one_core_requires_overlap_and_no_proline_break(self):
        labels = 'H'*15 + 'C'*10 + 'H'*15 + 'C'*20
        core = np.zeros(60, bool)
        core[10:23] = True
        self.assertEqual(model.refine_helices('A'*40 + 'P' + 'A'*19, labels, core), 'H'*40 + 'C'*20)
        self.assertEqual(model.refine_helices('A'*20 + 'P' + 'A'*39, labels, core), labels)
        for mark in (np.zeros(60, bool), np.arange(60) >= 45):
            self.assertEqual(model.refine_helices('A'*40 + 'P' + 'A'*19, labels, mark), labels)

    def test_span_length_and_support(self):
        for size, count, joins in [(39, 30, False), (40, 26, False), (40, 27, True)]:
            core = np.arange(size) < 13
            labels = 'H'*13 + 'C'*(size-count) + 'H'*(count-13)
            actual = model.refine_helices('A'*size, labels, core)
            self.assertEqual(actual, 'H'*size if joins else labels)

    def test_second_pass_requires_support_and_no_core(self):
        for count, has_core, calls in [(19, False, 1), (20, False, 2), (20, True, 1)]:
            h = np.ones(50)
            e = -np.ones(50)
            seq = 'A'*19 + 'S'*31 if has_core else 'S'*50
            labels = 'H'*count + 'C'*(50-count)
            with patch.object(model, 'decode', return_value=labels) as decode:
                self.assertEqual(model.revise_segments(seq, h, e), labels)
                self.assertEqual(decode.call_count, calls)
                if calls == 2:
                    np.testing.assert_allclose(decode.call_args.args[0], h + 0.15)
                    np.testing.assert_array_equal(decode.call_args.args[1], e)
            np.testing.assert_array_equal(h, np.ones(50))


if __name__ == "__main__":
    unittest.main()
