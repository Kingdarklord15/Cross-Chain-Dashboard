import json

import numpy as np

from overscope import engine, need, sim


def parts(o, day, active=None):
    e = o.start <= day - 14
    return (o.active if active is None else active)[e], o.person[e], o.app[e], o.dept[e], o.start[e], day


def test_features_never_look_ahead():
    o = sim.generate(3, 400)
    a, _ = need.features(*parts(o, 300))
    future = o.active.copy()
    future[:, 301:] = ~future[:, 301:]
    b, _ = need.features(*parts(o, 300, future))
    assert np.array_equal(a, b) and np.isfinite(a).all()


def test_exported_trees_match_scikit_learn():
    from sklearn.ensemble import HistGradientBoostingClassifier
    rng = np.random.default_rng(0)
    x = rng.normal(size=(3000, 14))
    y = x[:, 0] + x[:, 3] * x[:, 5] > 0.2
    m = HistGradientBoostingClassifier(max_iter=30, random_state=0).fit(x, y)
    ours = need.NeedModel(json.loads(json.dumps(need.export_trees(m, .1)))).predict(x)
    assert np.allclose(ours, m.predict_proba(x)[:, 1], atol=1e-9)


def test_model_beats_the_sixty_day_rule_on_a_company_it_never_saw():
    o = sim.generate(999, 500)
    x, f = need.features(*parts(o, 409))
    needed = need.label(o.active[o.start <= 395], 409)
    ours, rule = engine.model().predict(x) < engine.model().threshold, f["days_since_use"] >= 60
    assert needed[ours].mean() < needed[rule].mean() / 2
    assert (ours & ~needed).sum() > 0.6 * (~needed).sum()
