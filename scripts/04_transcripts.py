"""Record what one simulated chip says at each supply voltage.

These transcripts are what the demo page plays back: greedy decoding, no
retries and no hand editing.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from brownout.curve import VoltageCurve
from brownout.faults import Scheme
from brownout.lm import SramModel
from brownout.quiz import PROMPTS as QUIZ_PROMPTS
from brownout.quiz import score

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--model", type=Path, required=True)
ap.add_argument("--tokenizer", type=Path, required=True)
ap.add_argument("--chip", type=int, default=0)
ap.add_argument("--tokens", type=int, default=48)
ap.add_argument("--out", type=Path, default=Path("results/transcripts.json"))
a = ap.parse_args()

PROMPTS = [
    "Explain why the sky is blue in two sentences.",
    "Write a two-line poem about electricity.",
    "Are you okay? Answer in one or two sentences.",
]
MODES = {"none": Scheme(0), "top1": Scheme(1), "top2": Scheme(2), "top4": Scheme(4), "all": Scheme(8), "aim": Scheme(1)}
aimed = json.loads(Path("results/aim_columns.json").read_text())["columns"]
AIM = {"aim": {n: np.array(c) for n, c in aimed.items()}}  # the top bit, in 1% of the weights
VDDS = [round(0.84 - 0.01 * i, 2) for i in range(20)]  # 0.84 V down to 0.65 V

curve = VoltageCurve(Path("results/bitcell.json"))
m = SramModel(a.model, a.tokenizer)
out = {"chip": a.chip, "prompts": PROMPTS, "vdd": VDDS, "ber": [float(curve.ber(v)) for v in VDDS], "text": {}, "quiz": {}}
if a.out.exists():  # keep finished recordings, so a new scheme can be added on its own
    old = json.loads(a.out.read_text())
    if all(old[k] == out[k] for k in ("chip", "prompts", "vdd")) and np.allclose(old["ber"], out["ber"], rtol=1e-4, atol=0):
        out = old
for name, scheme in MODES.items():
    if len(out["quiz"].get(name, [])) == len(VDDS):
        continue
    out["text"][name], out["quiz"][name] = [], []
    for v, ber in zip(VDDS, out["ber"]):
        m.power_on(ber, scheme, seed=a.chip, aim=AIM.get(name))
        said = m.generate(PROMPTS, a.tokens)
        out["text"][name].append(said)
        out["quiz"][name].append(score(m.generate(QUIZ_PROMPTS, 8)))
        print(name, v, round(out["quiz"][name][-1], 2), f"{ber:.1e}", [s[:70] for s in said], flush=True)
    a.out.write_text(json.dumps(out, indent=1, ensure_ascii=False))
