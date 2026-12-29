import numpy as np
import pytest

from brownout.aim import pick_columns

SHAPES = {"tall": (1000, 4), "short": (10, 50)}


def test_ranks_by_damage_per_weight_and_stays_in_budget():
    scores = {"tall": np.array([5.0, 0, 900, 0]), "short": np.zeros(50)}
    scores["short"][[7, 30]] = 10  # 1 per weight, ahead of 900 / 1000
    aim, share = pick_columns(SHAPES, 0.0045, scores)
    assert aim.keys() == {"short"} and aim["short"].tolist() == [7, 30]
    assert share == pytest.approx(20 / 4500)
    aim, _ = pick_columns(SHAPES, 1020 / 4500, scores)
    assert aim["tall"].tolist() == [2]


def test_random_control_uses_the_same_budget():
    aim, share = pick_columns(SHAPES, 0.5)
    assert 0 < share <= 0.5 and sum(SHAPES[n][0] * len(c) for n, c in aim.items()) == pytest.approx(share * 4500)
