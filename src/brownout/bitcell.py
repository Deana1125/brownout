"""Monte Carlo read stability of the SKY130 6T SRAM cell.

The cell is cut into its two halves. Each half is an inverter whose output is
also pulled up by an access transistor (word line on, bit line precharged),
which is the condition that makes a 6T cell easiest to flip. ngspice sweeps the
transfer curve of many independent halves in one deck; numpy then pairs halves
into cells and measures the static noise margin of each stored state.

Pairing M left halves with M right halves gives M*M cells for the price of 2M
transfer curves. The cells are not independent, so confidence intervals come
from bootstrapping the halves, never from the number of pairs.
"""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.special import ndtr, ndtri

P = "sky130_fd_pr__special_"
# Drawn sizes in um and the PDK's per-device Vth mismatch coefficients (V*um).
DEVICES = {
    "pull_down": (P + "nfet_latch", 0.21, 0.15, 5.289e-3),
    "access": (P + "nfet_pass", 0.14, 0.15, 5.589e-3),
    "pull_up": (P + "pfet_pass", 0.14, 0.15, 5.567e-3),
}


def sigma_vth(name: str) -> float:
    """Local Vth standard deviation in volts: slope / sqrt(W * L)."""
    _, width, length, slope = DEVICES[name]
    return slope / float(np.sqrt(width * length))


def netlist(pdk: Path, corner: str, vdd: float, dvth: np.ndarray, temp: float,
            out: str, step: float = 0.01) -> str:
    """One deck with len(dvth) half cells sharing the swept input node."""
    m = pdk / "models"
    c = pdk / "cells"
    lines = [
        f"* 6T half cells, corner={corner} vdd={vdd}",
        ".option scale=1e-6 gmin=1e-15",
        f".temp {temp}",
        ".param lv_dlc_rotweak=0",
        f'.include "{m}/corners/{corner}/specialized_cells.spice"',
    ]
    for dev in ("special_nfet_pass", "special_nfet_latch", "special_pfet_pass"):
        lines.append(f".param {P}{dev[8:]}__dlc_rotweak=0")
        lines.append(f'.include "{c}/{dev}/sky130_fd_pr__{dev}__mismatch.corner.spice"')
        lines.append(f'.include "{c}/{dev}/sky130_fd_pr__{dev}.pm3.spice"')
    lines += [f"vdd vdd 0 {vdd}", "vin in 0 0"]
    pd, ax, pu = (DEVICES[k][0] for k in ("pull_down", "access", "pull_up"))
    for i, (d_pd, d_ax, d_pu) in enumerate(dvth):
        # A positive dvth weakens the device: it lowers |Vgs| at the gate.
        lines += [
            f"vd{i} in gd{i} {d_pd:.6e}",
            f"vu{i} gu{i} in {d_pu:.6e}",
            f"va{i} vdd ga{i} {d_ax:.6e}",
            f"xd{i} q{i} gd{i} 0 0 {pd} w=0.21 l=0.15",
            f"xu{i} q{i} gu{i} vdd vdd {pu} w=0.14 l=0.15",
            f"xa{i} vdd ga{i} q{i} 0 {ax} w=0.14 l=0.15",
        ]
    outs = " ".join(f"v(q{i})" for i in range(len(dvth)))
    lines += [
        ".control",
        "set wr_singlescale", "set wr_vecnames",
        f"save {outs}",
        f"dc vin 0 {vdd} {step}",
        f"wrdata {out} {outs}",
        "quit", ".endc", ".end",
    ]
    return "\n".join(lines) + "\n"


def simulate_halves(pdk: Path, corner: str, vdd: float, dvth: np.ndarray,
                    temp: float = 25.0) -> tuple[np.ndarray, np.ndarray]:
    """Return (vin, vout) with vout shaped (halves, sweep points)."""
    with tempfile.TemporaryDirectory() as tmp:
        deck, out = Path(tmp) / "cell.spice", Path(tmp) / "out.txt"
        deck.write_text(netlist(pdk, corner, vdd, dvth, temp, str(out)))
        run = subprocess.run(["ngspice", "-b", str(deck)], capture_output=True, text=True)
        if not out.exists():
            raise RuntimeError(f"ngspice failed:\n{run.stdout[-1500:]}\n{run.stderr[-1500:]}")
        table = np.loadtxt(out, skiprows=1)
    if table.shape[1] != len(dvth) + 1:
        raise RuntimeError("unexpected ngspice output shape")
    return table[:, 0], table[:, 1:].T


def rotate(vin: np.ndarray, vout: np.ndarray, grid: np.ndarray, mirror: bool) -> np.ndarray:
    """Curve in 45-degree axes: v = (x+y)/sqrt2 as a function of u = (x-y)/sqrt2."""
    r = np.sqrt(2.0)
    res = np.empty((len(vout), len(grid)))
    for i, y in enumerate(vout):
        u, v = (vin - y) / r, (vin + y) / r
        if mirror:  # the other inverter has its input on the y axis
            u = -u[::-1]
            v = v[::-1]
        res[i] = np.interp(grid, u, v)
    return res


def margins(a: np.ndarray, b: np.ndarray, grid: np.ndarray, vdd: float) -> np.ndarray:
    """Signed noise margin, in volts, of the state with x high and y low.

    a and b are rotated curves broadcastable against each other. The margin is
    the side of the largest square in that lobe. It goes negative when the
    curves no longer cross there, meaning the state cannot be held at all.
    """
    lobe = grid > 0.15 * vdd
    return np.max((b - a)[..., lobe], axis=-1) / np.sqrt(2.0)


@dataclass
class ReadStability:
    vdd: float
    mean: float
    sigma: float
    ber_direct: float
    ber_fit: float
    ber_lo: float
    ber_hi: float


def pair_margins(ra: np.ndarray, rb: np.ndarray, grid: np.ndarray, vdd: float) -> np.ndarray:
    ra, rb = ra.astype(np.float32), rb.astype(np.float32)
    return np.stack([margins(a[None], rb, grid, vdd) for a in ra])


def tail_fit(snm: np.ndarray) -> float:
    """P(margin < 0) from a straight line through the lower tail in probit space."""
    q = np.array([1e-3, 3e-3, 1e-2, 3e-2, 1e-1])
    slope, icpt = np.polyfit(np.quantile(snm, q), ndtri(q), 1)
    return float(ndtr(icpt))


def read_stability(pdk: Path, corner: str, vdd: float, halves: int, seed: int,
                   temp: float = 25.0, boots: int = 200) -> ReadStability:
    rng = np.random.default_rng(seed)
    sig = np.array([sigma_vth(k) for k in ("pull_down", "access", "pull_up")])
    vin, vout = simulate_halves(pdk, corner, vdd, rng.normal(size=(2 * halves, 3)) * sig, temp)
    grid = np.linspace(-vdd / np.sqrt(2), vdd / np.sqrt(2), 241)
    ra = rotate(vin, vout[:halves], grid, mirror=False)
    rb = rotate(vin, vout[halves:], grid, mirror=True)
    snm = pair_margins(ra, rb, grid, vdd)
    boot = []
    for _ in range(boots):  # half the halves per axis, then rescaled below, keeps this quick
        i, j = rng.integers(halves, size=halves // 2), rng.integers(halves, size=halves // 2)
        boot.append(ndtri(tail_fit(snm[np.ix_(i, j)])))
    # Spread in probit units shrinks with the square root of the sample.
    fit = tail_fit(snm)
    mid = float(ndtri(fit))
    lo, hi = ndtr(mid + (np.quantile(boot, [0.025, 0.975]) - np.median(boot)) / np.sqrt(2))
    return ReadStability(vdd, float(snm.mean()), float(snm.std()), float((snm < 0).mean()),
                         fit, float(lo), float(hi))
