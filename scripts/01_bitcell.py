"""Simulate read stability across supply voltage and write results/bitcell.json."""
import argparse
import json
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path

from brownout.bitcell import DEVICES, read_stability, sigma_vth

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--pdk", type=Path, default=os.environ.get("SKY130_FD_PR"), required="SKY130_FD_PR" not in os.environ)
ap.add_argument("--halves", type=int, default=2000)
ap.add_argument("--workers", type=int, default=4)
ap.add_argument("--out", type=Path, default=Path("results/bitcell.json"))
a = ap.parse_args()

VDDS = [0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90, 1.00, 1.20]
CONDITIONS = [("tt", 25.0), ("tt", 85.0)]
# Process corners only need to show how far the curve shifts.
CORNERS = [("sf", 25.0), ("fs", 25.0), ("ss", 25.0), ("ff", 25.0)]


def job(c):
    (corner, temp), vdd = c
    return corner, temp, read_stability(a.pdk, corner, vdd, a.halves if c[0] in CONDITIONS else a.halves // 4, seed=int(vdd * 1000), temp=temp, boots=60)


if __name__ == "__main__":
    jobs = [(c, v) for c in CONDITIONS + CORNERS for v in VDDS]
    curves = {}
    with ProcessPoolExecutor(a.workers) as ex:
        for corner, temp, r in ex.map(job, jobs):
            curves.setdefault(f"{corner}_{temp:.0f}C", []).append(asdict(r))
            print(f"{corner} {temp:.0f}C {r.vdd:.2f} V  SNM {r.mean*1e3:6.1f} +- {r.sigma*1e3:4.1f} mV  "
                  f"BER direct {r.ber_direct:.2e}  fit {r.ber_fit:.2e} [{r.ber_lo:.1e}, {r.ber_hi:.1e}]", flush=True)
    a.out.write_text(json.dumps({
        "kind": "simulation, SKY130 PDK models in ngspice, not silicon measurements",
        "halves": a.halves,
        "sigma_vth_mV": {k: sigma_vth(k) * 1e3 for k in DEVICES},
        "curves": curves}, indent=1))
