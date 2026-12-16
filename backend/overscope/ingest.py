"""Reads Google Workspace's OAuth token log and loads the demo company."""
from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, insert, select, update
from sqlalchemy.engine import Engine

from . import db, sim
from .catalog import load


def _params(event: dict) -> dict:
    out = {}
    for p in event.get("parameters", []):
        v = p.get("value", p.get("multiValue", p.get("intValue", p.get("boolValue"))))
        out[p["name"]] = v
    return out


def _scopes(value) -> list[str]:
    from_list = value if isinstance(value, list) else (value or "").replace(",", " ").split()
    return [s.removeprefix("https://www.googleapis.com/auth/") for s in from_list]


def call_name(api: str | None, method: str | None) -> str:
    """The log may or may not repeat the API name in front of the method."""
    calls = load("google").calls
    options = [method or "", f"{api}.{method}"]
    return next((c for c in options if c in calls), method or "unknown")


def google_tokens(engine: Engine, page: dict) -> dict:
    """One page from `activities.list(applicationName="token")`. Sending the same page twice changes nothing."""
    tally: Counter = Counter()
    latest = datetime.now(UTC).date() + timedelta(days=1)
    with db.write(engine) as conn:
        for item in page.get("items", []):
            stamp, email = item["id"]["time"], (item.get("actor") or {}).get("email")
            day = datetime.fromisoformat(stamp.replace("Z", "+00:00")).date()
            for i, ev in enumerate(item.get("events", [])):
                p = _params(ev)
                if ev.get("name") not in ("authorize", "activity", "revoke") or not email or not p.get("client_id") or day > latest:
                    tally["ignored"] += 1
                    continue
                key = f"google:{stamp}:{item['id'].get('uniqueQualifier', '')}:{i}"
                new = db.upsert(conn, db.seen_events).values(key=key).on_conflict_do_nothing()
                if conn.execute(new.returning(db.seen_events.c.key)).first() is None:
                    tally["duplicates"] += 1
                    continue
                _apply(conn, ev["name"], email.lower(), day, p, tally)
                tally["accepted"] += 1
        if tally["accepted"]:
            db.set_state(conn, "dirty", "1")
    return {k: tally[k] for k in ("accepted", "duplicates", "ignored", "unrecognised_calls")}


def _apply(conn, kind: str, email: str, day: date, p: dict, tally: Counter) -> None:
    g, app_id = db.grants, p["client_id"]
    conn.execute(db.upsert(conn, db.people).values(email=email, name=email.split("@")[0], dept="Unknown").on_conflict_do_nothing())
    conn.execute(db.upsert(conn, db.apps).values(id=app_id, name=p.get("app_name") or app_id, does="", vendor="google")
                 .on_conflict_do_nothing())
    person = conn.scalar(select(db.people.c.id).where(db.people.c.email == email))
    row = conn.execute(select(g).where(g.c.person_id == person, g.c.app_id == app_id)).mappings().first()
    if kind == "revoke":
        if row:
            conn.execute(update(g).where(g.c.id == row["id"]).values(revoked_on=day, revoked_by=None))
        return
    scopes = _scopes(p.get("scope"))
    if not row:
        grant = conn.execute(insert(g).values(person_id=person, app_id=app_id, permissions=scopes, granted_on=day)).inserted_primary_key[0]
    else:
        grant = row["id"]
        if kind == "authorize":
            live = row["revoked_on"] is None
            merged = sorted(set(row["permissions"]) | set(scopes)) if live else scopes
            conn.execute(update(g).where(g.c.id == grant).values(
                permissions=merged, granted_on=min(day, row["granted_on"]) if live else day, revoked_on=None, revoked_by=None))
    if kind == "activity":
        call = call_name(p.get("api_name"), p.get("method_name"))
        tally["unrecognised_calls"] += call not in load("google").calls
        u, size = db.usage, int(p.get("num_response_bytes") or 0)
        q = db.upsert(conn, u).values(grant_id=grant, day=day, call=call, calls=1, bytes=size)
        conn.execute(q.on_conflict_do_update(index_elements=["grant_id", "day", "call"],
                                             set_={"calls": u.c.calls + 1, "bytes": u.c.bytes + size}))


def demo(engine: Engine, seed: int = 7, days: int = 400) -> None:
    """Fill an empty database with the made-up company."""
    org = sim.generate(seed, days)
    first = sim.TODAY - timedelta(days=days - 1)
    with db.write(engine) as conn:
        if conn.scalar(select(func.count()).select_from(db.people)):
            return
        conn.execute(insert(db.people), [{"id": i + 1, **p} for i, p in enumerate(org.people)])
        conn.execute(insert(db.apps), [{"id": a.id, "name": a.name, "does": a.does, "vendor": a.vendor, "verified": a.verified}
                                       for a in sim.APPS])
        conn.execute(insert(db.grants), [
            {"id": i + 1, "person_id": int(org.person[i]) + 1, "app_id": sim.APPS[org.app[i]].id,
             "permissions": list(sim.APPS[org.app[i]].permissions), "granted_on": first + timedelta(days=int(org.start[i]))}
            for i in range(len(org.person))])
        batch = []
        for g, d, call, n, size in sim.usage_rows(org, since=days - 280, seed=seed):
            batch.append({"grant_id": g + 1, "day": first + timedelta(days=d), "call": call, "calls": n, "bytes": size})
            if len(batch) >= 20000:
                conn.execute(insert(db.usage), batch)
                batch.clear()
        if batch:
            conn.execute(insert(db.usage), batch)
        db.set_state(conn, "demo", "1")
        if conn.dialect.name == "postgresql":      # ids were set by hand, so move the counters past them
            from sqlalchemy import text
            for t in ("people", "grants"):
                conn.execute(text(f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), (SELECT max(id) FROM {t}))"))
