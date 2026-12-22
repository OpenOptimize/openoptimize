"""Method 14: a small logistic model over every score, trained on the tuning keywords only.

    python combine.py DIR SET_DIR

Reads DIR/scores-HALF.json and SET_DIR/labels-tune.json. Writes DIR/combined-tune.json (each keyword scored by a model
trained on the other nine) and, when the held-out scores exist, DIR/combined-held-out.json (trained on all ten).
The held-out labels are never opened. Throwaway spike code (#206).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ONE = ("reranker", "minicheck-roberta", "minicheck-deberta", "minicheck-t5")
TWO = ("nli-base", "nli-large", "zeroshot-large")


def logit(p: float) -> float:
    p = min(max(p, 1e-4), 1 - 1e-4)
    return float(np.log(p / (1 - p)))


def features(case: dict) -> list[float]:
    c = case["candidates"]
    agree = [x for x in c if x["f"][1]] or None
    row = [max(x["f"][0] for x in c), max(x["sim"] for x in c)]
    row += [max(x["f"][0] for x in agree) if agree else 0.0, float(case["hasUnits"]), float(agree is not None)]
    row += [float(any(x["f"][2] for x in c)), float(any(x["f"][3] for x in c))]
    for k in ONE:
        row.append(logit(max(x["s"][k] for x in c)))
        row.append(logit(max((x["s"][k] for x in agree), default=0.0)) if agree else logit(0.0))
    for k in TWO:
        row.append(logit(max(x["s"][k][0] for x in c)))
        row.append(logit(max(x["s"][k][1] for x in c)))
    return row + [logit(v) for _, v in sorted(case["whole"].items())]


def model():
    return make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=5000)  # C is alpha=10 in newer releases)


def main(where: str, set_dir: str) -> None:
    folder = Path(where)
    cases = json.loads((folder / "scores-tune.json").read_text())["cases"]
    labels = json.loads((Path(set_dir) / "labels-tune.json").read_text())
    x = np.array([features(c) for c in cases])
    y = np.array([labels[c["draft"]][c["fact"]]["label"] == "covered" for c in cases])
    keyword = np.array([c["draft"].rsplit(": ", 1)[0] for c in cases])
    out = np.zeros(len(cases))
    for k in sorted(set(keyword)):
        out[keyword == k] = model().fit(x[keyword != k], y[keyword != k]).predict_proba(x[keyword == k])[:, 1]
    (folder / "combined-tune.json").write_text(json.dumps([round(float(v), 5) for v in out]))
    held = folder / "scores-held-out.json"
    if held.exists():
        z = np.array([features(c) for c in json.loads(held.read_text())["cases"]])
        got = model().fit(x, y).predict_proba(z)[:, 1]
        (folder / "combined-held-out.json").write_text(json.dumps([round(float(v), 5) for v in got]))


if __name__ == "__main__":
    main(*sys.argv[1:3])
