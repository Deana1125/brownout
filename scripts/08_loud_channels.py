"""Why does a broken model keep repeating a token like <unused1120>?

Part 1 takes simulated chip 0 at 0.68 V, where that token fills the answers,
repairs one bit, and counts again. Part 2 puts only that bit into the undamaged
model. Part 3 predicts the effect of every top-bit flip in the embedding table
from one run of the undamaged model, and checks the prediction with real flips.
"""
import argparse
import json
import math
import time
from pathlib import Path

import numpy as np
import torch

from brownout.curve import VoltageCurve
from brownout.faults import Scheme, read_back
from brownout.lm import SramModel, abstracts
from brownout.quiz import PROMPTS, score

VDD, TOKEN = 0.68, "<unused1120>"
ASK = ["Explain why the sky is blue in two sentences.", "What is the capital of France?", "Are you okay? Answer in one or two sentences."]

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--model", type=Path, required=True)
ap.add_argument("--tokenizer", type=Path, required=True)
ap.add_argument("--scifact", type=Path, required=True)
ap.add_argument("--part", choices=["token", "map", "worst"], required=True)
a = ap.parse_args()

torch.set_grad_enabled(False)
m = SramModel(a.model, a.tokenizer)
index = next(i for i, s in enumerate(m.store) if s[2].shape[0] == m.model.config.vocab_size)
_, emb, q, scale = m.store[index]
text = abstracts(m, a.scifact)
hidden = []
m.model.model.register_forward_hook(lambda _m, _i, out: hidden.append(out.last_hidden_state.detach()))


def put(row: int, col: int, value: int) -> None:
    emb.data[row, col] = value * scale[row, 0].item()


def token_part() -> dict:
    ber = float(VoltageCurve(Path("results/bitcell.json")).ber(VDD))
    row = m.tok.piece_to_id(TOKEN)

    def talk() -> dict:
        """Answer the quiz questions with 16 tokens each and count TOKEN."""
        hidden.clear()
        said = m.generate(PROMPTS, 16)
        ids = [m.tok.encode(s) for s in said]
        # The state that chose each token is the last position of each step.
        last = torch.cat([h[:, -1] for h in hidden]).float()
        return {"said": sum(x.count(row) for x in ids), "tokens": sum(map(len, ids)),
                "answers_with_it": sum(row in x for x in ids),
                "answers": dict(zip(PROMPTS[:8], said)), "channel": last.mean(0).numpy()}

    m.power_on(0)
    clean = talk()
    seen = read_back(q, ber, Scheme(), np.random.default_rng([0, index]))
    m.power_on(ber, Scheme(), seed=0)
    broken = talk()
    moved = seen[row].astype(int) - q[row]
    push = moved * broken["channel"] * scale[row, 0].item()
    col = int(np.argmax(push))  # the flip that raises this token's score the most
    flips = np.flatnonzero(moved)
    put(row, col, int(q[row, col]))
    repaired = talk()
    for c in flips:  # the opposite repair: keep that flip and undo the row's others
        put(row, int(c), int(seen[row, c]) if c == col else int(q[row, c]))
    only = talk()
    m.power_on(0)
    put(row, col, int(seen[row, col]))
    alone = talk()
    runs = {"undamaged": clean, "damaged": broken, "damaged_bit_repaired": repaired,
            "damaged_rest_of_row_repaired": only, "undamaged_plus_the_bit": alone}
    channel = {k: float(r.pop("channel")[col]) for k, r in runs.items()}
    return {"vdd": VDD, "chip": 0, "token": TOKEN, "row": row, "column": col, "before": int(q[row, col]), "after": int(seen[row, col]),
            "flips_in_row": len(flips), "score_push": float(push[col]), "score_push_whole_row": float(push.sum()),
            "column_mean": channel, "runs": runs}


def map_part() -> dict:
    m.power_on(0)
    base = m.perplexity(text)
    h = hidden[-1][:, :-1].flatten(0, 1).float()
    logz = torch.cat([torch.logsumexp(m.model.lm_head(x.to(emb.dtype)).float(), 1) for x in h.split(255)])
    rows = torch.ones(q.shape[0], dtype=torch.bool)
    rows[text.flatten()] = False  # these also change the input, so one forward pass can't predict them
    up, down = h.amax(0), -h.amin(0)  # the furthest each column can push a score, by direction
    stored = torch.from_numpy(q.view(np.uint8).copy())
    hits = {bit: [] for bit in range(8)}
    for block in torch.arange(q.shape[0])[rows].split(4096):
        logp = (h @ emb.data[block].float().T) - logz[:, None]
        rest = torch.log1p(-logp.exp())  # everything except this token
        top = logp.amax(0)
        for bit in hits:
            size = -128 if bit == 7 else 1 << bit
            step = (1 - 2 * (stored[block] >> bit & 1).float()) * size * scale[block]  # rows x columns
            # The mean of log(1 + p) is at most its maximum, so flips under this can't reach 5%.
            reach = top[:, None] + torch.where(step > 0, step * up, -step * down)
            r, c = torch.nonzero(reach > math.log(math.expm1(math.log(1.05))), as_tuple=True)
            for i, j in zip(r.split(4096), c.split(4096)):
                # A look at every 16th position first. It drops only flips far below the limit.
                quick = torch.logaddexp(rest[::16, i], logp[::16, i] + h[::16, j] * step[i, j]).mean(0)
                i, j = i[quick > 0.01], j[quick > 0.01]
                rise = torch.logaddexp(rest[:, i], logp[:, i] + h[:, j] * step[i, j]).mean(0).exp()
                k = rise > 1.05
                hits[bit].append(torch.stack([block[i[k]].double(), j[k].double(), rise[k].double()]))
        print(len(r), "candidates in the last bit;", f"rows to {int(block[-1])}, {time.time() - t0:.0f}s", flush=True)
    bins, by_column, found = {}, torch.zeros(q.shape[1], dtype=torch.long), []
    for bit in range(7, -1, -1):
        r, c, t = torch.cat(hits[bit], 1)
        r, c = r.long(), c.long()
        bins[bit] = {f"{x:g}": int((t > x).sum()) for x in (1.05, 1.25, 1.5, 2)}
        by_column += torch.bincount(c[t > 1.25], minlength=q.shape[1])
        if bit == 7:
            first = float(t[(r == 259609) & (c == 835)])
        if bins[bit]["1.05"]:  # check a spread, from the worst flip to a mild one
            order = torch.argsort(-t)
            found += [(bit, int(r[i]), int(c[i]), float(t[i])) for i in order[torch.linspace(0, bins[bit]["1.05"] - 1, 6).long()]]
        print(bit, bins[bit], flush=True)
    checks = []
    for bit, r, c, guess in found[:12]:
        old = int(q[r, c])
        new = int(np.array([old], np.int8).view(np.uint8)[0] ^ (1 << bit))
        put(r, c, new - 256 if new > 127 else new)
        checks.append({"bit": bit, "token": r, "column": c, "predicted": guess, "measured": m.perplexity(text) / base})
        put(r, c, old)
        print(checks[-1], flush=True)
    assert math.isclose(m.perplexity(text), base)
    loud = torch.argsort(-h.abs().amax(0))
    return {"baseline": base, "tokens_mapped": int(rows.sum()), "columns": q.shape[1], "bits_mapped": int(rows.sum()) * q.shape[1] * 8,
            "peak": {int(c): float(h[:, c].abs().max()) for c in loud[:8]}, "median_peak": float(h.abs().amax(0).median()),
            "first_bit_found_predicted": first, "flips_that_raise_perplexity_by": bins,
            "over_1.25_by_column": {int(c): int(by_column[c]) for c in torch.argsort(-by_column) if by_column[c]}, "checks": checks}


def worst_part() -> dict:
    """Ask the undamaged model questions with only the worst mapped bit flipped."""
    c = json.loads(Path("results/loud_channels.json").read_text())["map"]["checks"][0]
    row, col = c["token"], c["column"]
    m.power_on(0)
    before = m.generate(ASK, 32)
    quiz = score(m.generate(PROMPTS, 8))
    old = int(q[row, col])
    put(row, col, old - 128 if old >= 0 else old + 128)
    return {"token": m.tok.id_to_piece(row), "row": row, "column": col, "before": old, "after": old - 128 if old >= 0 else old + 128,
            "perplexity_times": c["measured"], "quiz_undamaged": quiz, "quiz": score(m.generate(PROMPTS, 8)),
            "answers": [{"prompt": p, "undamaged": b, "one_bit": x} for p, b, x in zip(ASK, before, m.generate(ASK, 32))]}


t0 = time.time()
out = Path("results/loud_channels.json")
data = json.loads(out.read_text()) if out.exists() else {}
data[a.part] = {"token": token_part, "map": map_part, "worst": worst_part}[a.part]()
out.write_text(json.dumps(data, indent=1))
print(json.dumps(data[a.part], indent=1)[:3500], f"{time.time() - t0:.0f}s")
