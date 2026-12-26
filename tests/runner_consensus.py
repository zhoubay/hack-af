"""Run inside the prediction image with the mounts in rules/README.md."""
from pathlib import Path
import sys
import unittest

import numpy as np


def trace(span):
    # Only the endpoints of a four-site trace qualify at sequence gap >= 3.
    chain = np.zeros((4, 4, 3))
    chain[-1, 1, 0] = span
    return chain


class ConsensusTests(unittest.TestCase):
    def test_selects_original_chain_and_ignores_local_pairs(self):
        chains = [trace(d) for d in (80, 2, 4, 3, 5)]
        chains[2][1:3, 1, :] = 999
        self.assertIs(consensus(chains), chains[2])

    def test_independent_rigid_motions(self):
        chains = [trace(d) for d in (3, 2, 1, 4, 5)]
        chains[0] = chains[0][..., [1, 2, 0]] + [30, -2, 8]
        self.assertIs(consensus(chains), chains[0])

    def test_first_of_equal_minima(self):
        chains = [trace(d) for d in (1, 3, 3, 4, 9)]
        self.assertIs(consensus(chains), chains[1])

    def test_medians_need_not_describe_an_existing_chain(self):
        chains = []
        for a, b in [(1, 100), (2, 10), (3, 2), (4, 8), (5, 3)]:
            chain = np.zeros((5, 4, 3))
            chain[3:, 1, 0] = [a, b]
            chains.append(chain)
        # The three distances are (a, b, b). The median map is (3, 8, 8).
        self.assertIs(consensus(chains), chains[3])

    def test_no_eligible_pair(self):
        chains = [trace(d)[:3] for d in range(5)]
        self.assertIs(consensus(chains), chains[0])


if __name__ == "__main__":
    submission = Path(__file__).resolve().parent / "submission"
    if not (submission / "predict.py").is_file():
        raise SystemExit("Use the isolated runner command in rules/README.md")
    sys.path.insert(0, str(submission))
    from predict import consensus

    unittest.main()
