"""How much can a single flipped bit do?

In the sweep, simulated chip 0 at the lowest error rate had 80,168 damaged
weights, and halving the set again and again traced its whole perplexity jump
to one bit of the embedding table. This script flips only that bit, then flips
the same bit of the same column for other tokens, and random top bits as a control.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from brownout.lm import SramModel, abstracts

ROW, COL = 259609, 835

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--model", type=Path, required=True)
ap.add_argument("--tokenizer", type=Path, required=True)
ap.add_argument("--scifact", type=Path, required=True)
ap.add_argument("--samples", type=int, default=24)
a = ap.parse_args()

m = SramModel(a.model, a.tokenizer)
m.power_on(0)
text = abstracts(m, a.scifact)
_, param, q, scale = next(s for s in m.store if s[2].shape[0] == m.model.config.vocab_size)
base = m.perplexity(text)


def flip(row: int, col: int) -> dict:
    """Perplexity with the top bit of one embedding weight inverted."""
    old = int(q[row, col])
    new = old - 128 if old >= 0 else old + 128
    keep = param.data[row, col].item()
    param.data[row, col] = new * scale[row, 0].item()
    ppl = m.perplexity(text)
    param.data[row, col] = keep
    return {"token": row, "column": col, "before": old, "after": new, "perplexity": ppl}


rng = np.random.default_rng(0)
seen = set(text.flatten().tolist())
others = [int(r) for r in rng.permutation(q.shape[0]) if r not in seen][:2 * a.samples]
out = {
    "baseline": base, "bits": m.weights * 8, "the_bit": flip(ROW, COL),
    "same_column": [flip(r, COL) for r in others[:a.samples]],
    "random_column": [flip(r, int(rng.integers(q.shape[1]))) for r in others[a.samples:]],
}
Path("results/one_bit.json").write_text(json.dumps(out, indent=1))
print("baseline", round(base, 2), "the bit", out["the_bit"])
for k in ("same_column", "random_column"):
    p = np.array([x["perplexity"] for x in out[k]])
    print(k, "max", p.max().round(2), "median", np.median(p).round(2), "over 1.25x:", int((p > 1.25 * base).sum()), "of", len(p))
