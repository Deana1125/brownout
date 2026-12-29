"""Draw site/chart.png for the README from results/summary.json."""
import json
from pathlib import Path

import matplotlib
import numpy as np

from brownout.curve import VoltageCurve

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

S = json.loads(Path("results/summary.json").read_text())
curve = VoltageCurve(Path("results/bitcell.json"))
STYLE = {"none": ("No protection", "#d3220c"), "aim": ("1 bit in 8, for 1% of weights", "#7a5cc9"), "top1": ("1 bit in 8", "#1d5fd1"),
         "top2": ("2 bits in 8", "#00937a"), "top4": ("4 bits in 8", "#b0287f"), "all": ("Every bit", "#1a1405")}

plt.rcParams.update({"font.size": 12, "font.family": "DejaVu Sans"})
fig, ax = plt.subplots(figsize=(9, 4.6), dpi=160)
for key, (label, color) in STYLE.items():
    # Chips dropped from the sweep had already scored zero at a higher voltage.
    pts = [(float(curve.vdd(float(b))), np.array(q + [0.0] * (S["chips"] - len(q))) * 100)
           for b, q in S["schemes"][key]["quiz"].items() if q]
    v = [p[0] for p in pts]
    ax.fill_between(v, [p[1].min() for p in pts], [p[1].max() for p in pts], color=color, alpha=0.10, lw=0)
    ax.plot(v, [p[1].mean() for p in pts], color=color, lw=2, marker="o", ms=6, mec="white", mew=1.5, label=label)
ax.invert_xaxis()
ax.set_ylim(0, 100)
ax.set_yticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"])
ax.set_xlabel("Memory supply voltage (V), falling to the right. Simulated, typical SKY130 silicon at 25 °C")
ax.set_title(f"Quiz score as the memory voltage drops: mean and range of {S['chips']} simulated chips", loc="left", fontsize=12.5)
ax.grid(axis="y", color="#e3ddca", lw=0.8)
ax.set_axisbelow(True)
for side in ("top", "right", "left"):
    ax.spines[side].set_visible(False)
ax.tick_params(length=0)
ax.legend(frameon=False, loc="lower left", title="Error correction covers", alignment="left")
fig.tight_layout()
fig.savefig("site/chart.png")
