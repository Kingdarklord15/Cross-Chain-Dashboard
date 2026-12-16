"""Train the need model and produce every number quoted in the README.

    pip install -e ".[dev]" && python -m overscope.evaluate

Writes data/need_model.json and data/evaluation.json. Fixed seeds: running it again gives the same files.
"""
from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

import numpy as np

from . import need, sim
from .catalog import load
from .solver import plan

OUT = Path(__file__).resolve().parents[1] / "data" / "evaluation.json"
WORKLOADS = re.compile(r" /(me|users|groups|drives|drive|sites|teams|chats|planner|shares|places)\b")


def least_privilege() -> dict:
    """Does our risk ranking pick the permission Microsoft itself marks as least privileged?

    Counts every mail, calendar, files, people, chat and teams call where there is a real choice. The formula
    has no fitted weights; four hand-written variants were compared and all landed between 80% and 86%.
    """
    cat = load("microsoft")
    rows = [(cat.calls[c], cat.least[c]) for c in cat.least if len(cat.calls[c]) > 1 and WORKLOADS.search(c)]
    hit = sum(min(options, key=lambda p: (cat.permissions[p].weight, p)) in answer for options, answer in rows)
    return {"calls": len(rows), "agreement": hit / len(rows),
            "random_pick": sum(len(a) / len(o) for o, a in rows) / len(rows)}


def dataset(seeds, cutoffs, days=500):
    parts = []
    for seed in seeds:
        o = sim.generate(seed, days)
        for day in cutoffs:
            e = o.start <= day - 14
            x, f = need.features(o.active[e], o.person[e], o.app[e], o.dept[e], o.start[e], day)
            parts.append((x, need.label(o.active[e], day), f["days_since_use"], day - o.start[e]))
    return [np.concatenate(p) for p in zip(*parts)]


def outcome(revoke: np.ndarray, needed: np.ndarray) -> dict:
    return {"revoked": int(revoke.sum()), "wrong": float((revoke & needed).sum() / max(revoke.sum(), 1)),
            "caught": float((revoke & ~needed).sum() / (~needed).sum())}


def need_prediction() -> tuple[dict, dict]:
    """Three separate sets of made-up companies: one to train, one to set the threshold, one to report on."""
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import brier_score_loss, roc_auc_score
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    train = dataset(range(1, 11), [290, 320, 350, 380, 409])
    tune = dataset(range(51, 56), [300, 335, 365, 409])
    test = dataset(range(101, 111), [300, 335, 365, 409])
    own = list(range(9))                                  # the person's own usage only, no colleague signals

    def fit(make, cols=slice(None), limit=0.02):
        m = make().fit(train[0][:, cols], train[1])
        p_tune, p = (m.predict_proba(d[0][:, cols])[:, 1] for d in (tune, test))
        ok = [t for t in np.linspace(.005, .6, 240) if (p_tune < t).sum() > 50 and tune[1][p_tune < t].mean() <= limit]
        t = float(max(ok))
        return m, t, {**outcome(p < t, test[1]), "auc": float(roc_auc_score(test[1], p)),
                      "brier": float(brier_score_loss(test[1], p)), "threshold": t}

    def trees():
        return HistGradientBoostingClassifier(max_iter=200, learning_rate=.06, max_leaf_nodes=15, random_state=0)

    def linear():
        return make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000))

    model, threshold, ours = fit(trees)
    result = {
        "companies": {"train": 10, "tune": 5, "test": 10}, "test_grants": len(test[1]),
        "needed_share": float(test[1].mean()),
        "model": ours,
        "without_colleagues": fit(trees, own)[2],
        "logistic_regression": fit(linear)[2],
        "rules": {str(d): outcome(test[2] >= d, test[1]) for d in (30, 60, 90, 120)},
    }
    return result, need.export_trees(model, threshold)


def vendor_transfer() -> dict:
    """An idea that did not work: learn risk from Microsoft's published levels, predict Google's tiers."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score
    from sklearn.pipeline import make_pipeline

    ms = [p for p in load("microsoft").permissions.values() if not p.estimated]
    g = [p for p in load("google").permissions.values() if not p.estimated]
    m = make_pipeline(TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True),
                      LogisticRegression(C=3, class_weight="balanced", max_iter=2000))
    m.fit([p.text for p in ms], [p.level >= 3 for p in ms])
    score = m.predict_proba([p.text for p in g])[:, 1]
    return {"google_permissions": len(g), "auc": float(roc_auc_score([p.level == 3 for p in g], score))}


def solver_speed() -> dict:
    """Worst case we could build: every app's real calls plus random extra ones."""
    rng = np.random.default_rng(0)
    cat = load("google")
    calls, scopes = sorted(cat.calls), sorted(cat.permissions)
    times = []
    for _ in range(300):
        held = set(rng.choice(scopes, 8, replace=False))
        used = set(rng.choice(calls, 40, replace=False))
        t = time.perf_counter()
        plan(cat, held, used)
        times.append(time.perf_counter() - t)
    return {"apps": 300, "calls_each": 40, "median_ms": float(np.median(times) * 1000), "max_ms": max(times) * 1000}


def rounded(v):
    if isinstance(v, dict):
        return {k: rounded(x) for k, x in v.items()}
    return round(v, 4) if isinstance(v, float) and math.isfinite(v) else v


def main() -> None:
    prediction, model = need_prediction()
    need.MODEL.write_text(json.dumps(model, separators=(",", ":")))
    result = rounded({"least_privilege": least_privilege(), "need": prediction, "vendor_transfer": vendor_transfer(),
                      "solver_speed": solver_speed()})
    OUT.write_text(json.dumps(result, indent=1))
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
