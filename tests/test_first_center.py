"""Check the choice of centroid in R005 with synthetic CA positions."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "submission"))
from predict import rank


def test_first_center():
    prefix = np.empty((0, 4, 3))
    options = np.zeros((2, 3, 4, 3))
    # Isolate compactness with no close nonadjacent pairs or buried tips.
    options[:, :, 1, 0] = [[0, 5, 10], [0, 4, 8]]
    weights = np.ones(3)
    assert rank(prefix, options, weights).tolist() == [1, 0]
    # A separate change of origin for each candidate leaves its score intact.
    options[1, :, 1, 0] += 20
    assert rank(prefix, options, weights).tolist() == [1, 0]
    # Once a prefix exists, distance from that prefix should matter.
    prefix = np.zeros((1, 4, 3))
    prefix[0, 1, 0] = -5
    assert rank(prefix, options, weights).tolist() == [0, 1]


if __name__ == "__main__":
    test_first_center()
