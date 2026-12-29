"""Can error correction be aimed at a few columns instead of every weight?

rank: run the undamaged model once, forward and backward, on text that the test
never uses, and score every column of every weight matrix by how much flipped
top bits there should raise the loss. sweep: protect the top bit in only the
best-scoring columns and measure the damaged model on the usual test.
Appends to results/aim.jsonl and skips points already there.
"""
import argparse
import json
import time
from pathlib import Path

import numpy as np
import torch

from brownout.aim import pick_columns
from brownout.faults import Scheme
from brownout.lm import SramModel, abstracts
from brownout.quiz import PROMPTS, score

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("part", choices=["rank", "sweep"])
ap.add_argument("--model", type=Path, required=True)
ap.add_argument("--tokenizer", type=Path, required=True)
ap.add_argument("--scifact", type=Path, required=True)
ap.add_argument("--scores", type=Path, default=Path("data/aim_scores.npz"))
ap.add_argument("--plans", nargs="+", default=[])
ap.add_argument("--bers", nargs="+", type=float, default=[1e-3, 2e-3])
ap.add_argument("--chips", nargs="+", type=int, default=[0, 1, 2, 3])
ap.add_argument("--out", type=Path, default=Path("results/aim.jsonl"))
a = ap.parse_args()

m = SramModel(a.model, a.tokenizer)
names = [s[0] for s in m.store]
shapes = {n: q.shape for n, _, q, _ in m.store}
EMBED = next(n for n in names if "embed" in n)


def rank() -> None:
    """Expected rise in loss, in nats per token, from one top-bit flip in every row of a column.

    Inside the layers this is a second-order estimate from squared inputs and
    output gradients. That fails for the output table, where a flip can lift a
    token the model gave almost no chance, so there it is computed directly on
    a sample of rows and positions.
    """
    m.power_on(0)
    text = abstracts(m, a.scifact, rows=32)[16:]
    x2 = {n: 0.0 for n in names}
    g2 = {n: 0.0 for n in names}
    for p in m.model.parameters():
        p.requires_grad_(False)

    def watch(name: str):
        def hook(_m, inp, out):
            x2[name] = x2[name] + inp[0].detach().float().pow(2).flatten(0, -2).mean(0)
            out.register_hook(lambda g: g2.__setitem__(name, g2[name] + g.float().pow(2).flatten(0, -2).sum(0)))
        return hook

    for name, mod in m.model.named_modules():
        if isinstance(mod, torch.nn.Linear):
            mod.register_forward_hook(watch(EMBED if name == "lm_head" else name + ".weight"))
    m.model.model.embed_tokens.register_forward_hook(lambda _m, _i, out: out.requires_grad_(True))
    last = []
    m.model.model.register_forward_hook(lambda _m, _i, out: last.append(out.last_hidden_state[0, :-1].detach().float()))
    for row in text:
        logits = m.model(row[None]).logits[0, :-1].float()
        torch.nn.functional.cross_entropy(logits, row[1:]).backward()
    scores = {}
    for name, _, _, scale in m.store:
        step = (128 * scale[:, 0]).pow(2)
        scores[name] = (x2[name] / len(text) * float((step * g2[name]).sum()) * 0.5 * text.shape[1] / len(text)).numpy()
    scores[EMBED] = scores[EMBED] + output_table(torch.cat(last))
    a.scores.parent.mkdir(exist_ok=True)
    np.savez(a.scores, **scores)


@torch.no_grad()
def output_table(h: torch.Tensor) -> np.ndarray:
    """Same quantity for a flip that changes how one token is scored."""
    pick = torch.Generator().manual_seed(0)
    _, emb, q, scale = m.store[names.index(EMBED)]
    h = h[torch.randperm(len(h), generator=pick)[:256]]
    logz = torch.logsumexp(h @ emb.data.float().T, 1, keepdim=True)
    rows = torch.randperm(len(q), generator=pick)[:4096]
    total = torch.zeros(q.shape[1])
    for r in rows.split(256):
        logp = h @ emb.data[r].float().T - logz  # positions x rows
        rest = torch.log1p(-logp.exp().clamp(max=1 - 1e-6))
        sign = torch.where(torch.from_numpy(q[r.numpy()]) < 0, 1.0, -1.0)  # a negative weight jumps up by 128, others drop by 128
        for c in range(q.shape[1]):
            shift = h[:, c:c + 1] * (sign[:, c] * 128 * scale[r, 0])
            total[c] += torch.logaddexp(rest, logp + shift).mean(0).sum()
    return (total * len(q) / len(rows)).numpy()


def plan(name: str) -> tuple[dict, float]:
    """What to protect, and the share of all weights that is. Names: bare, embed, layers, best-0.01, random-0.1."""
    if name == "bare":
        return {}, 0.0
    if name in ("embed", "layers"):
        aim = {n: None for n in names if (n == EMBED) == (name == "embed")}
        return aim, sum(shapes[n][0] * shapes[n][1] for n in aim) / m.weights
    kind, share = name.split("-")
    return pick_columns(shapes, float(share), dict(np.load(a.scores)) if kind == "best" else None)


if a.part == "rank":
    rank()
    # The chosen columns, so the 1% result can be repeated without ranking again.
    aim, share = plan("best-0.01")
    Path("results/aim_columns.json").write_text(json.dumps({"share": share, "columns": {n: c.tolist() for n, c in aim.items()}}, separators=(",", ":")) + "\n")
    saved = np.load(a.scores)
    top = sorted(((float(v) / shapes[n][0], n, c) for n in names for c, v in enumerate(saved[n])), reverse=True)
    for damage, n, c in top[:15]:
        print(f"{damage:.4f} nats per flip  {n} column {c}")
else:
    text = abstracts(m, a.scifact)
    done = {(r["plan"], r["ber"], r["chip"]) for r in map(json.loads, a.out.open())} if a.out.exists() else set()
    for ber in a.bers:
        for chip in a.chips:
            for name in a.plans:
                if (name, ber, chip) in done:
                    continue
                t = time.time()
                aim, share = plan(name)
                m.power_on(ber, Scheme(1), seed=chip, aim=aim)
                r = {"plan": name, "share": round(float(share), 6), "ber": ber, "chip": chip, "perplexity": m.perplexity(text), "quiz": score(m.generate(PROMPTS, 8))}
                with a.out.open("a") as f:
                    f.write(json.dumps(r) + "\n")
                print(r, f"{time.time() - t:.0f}s", flush=True)
