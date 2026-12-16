"""Turns grants and usage into recommendations, and carries out what an admin decides."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import date, timedelta
from functools import lru_cache

import numpy as np
from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import Connection, Engine

from . import db, need
from .catalog import load
from .explain import template
from .solver import plan

WATCH_DAYS = 180           # calls seen in this window count as "in use"
MIN_WATCH = 45             # don't judge permissions on less history than this
NEW_GRANT = 30             # never suggest revoking something granted this recently
RECENT = 14                # window compared against the 90 days before it to spot changed behaviour
SPIKE = 5
DISMISS_DAYS = 90


class Conflict(Exception):
    """The request no longer matches what's in the database."""


@lru_cache
def model() -> need.NeedModel:
    return need.NeedModel.load()


def as_of(conn: Connection) -> date | None:
    return conn.scalar(select(func.max(db.usage.c.day)))


def live_grants(conn: Connection) -> list[dict]:
    q = (select(db.grants, db.people.c.name.label("person"), db.people.c.email, db.people.c.dept, db.apps.c.vendor)
         .join(db.people, db.people.c.id == db.grants.c.person_id).join(db.apps, db.apps.c.id == db.grants.c.app_id)
         .where(db.grants.c.revoked_on.is_(None)).order_by(db.grants.c.id))
    return [dict(r) for r in conn.execute(q).mappings()]


def _matrix(conn: Connection, grants: list[dict], today: date) -> np.ndarray:
    first = today - timedelta(days=need.LOOKBACK - 1)
    row = {g["id"]: i for i, g in enumerate(grants)}
    active = np.zeros((len(grants), need.LOOKBACK), bool)
    q = select(db.usage.c.grant_id, db.usage.c.day).where(db.usage.c.day >= first).distinct()
    for grant_id, day in conn.execute(q):
        if grant_id in row:
            active[row[grant_id], (day - first).days] = True
    return active


def _codes(values: list) -> np.ndarray:
    return np.unique(np.array(values), return_inverse=True)[1]


def _calls(conn: Connection, since: date, until: date) -> dict[str, dict[str, dict]]:
    """app -> call -> totals, over live grants, for since <= day <= until."""
    u, g = db.usage.c, db.grants.c
    q = (select(g.app_id, u.call, func.sum(u.calls), func.sum(u.bytes), func.min(u.day), func.max(u.day))
         .join(db.grants, g.id == u.grant_id).where(u.day >= since, u.day <= until, g.revoked_on.is_(None))
         .group_by(g.app_id, u.call))
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    for app_id, call, calls, size, first, last in conn.execute(q):
        out[app_id][call] = {"calls": int(calls), "bytes": int(size), "first": first, "last": last}
    return out


def _changed(conn: Connection, today: date) -> dict[str, dict]:
    """Apps that started doing something new, or moving far more data, in the last two weeks."""
    cut = today - timedelta(days=RECENT - 1)
    now, before = _calls(conn, cut, today), _calls(conn, cut - timedelta(days=90), cut - timedelta(days=1))
    out = {}
    for app_id, calls in now.items():
        old = before.get(app_id)
        if not old:
            continue
        new = {c: v for c, v in calls.items() if c not in old and v["calls"] >= 20}
        rate_now = sum(v["bytes"] for v in calls.values()) / RECENT
        rate_old = sum(v["bytes"] for v in old.values()) / 90
        times = rate_now / max(rate_old, 1)
        if new and times >= SPIKE:
            out[app_id] = {"new_calls": [{"call": c, "calls": v["calls"]} for c, v in sorted(new.items())],
                           "since": min(v["first"] for v in new.values()).isoformat(),
                           "mb_per_day_before": round(rate_old / 1e6, 1), "mb_per_day_now": round(rate_now / 1e6, 1),
                           "times": round(times)}
    return out


def _version(substance) -> str:
    return hashlib.sha256(json.dumps(substance, sort_keys=True).encode()).hexdigest()[:16]


def compute(conn: Connection) -> list[dict]:
    today = as_of(conn)
    grants = live_grants(conn)
    if not today or not grants:
        return []
    by_app: dict[str, list[dict]] = defaultdict(list)
    for g in grants:
        g["weight"] = load(g["vendor"]).weight(g["permissions"])
        by_app[g["app_id"]].append(g)

    start = np.array([need.LOOKBACK - 1 - (today - g["granted_on"]).days for g in grants])
    x, facts = need.features(_matrix(conn, grants, today), _codes([g["person_id"] for g in grants]),
                             _codes([g["app_id"] for g in grants]), _codes([g["dept"] for g in grants]),
                             start, need.LOOKBACK - 1)
    for i, (g, p) in enumerate(zip(grants, model().predict(x))):
        g["need"] = float(p)
        g["facts"] = {k: facts[k][i].item() for k in ("days_since_use", "active_90", "similar_using", "similar_total")}
        g["facts"]["never_used"] = not facts["ever"][i]

    changed = _changed(conn, today)
    seen = _calls(conn, today - timedelta(days=WATCH_DAYS - 1), today)
    out = []
    for app_id, members in by_app.items():
        if app_id in changed:
            e = changed[app_id] | {"people": len(members), "grants": [_line(g) for g in members]}
            out.append({"id": f"investigate-{app_id}", "kind": "investigate", "app_id": app_id, "evidence": e,
                        "version": _version([app_id, e["since"], [c["call"] for c in e["new_calls"]], sorted(g["id"] for g in members)]),
                        "risk_removed": sum(g["weight"] for g in members)})
            continue                                    # its recent calls say nothing about what it should need
        idle = [g for g in members if g["need"] < model().threshold and (today - g["granted_on"]).days >= NEW_GRANT]
        if idle:
            idle.sort(key=lambda g: (g["need"], g["id"]))
            e = {"people": len(members), "grants": [_line(g) for g in idle]}
            out.append({"id": f"revoke-{app_id}", "kind": "revoke", "app_id": app_id, "evidence": e,
                        "version": _version(sorted(g["id"] for g in idle)), "risk_removed": sum(g["weight"] for g in idle)})
        staying = [g for g in members if g not in idle]
        calls = seen.get(app_id, {})
        held = set().union(*(g["permissions"] for g in members))
        watched = (max(v["last"] for v in calls.values()) - min(v["first"] for v in calls.values())).days + 1 if calls else 0
        if not staying or not held or watched < MIN_WATCH:
            continue
        cat = load(members[0]["vendor"])
        p = plan(cat, held, set(calls))
        if p.changes:
            e = {"people": len(staying), "keep": p.keep, "add": p.add, "drop": p.drop, "before": round(p.before, 1),
                 "after": round(p.after, 1), "watched_days": watched, "narrower": p.narrower,
                 "calls": [{"call": c, "calls": calls[c]["calls"], "allowed_by": p.covers[c]} for c in sorted(p.covers)]}
            out.append({"id": f"narrow-{app_id}", "kind": "narrow", "app_id": app_id, "evidence": json.loads(json.dumps(e)),
                        "version": _version([p.keep, p.add, p.drop]), "risk_removed": (p.before - p.after) * len(staying)})
    return out


def _line(g: dict) -> dict:
    return {"grant_id": g["id"], "person": g["person"], "dept": g["dept"], "need": round(g["need"], 3),
            "weight": round(g["weight"], 1), **g["facts"]}


def refresh(engine: Engine) -> int:
    """Recompute everything and merge it with what people have already decided."""
    with db.write(engine) as conn:
        db.set_state(conn, "dirty", "0")
        fresh = {r["id"]: r for r in compute(conn)}
        today = as_of(conn)
        t = db.recommendations
        old = {r["id"]: r for r in conn.execute(select(t)).mappings()}
        for rec_id, r in old.items():
            if rec_id not in fresh and r["status"] == "open":
                conn.execute(delete(t).where(t.c.id == rec_id))
        for rec_id, r in fresh.items():
            status, hidden = "open", None
            if prev := old.get(rec_id):
                if prev["status"] == "approved" and prev["version"] == r["version"]:
                    status = "approved"
                if prev["status"] == "dismissed" and prev["hidden_until"] and today < prev["hidden_until"]:
                    status, hidden = "dismissed", prev["hidden_until"]
            values = r | {"status": status, "hidden_until": hidden}
            q = db.upsert(conn, t).values(**values)
            conn.execute(q.on_conflict_do_update(index_elements=["id"], set_={k: v for k, v in values.items() if k != "id"}))
        return len(fresh)


def decide(engine: Engine, rec_id: str, action: str, version: str, actor: str, note: str = "",
           spare: list[int] | None = None) -> int:
    """Approve or dismiss. `version` must match what the admin was looking at; `spare` lists grants to leave alone."""
    with db.write(engine) as conn:
        t = db.recommendations
        rec = conn.execute(select(t).where(t.c.id == rec_id)).mappings().first()
        if not rec:
            raise KeyError(rec_id)
        if rec["status"] != "open":
            raise Conflict(f"Already {rec['status']}.")
        if rec["version"] != version:
            raise Conflict("The evidence changed since you opened this. Reload it and look again.")
        today = as_of(conn)
        detail: dict = {"app": rec["app_id"], "kind": rec["kind"], "note": note}
        if action == "approve" and rec["kind"] in ("revoke", "investigate"):
            ids = [g["grant_id"] for g in rec["evidence"]["grants"] if g["grant_id"] not in set(spare or [])]
            if not ids:
                raise Conflict("Nobody is selected.")
            detail |= {"grants": ids, "people": len(ids)}
        elif action == "approve":
            detail |= {k: rec["evidence"][k] for k in ("keep", "add", "drop", "people")}
        decision = db.record(conn, actor, action, rec_id, detail)
        if "grants" in detail:
            conn.execute(update(db.grants).where(db.grants.c.id.in_(detail["grants"]), db.grants.c.revoked_on.is_(None))
                         .values(revoked_on=today, revoked_by=decision))
        hidden = today + timedelta(days=DISMISS_DAYS) if action == "dismiss" else None
        conn.execute(update(t).where(t.c.id == rec_id).values(
            status="approved" if action == "approve" else "dismissed", hidden_until=hidden))
        db.set_state(conn, "dirty", "1")
    refresh(engine)
    return decision


def undo(engine: Engine, decision: int, actor: str) -> int:
    with db.write(engine) as conn:
        a, t = db.audit, db.recommendations
        row = conn.execute(select(a).where(a.c.id == decision)).mappings().first()
        if not row:
            raise KeyError(decision)
        if row["action"] not in ("approve", "dismiss") or row["undone_by"]:
            raise Conflict("That can't be undone.")
        new = db.record(conn, actor, "undo", row["recommendation_id"], {"undoes": decision, "app": row["detail"]["app"]})
        conn.execute(update(a).where(a.c.id == decision).values(undone_by=new))
        conn.execute(update(db.grants).where(db.grants.c.revoked_by == decision).values(revoked_on=None, revoked_by=None))
        conn.execute(update(t).where(t.c.id == row["recommendation_id"]).values(status="open", hidden_until=None))
        db.set_state(conn, "dirty", "1")
    refresh(engine)
    return new


def present(rec: dict, app: dict) -> dict:
    """What the interface shows for one recommendation."""
    return {"id": rec["id"], "kind": rec["kind"], "status": rec["status"], "version": rec["version"], "app": app,
            "risk_removed": round(rec["risk_removed"], 1), "evidence": rec["evidence"],
            "why": template(rec["kind"], app, rec["evidence"])}
