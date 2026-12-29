"""Choose which weight columns get error correction when there isn't enough for all of them."""

from __future__ import annotations

import numpy as np

Shapes = dict[str, tuple[int, int]]


def pick_columns(shapes: Shapes, share: float, scores: dict[str, np.ndarray] | None = None, seed: int = 99) -> tuple[dict[str, np.ndarray], float]:
    """Columns to protect in each matrix, using at most this share of all weights.

    scores holds one number per column, the damage a flipped top bit is expected
    to do there. The best damage per protected weight goes first. Without scores
    the columns are drawn at random, which is the control. Returns the columns
    and the share of weights they hold.
    """
    names = list(shapes)
    matrix = np.concatenate([np.full(shapes[n][1], i) for i, n in enumerate(names)])
    column = np.concatenate([np.arange(shapes[n][1]) for n in names])
    size = np.concatenate([np.full(shapes[n][1], float(shapes[n][0])) for n in names])
    if scores is None:
        order = np.random.default_rng(seed).permutation(len(size))
    else:
        order = np.argsort(-np.concatenate([scores[n] for n in names]) / size, kind="stable")
    total = size.sum()
    take = order[np.cumsum(size[order]) <= share * total]
    aim = {n: np.sort(column[take[matrix[take] == i]]) for i, n in enumerate(names)}
    return {n: c for n, c in aim.items() if len(c)}, float(size[take].sum() / total)
