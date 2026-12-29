"""Perplexity and quiz score across error rate and protection scheme.

Appends to results/sweep.jsonl and skips points already there, so it can be
stopped and restarted. One seed is one simulated chip.
"""
import argparse
import json
import time
from pathlib import Path

from brownout.faults import Scheme
from brownout.lm import SramModel, abstracts
from brownout.quiz import PROMPTS, score

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--model", type=Path, required=True)
ap.add_argument("--tokenizer", type=Path, required=True)
ap.add_argument("--scifact", type=Path, required=True, help="SciFact corpus.jsonl")
ap.add_argument("--chips", type=int, default=3)
ap.add_argument("--out", type=Path, default=Path("results/sweep.jsonl"))
a = ap.parse_args()

BERS = [1e-5, 1e-4, 3e-4, 1e-3, 2e-3, 3e-3, 5e-3, 1e-2]
SCHEMES = [Scheme(0), Scheme(1), Scheme(2), Scheme(8), Scheme(4), Scheme(0, sign_mag=True)]

m = SramModel(a.model, a.tokenizer)
text = abstracts(m, a.scifact)
rows = [json.loads(x) for x in a.out.open()] if a.out.exists() else []
done = {(r["scheme"], r["ber"], r["chip"]): r for r in rows}


def measure(name: str, ber: float, chip: int, **extra) -> dict:
    if (name, ber, chip) in done:
        return done[name, ber, chip]
    t = time.time()
    if ber >= 0:
        m.power_on(ber, extra["s"], seed=chip)
    r = {"scheme": name, "ber": ber, "chip": chip, "perplexity": m.perplexity(text),
         "quiz": score(m.generate(PROMPTS, 8))}
    with a.out.open("a") as f:
        f.write(json.dumps(r) + "\n")
    print(r, f"{time.time() - t:.0f}s", flush=True)
    return r


measure("bf16", -1, 0)  # the untouched model, before quantization
measure("int8", 0, 0, s=Scheme())
for chip in range(a.chips):
    for s in SCHEMES:
        for ber in BERS:
            if measure(s.name, ber, chip, s=s)["quiz"] == 0:
                break  # nothing left to lose at higher error rates
