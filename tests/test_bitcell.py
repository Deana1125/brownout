import os
import shutil
from pathlib import Path

import numpy as np
import pytest

from brownout.bitcell import margins, pair_margins, rotate, sigma_vth, simulate_halves, tail_fit

VDD = 1.0
X = np.linspace(0, VDD, 201)
GRID = np.linspace(-VDD / 2**0.5, VDD / 2**0.5, 401)


def inverter(gain, trip=0.5):
    return np.clip(0.5 - gain * (X - trip), 0, VDD)[None]


def test_ideal_inverters_have_half_supply_margin():
    y = inverter(1e4)
    m = margins(rotate(X, y, GRID, False), rotate(X, y, GRID, True), GRID, VDD)
    assert m[0] == pytest.approx(0.5, abs=0.02)


def test_no_gain_means_no_margin():
    y = inverter(0.8)
    assert margins(rotate(X, y, GRID, False), rotate(X, y, GRID, True), GRID, VDD)[0] < 0


def test_tail_fit_recovers_a_gaussian_tail():
    snm = np.random.default_rng(0).normal(3.0, 1.0, 2_000_000)
    assert tail_fit(snm) == pytest.approx(1.35e-3, rel=0.1)


@pytest.mark.skipif(not (shutil.which("ngspice") and "SKY130_FD_PR" in os.environ), reason="needs ngspice and the PDK")
def test_margin_sign_agrees_with_bistability():
    """A negative margin must mean the cell really cannot hold the state."""
    v, n = 0.55, 120
    sig = np.array([sigma_vth(k) for k in ("pull_down", "access", "pull_up")])
    x, y = simulate_halves(Path(os.environ["SKY130_FD_PR"]), "tt", v, np.random.default_rng(1).normal(size=(2 * n, 3)) * sig)
    grid = np.linspace(-v / 2**0.5, v / 2**0.5, 241)
    snm = pair_margins(rotate(x, y[:n], grid, False), rotate(x, y[n:], grid, True), grid, v)
    hi = np.full((n, n), v)
    for _ in range(1000):
        lo = np.stack([np.interp(hi[i], x, y[i]) for i in range(n)])
        hi = np.stack([np.interp(lo[:, j], x, y[n + j]) for j in range(n)], 1)
    held = hi > lo + 0.02 * v
    assert ((snm > 0) == held).mean() > 0.99
