"""Regression and biophysical invariant checks for the bidirectional beam folder and SS v3."""
import importlib.util
import os
from pathlib import Path
import unittest

if __name__ != "__main__" and os.environ.get("HACK_AF_PREDICTOR_TESTS") != "1":
    raise unittest.SkipTest("Run predictor regressions in the isolated NumPy runner")

import numpy as np


SOURCE = Path(__file__).resolve().parents[1] / "submission" / "predict.py"
SPEC = importlib.util.spec_from_file_location("beam_predict", SOURCE)
model = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(model)


class BiophysicalBeamTests(unittest.TestCase):
    def test_backward_kinematics_exact_inverse_of_forward(self):
        rng = np.random.default_rng(2026)
        for length in (5, 17, 36):
            codes = rng.integers(len(model.EXT_STATES), size=(4, length))
            fwd, end_o, end_a = model.extend_ext(np.zeros(3), np.eye(3), codes)
            for idx in range(4):
                bwd, start_o, start_a = model.extend_bwd(end_o[idx], end_a[idx], codes[idx:idx + 1])
                np.testing.assert_allclose(bwd[0], fwd[idx], atol=1e-10)
                np.testing.assert_allclose(start_o[0], np.zeros(3), atol=1e-10)
                np.testing.assert_allclose(start_a[0], np.eye(3), atol=1e-10)
            cn = np.linalg.norm(fwd[:, 1:, 0] - fwd[:, :-1, 2], axis=-1)
            np.testing.assert_allclose(cn, 1.329, atol=1e-10)

    def test_virtual_cb_tetrahedral_geometry(self):
        codes = np.array([[0] * 12, [3] * 12], dtype=int)
        coords = model.extend_ext(np.zeros(3), np.eye(3), codes)[0]
        cb = model.virtual_cb(coords)
        ca = coords[:, :, 1, :]
        n_at = coords[:, :, 0, :]
        c_at = coords[:, :, 2, :]
        bond = np.linalg.norm(cb - ca, axis=-1)
        np.testing.assert_allclose(bond, 1.53, atol=0.05)
        u_n = (n_at - ca) / np.linalg.norm(n_at - ca, axis=-1, keepdims=True)
        u_c = (c_at - ca) / np.linalg.norm(c_at - ca, axis=-1, keepdims=True)
        u_b = (cb - ca) / np.linalg.norm(cb - ca, axis=-1, keepdims=True)
        ang_n = np.rad2deg(np.arccos(np.clip(np.sum(u_n * u_b, axis=-1), -1.0, 1.0)))
        ang_c = np.rad2deg(np.arccos(np.clip(np.sum(u_c * u_b, axis=-1), -1.0, 1.0)))
        self.assertTrue(np.all((ang_n > 105.0) & (ang_n < 115.0)))
        self.assertTrue(np.all((ang_c > 105.0) & (ang_c < 115.0)))
        chiral = np.sum(np.cross(u_n, u_c) * u_b, axis=-1)
        self.assertTrue(np.all(chiral > 0.5))

    def test_hse_up_distinguishes_inward_vs_outward_sidechains(self):
        ca = np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 0.0],
                       [6.0, 0.0, 0.0], [7.0, 1.0, 0.0], [7.0, -1.0, 0.0],
                       [8.0, 0.0, 1.0], [8.0, 0.0, -1.0]], dtype=float)
        cb = ca.copy()
        cb[0] = [1.5, 0.0, 0.0]
        cb[1] = [-1.5, 0.0, 0.0]
        d2 = model._d2_blas(cb)
        nl = np.abs(np.arange(len(ca))[:, None] - np.arange(len(ca))[None, :]) >= 2
        hse = model.compute_hse_up(ca, cb, d2, nl)
        self.assertGreater(float(hse[0]), float(hse[1]))
        self.assertEqual(float(hse[0]), 5.0)
        self.assertEqual(float(hse[1]), 0.0)

    def test_blocks_hinge_and_bwd_exact_partition(self):
        for labels in (
            "CCCCCCCCCCCC",
            "CCCHHHHHHHHCCCEEEEECCCHHHHHHCCC",
            "HHHHHHHHHHHHHHHHHHHH",
            "EEEECCCCCCCCCCCEEEE",
            "C",
        ):
            fwd = list(model.blocks_hinge(labels))
            self.assertEqual(fwd[0][0], 0)
            self.assertEqual(fwd[-1][1], len(labels))
            for (_, b), (a2, _) in zip(fwd, fwd[1:]):
                self.assertEqual(b, a2)
            bwd = model.blocks_hinge_bwd(labels)
            covered = sorted(bwd)
            self.assertEqual(covered[0][0], 0)
            self.assertEqual(covered[-1][1], len(labels))
            for (_, b), (a2, _) in zip(covered, covered[1:]):
                self.assertEqual(b, a2)

    def test_secondary_v3_respects_gap_and_short_sequences(self):
        for short_seq in ("A", "ACDEF", "ACDEFGHIK"):
            lab = model.predict_secondary_v3(short_seq)
            self.assertEqual(len(lab), len(short_seq))
            self.assertTrue(set(lab) <= {"H", "E", "C"})

        helix_seq = "AEAAAKAEAAAKAEAAAKAEAAAKAEAAAKAEAAAK"
        h_lab = model.predict_secondary_v3(helix_seq)
        self.assertEqual(len(h_lab), len(helix_seq))
        self.assertGreater(h_lab.count("H"), len(helix_seq) // 2)

        mixed_seq = "GSVTVTIVNGKTYTFEVKGSPAAAEAAAKAAAEAAAKGSVTVTIVNG"
        m_lab = model.predict_secondary_v3(mixed_seq)
        self.assertEqual(len(m_lab), len(mixed_seq))
        self.assertTrue(set(m_lab) <= {"H", "E", "C"})
        for bad in ("HE", "EH", "HCH", "ECE", "HCE", "ECH"):
            self.assertNotIn(bad, m_lab)

    def test_predict_deterministic_centered_and_clash_free(self):
        for seq in ("ACDEFGH", "MKVTVTIVNGKTYTFEVKGSPAAAEAAAKAAAEAAAKGSVTVTIVN"):
            pdb1 = model.predict(seq, 42)
            pdb2 = model.predict(seq, 42)
            self.assertEqual(pdb1, pdb2)
            atoms = []
            for line in pdb1.splitlines():
                if line.startswith("ATOM  "):
                    atoms.append((
                        line[12:16].strip(),
                        int(line[22:26]),
                        float(line[30:38]),
                        float(line[38:46]),
                        float(line[46:54]),
                    ))
            self.assertEqual(len(atoms), 4 * len(seq))
            coords = np.array([[a[2], a[3], a[4]] for a in atoms]).reshape(len(seq), 4, 3)
            ca = coords[:, 1, :]
            np.testing.assert_allclose(ca.mean(axis=0), np.zeros(3), atol=1e-2)
            flat = coords.reshape(-1, 3)
            d2 = model.distances(flat, flat).reshape(len(seq), 4, len(seq), 4).min(axis=(1, 3))
            mask = np.tril(np.ones((len(seq), len(seq)), dtype=bool), -2)
            if mask.any():
                self.assertGreaterEqual(float(np.sqrt(d2[mask].min())), 2.04)


if __name__ == "__main__":
    unittest.main()
