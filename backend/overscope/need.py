"""Will this person still need this app in the next 90 days?

Gradient-boosted trees over each grant's usage rhythm plus signals from colleagues. The trees ship as plain JSON
and are evaluated here with numpy, so running the app needs neither scikit-learn nor a pickle file.
How it compares with simpler rules, and what didn't help, is in docs/evaluation.md.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

HORIZON = 90
LOOKBACK = 270
MODEL = Path(__file__).resolve().parents[1] / "data" / "need_model.json"
FEATURES = ["days_since_use", "age", "active_7", "active_30", "active_90", "rhythm_overdue", "typical_gap",
            "same_time_last_quarter", "months_used", "app_still_used", "team_still_uses", "app_trend",
            "person_active", "similar_people"]


def features(active: np.ndarray, person: np.ndarray, app: np.ndarray, dept: np.ndarray, start: np.ndarray,
             day: int) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Features as known at the end of `day`. Nothing after `day` is read."""
    past = active[:, max(0, day + 1 - LOOKBACK):day + 1]
    n, width = past.shape
    age = np.minimum(day - start, LOOKBACK).astype(float)
    ever = past.any(1)
    since = np.where(ever, np.argmax(past[:, ::-1], axis=1), age).astype(float)

    def count(days: int) -> np.ndarray:
        return past[:, -days:].sum(1).astype(float)

    gaps = np.zeros(n)
    for i in np.nonzero(past.sum(1) >= 3)[0]:
        # 90th percentile gap between uses: a quarterly app has long silences that are perfectly normal.
        gaps[i] = np.quantile(np.diff(np.nonzero(past[i])[0]), .9)
    overdue = np.where(gaps > 0, since / np.maximum(gaps, 1), since / 14)
    # The coming 90 days, one quarter earlier: catches quarterly and seasonal apps.
    last_quarter = past[:, max(0, width - 95):max(0, width - 60)].sum(1) + (
        past[:, max(0, width - 190):max(0, width - 150)].sum(1) if width >= 190 else 0)
    months = sum(past[:, max(0, width - 30 * (k + 1)):width - 30 * k].any(1) for k in range(width // 30))

    recent, n_apps, n_people = count(30) > 0, int(app.max()) + 1, int(person.max()) + 1

    def others(key: np.ndarray, flag: np.ndarray) -> np.ndarray:
        """Share of the other grants in the same group with the flag set."""
        total, size = np.bincount(key, flag.astype(float)), np.bincount(key)
        return (total[key] - flag) / np.maximum(size[key] - 1, 1)

    app_now = others(app, recent)
    before = past[:, -90:-60].any(1) if width >= 90 else recent
    team = others(app * 1000 + dept, recent)
    quarter = count(90) > 0
    person_active = others(person, count(14) > 0)

    # Collaborative filtering: how many of the people with the most similar app habits used this app lately?
    # The app itself is left out when judging similarity, otherwise a person's own use would leak in.
    used, has = np.zeros((n_people, n_apps)), np.zeros((n_people, n_apps), bool)
    used[person, app] = np.log1p(count(90))
    has[person, app] = True
    flag = np.zeros((n_people, n_apps))
    flag[person, app] = quarter
    dot, sq = used @ used.T, (used ** 2).sum(1)
    similar = np.zeros(n)
    neighbours = np.zeros((n, 2), int)
    for a in range(n_apps):
        mine = np.nonzero(app == a)[0]
        if not len(mine):
            continue
        u = used[:, a]
        norm = np.sqrt(np.maximum(sq - u ** 2, 1e-9))
        p = person[mine]
        sim = (dot[p] - np.outer(u[p], u)) / (norm[p][:, None] * norm[None, :])
        sim[:, ~has[:, a]] = -1
        sim[np.arange(len(p)), p] = -1
        k = min(10, int(has[:, a].sum()) - 1)
        if k <= 0:
            continue
        top = np.argpartition(-sim, k - 1, axis=1)[:, :k]
        w = np.maximum(np.take_along_axis(sim, top, 1), 0) + 1e-6
        f = flag[:, a][top]
        similar[mine] = (w * f).sum(1) / w.sum(1)
        neighbours[mine] = np.stack([f.sum(1).astype(int), np.full(len(p), k)], 1)

    x = np.column_stack([
        np.log1p(since), np.log1p(age), np.log1p(count(7)), np.log1p(count(30)), np.log1p(count(90)),
        np.log1p(np.minimum(overdue, 30)), np.log1p(gaps), np.log1p(last_quarter), months, app_now, team,
        app_now - others(app, before), person_active, similar,
    ]).astype(float)
    facts = {"days_since_use": since.astype(int), "active_90": count(90).astype(int), "typical_gap": gaps,
             "similar_using": neighbours[:, 0], "similar_total": neighbours[:, 1],
             "team_share": team, "person_active": person_active, "ever": ever}
    return x, facts


def label(active: np.ndarray, day: int) -> np.ndarray:
    return active[:, day + 1:day + 1 + HORIZON].any(1)


class NeedModel:
    """Evaluates trees exported by `export_trees`. Each tree is parallel arrays; a leaf has feature -1."""

    def __init__(self, spec: dict):
        self.bias, self.threshold = spec["bias"], spec["threshold"]
        self.trees = [{k: np.array(v) for k, v in t.items()} for t in spec["trees"]]

    @classmethod
    def load(cls, path: Path = MODEL) -> NeedModel:
        return cls(json.loads(path.read_text()))

    def predict(self, x: np.ndarray) -> np.ndarray:
        z = np.full(len(x), self.bias)
        rows = np.arange(len(x))
        for t in self.trees:
            node = np.zeros(len(x), int)
            while (inner := t["feature"][node] >= 0).any():
                f = np.maximum(t["feature"][node], 0)
                step = np.where(x[rows, f] <= t["split"][node], t["left"][node], t["right"][node])
                node = np.where(inner, step, node)
            z += t["value"][node]
        return 1 / (1 + np.exp(-z))


def export_trees(model, threshold: float) -> dict:
    """Turn a fitted scikit-learn HistGradientBoostingClassifier into JSON-friendly arrays."""
    trees = []
    for (predictor,) in model._predictors:
        n = predictor.nodes
        leaf = n["is_leaf"].astype(bool)
        trees.append({"feature": np.where(leaf, -1, n["feature_idx"]).tolist(),
                      "split": [0.0 if is_leaf else float(v) for v, is_leaf in zip(n["num_threshold"], leaf)],
                      "left": n["left"].tolist(), "right": n["right"].tolist(),
                      "value": [float(v) if is_leaf else 0.0 for v, is_leaf in zip(n["value"], leaf)]})
    return {"features": FEATURES, "horizon_days": HORIZON, "threshold": threshold,
            "bias": float(np.ravel(model._baseline_prediction)[0]), "trees": trees}
