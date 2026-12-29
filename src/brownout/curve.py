"""Bit error rate as a smooth function of supply voltage."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy.special import ndtr, ndtri


class VoltageCurve:
    """Quadratic fit in probit space to the simulated points of one condition."""

    def __init__(self, path: Path, condition: str = "tt_25C"):
        pts = [r for r in json.loads(Path(path).read_text())["curves"][condition] if 1e-9 < r["ber_fit"] < 0.3]
        self.v = np.array([r["vdd"] for r in pts])
        self.z = ndtri([r["ber_fit"] for r in pts])
        self.poly = np.polyfit(self.v, self.z, 2)

    def ber(self, vdd):
        return ndtr(np.polyval(self.poly, vdd))

    def vdd(self, ber):
        grid = np.linspace(self.v.min(), self.v.max(), 4001)
        z = np.polyval(self.poly, grid)
        return np.interp(-ndtri(ber), -z, grid)
