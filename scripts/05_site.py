"""Turn results/*.json into site/data.js and the README figures' numbers.

Every number on the page and in results/summary.json is computed here.
"""
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from brownout.curve import VoltageCurve
from brownout.faults import Scheme

R = Path("results")
curve = VoltageCurve(R / "bitcell.json")
rows = [json.loads(x) for x in (R / "sweep.jsonl").open()]
aimed = [json.loads(x) for x in (R / "aim.jsonl").open()]
aim_share = json.loads((R / "aim_columns.json").read_text())["share"]
# The headline version of aimed protection sits beside the other schemes.
rows += [r | {"scheme": "aim"} for r in aimed if r["plan"] == "best-0.01"]
transcripts = json.loads((R / "transcripts.json").read_text())
base = next(r for r in rows if r["scheme"] == "int8")
SCHEMES = {"none": Scheme(0), "top1": Scheme(1), "top2": Scheme(2), "top4": Scheme(4), "all": Scheme(8),
           "sign_mag": Scheme(0, sign_mag=True)}
# Two definitions of "still works", both judged on the worst simulated chip.
QUIZ_FLOOR = 0.75  # the undamaged int8 model scores 0.83
PPL_LIMIT = 1.25  # times the undamaged int8 model's perplexity

by = defaultdict(list)
for r in rows:
    by[r["scheme"], r["ber"]].append(r)
bers = sorted({b for s, b in by if b > 0})
chips = 1 + max(r["chip"] for r in rows)


def last_good(worst: list[float], limit: float) -> float | None:
    """Error rate where the worst chip crosses the limit, interpolated in log error rate.

    worst holds one badness value per entry of bers, larger meaning worse.
    Returns None if the lowest error rate tested is already over.
    """
    i = next((i for i, w in enumerate(worst) if w > limit), len(worst))
    if i == 0:
        return None
    if i == len(worst):
        return bers[-1]
    hi = min(worst[i], 1e9)
    t = (limit - worst[i - 1]) / (hi - worst[i - 1])
    return float(np.exp(np.log(bers[i - 1]) + t * np.log(bers[i] / bers[i - 1])))


def usable(name: str) -> dict[str, float | None]:
    full = [by[name, b] if len(by[name, b]) == chips else None for b in bers]
    # The sweep stops raising a chip's error rate once its quiz score hits zero.
    quiz = [1 - min(r["quiz"] for r in rs) if rs else 1.0 for rs in full]
    ppl = [np.log(max(r["perplexity"] for r in rs) / base["perplexity"]) if rs else 20.0 for rs in full]
    return {"quiz": last_good(quiz, 1 - QUIZ_FLOOR + 1e-9), "perplexity": last_good(ppl, float(np.log(PPL_LIMIT)))}


summary = {"baseline": base, "chips": chips, "quiz_floor": QUIZ_FLOOR, "perplexity_limit": PPL_LIMIT, "schemes": {}}
for key, (name, overhead) in {**{k: (s.name, s.overhead) for k, s in SCHEMES.items()}, "aim": ("aim", Scheme(1).overhead * aim_share)}.items():
    limits = {}
    for test, b in usable(name).items():
        v = None if b is None else float(curve.vdd(b))
        limits[test] = {"ber": b, "vdd": v, "energy": None if v is None else v**2 * (1 + overhead)}
    summary["schemes"][key] = {
        "overhead": overhead, "usable": limits,
        "quiz": {f"{x:g}": [r["quiz"] for r in by[name, x]] for x in bers},
        "perplexity": {f"{x:g}": [r["perplexity"] for r in by[name, x]] for x in bers}}
# Every budget tried, next to protecting the top bit of no weights and of all of them.
BUDGETS = {"none": Scheme(0).name, "random-0.1": None, "best-0.001": None, "best-0.01": None, "best-0.1": None, "every": Scheme(1).name}
summary["aim"] = {}
for b in sorted({r["ber"] for r in aimed if r["plan"] == "best-0.1"}):
    summary["aim"][f"{b:g}"] = {k: {x: [r[x] for r in sorted(by[n, b] if n else [r for r in aimed if r["plan"] == k and r["ber"] == b], key=lambda r: r["chip"])]
                                    for x in ("perplexity", "quiz")} for k, n in BUDGETS.items()}
(R / "summary.json").write_text(json.dumps(summary, indent=1))

if __name__ == "__main__":
    print("baseline", base, "chips", chips)
    for k, s in summary["schemes"].items():
        print(f"{k:9s} {s['usable']}")

    # Chart: mean quiz score over chips, against the voltage each error rate maps to.
    page_modes = ["none", "aim", "top1", "top2", "top4", "all"]
    keep = [b for b in bers if curve.vdd(b) > 0.62]

    def mean_quiz(k: str, b: float) -> float | None:
        q = summary["schemes"][k]["quiz"][f"{b:g}"]
        return (sum(q) / chips) if q else None  # chips already at zero count as zero

    pages = {"vdd": [round(float(curve.vdd(b)), 4) for b in keep]}
    for k in page_modes:
        pages[k] = [mean_quiz(k, b) for b in keep]
    S = summary["schemes"]
    names = {"none": "Nothing", "aim": "1 bit in 8, for 1% of weights", "top1": "1 bit in 8", "top2": "2 bits in 8", "top4": "4 bits in 8", "all": "Every bit"}
    v_top = float(curve.vdd(bers[0]))  # the highest voltage tested

    def cells(k: str, test: str) -> list[str]:
        u, ref = S[k]["usable"][test], S["all"]["usable"][test]["energy"]
        if u["vdd"] is None:  # over the limit everywhere, so only a bound is known
            return [f"above {v_top:.2f} V", f"at least +{(v_top**2 * (1 + S[k]['overhead']) / ref - 1) * 100:.0f}%"]
        change = "same" if abs(u["energy"] / ref - 1) < 0.005 else f"{(u['energy'] / ref - 1) * 100:+.0f}%".replace("-", "\u2212")
        return [f"{u['vdd']:.2f} V", "reference" if k == "all" else change]

    cost = [[names[k], f"{S[k]['overhead'] * 100:.{2 if k == 'aim' else 1}f}%", *cells(k, "quiz"), *cells(k, "perplexity")] for k in names]
    print("\n".join("| " + " | ".join(r) + " |" for r in cost))
    loud = json.loads((R / "loud_channels.json").read_text())
    channels = list(loud["map"]["over_1.25_by_column"].values())
    runs = loud["token"]["runs"]
    one_bit = {"answers": loud["worst"]["answers"], "dangerous": sum(channels), "in_one_channel": channels[0] / sum(channels),
               "bits": loud["map"]["bits_mapped"], "said": runs["damaged"]["said"], "of": runs["damaged"]["tokens"],
               "said_repaired": runs["damaged_bit_repaired"]["said"]}
    print(one_bit | {"answers": None})
    copy = json.loads(Path("site/copy.json").read_text())
    data = {"weights": 999_751_680, "start": copy.pop("start"), "facts": copy.pop("facts"), "copy": copy,
            "cost": cost, "curves": pages, "transcripts": transcripts, "one_bit": one_bit, "aim": {f"{float(curve.vdd(float(b))):.2f}": v for b, v in summary["aim"].items()}, "healthy": base["perplexity"]}
    Path("site/data.js").write_text("window.BROWNOUT = " + json.dumps(data, ensure_ascii=False, indent=1) + ";\n")
