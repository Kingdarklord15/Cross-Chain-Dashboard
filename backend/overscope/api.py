"""HTTP API. Also serves the built interface when there is one."""
from __future__ import annotations

import json
import logging
import os
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import db, explain, ingest
from . import engine as core
from .catalog import load, sources

log = logging.getLogger("overscope")
ROOT = Path(__file__).resolve().parents[1]
MAX_BODY = 5_000_000


def tokens() -> dict[str, str]:
    """OVERSCOPE_TOKENS="viewer:abc,approver:def". Unset means open access, for a demo on your own machine."""
    pairs = (t.split(":", 1) for t in os.environ.get("OVERSCOPE_TOKENS", "").split(",") if ":" in t)
    return {token: role for role, token in pairs}


def role(authorization: str = Header("")) -> str:
    known = tokens()
    if not known:
        return "approver"
    given = authorization.removeprefix("Bearer ").encode()
    for token, name in known.items():
        if secrets.compare_digest(token.encode(), given):
            return name
    raise HTTPException(401, "Missing or wrong access token.")


def approver(r: str = Depends(role)) -> str:
    if r != "approver":
        raise HTTPException(403, "Only approvers can do this.")
    return r


class Decision(BaseModel):
    action: Literal["approve", "dismiss"]
    version: str
    spare: list[int] = []
    note: str = Field("", max_length=500)


def app_cards(conn) -> dict[str, dict]:
    return {a["id"]: dict(a) for a in conn.execute(select(db.apps)).mappings()}


def summary(conn) -> dict:
    grants = core.live_grants(conn)
    recs = list(conn.execute(select(db.recommendations).where(db.recommendations.c.status == "open")).mappings())
    return {"as_of": str(core.as_of(conn) or ""), "demo": db.get_state(conn, "demo") == "1",
            "people": len({g["person_id"] for g in grants}), "apps": len({g["app_id"] for g in grants}),
            "grants": len(grants), "risk": round(sum(load(g["vendor"]).weight(g["permissions"]) for g in grants)),
            "open": len(recs), "removable": round(sum(r["risk_removed"] for r in recs))}


def recommendations(conn) -> list[dict]:
    apps = app_cards(conn)
    rows = conn.execute(select(db.recommendations).where(db.recommendations.c.status == "open")).mappings()
    recs = [core.present(r, apps[r["app_id"]]) for r in rows]
    return sorted(recs, key=lambda r: (r["kind"] != "investigate", -r["risk_removed"], r["id"]))


def permission_cards(recs: list[dict]) -> dict[str, dict]:
    out = {}
    for r in recs:
        cat = load(r["app"]["vendor"])
        for name in (n for k in ("keep", "add", "drop") for n in r["evidence"].get(k, [])):
            if name in cat.permissions:
                out[name] = cat.permissions[name].as_dict()
    return out


def history(conn) -> dict:
    rows = conn.execute(select(db.audit).order_by(db.audit.c.id.desc()).limit(200)).mappings()
    return {"intact": db.audit_intact(conn), "entries": [dict(r) for r in rows]}


def create_app(url: str | None = None, demo: bool | None = None, worker: bool = True) -> FastAPI:
    eng = db.connect(url)
    if demo if demo is not None else os.environ.get("OVERSCOPE_DEMO", "1") == "1":
        ingest.demo(eng)
    core.refresh(eng)
    stop = threading.Event()

    def work() -> None:
        """Rescore shortly after new log data arrives; a burst of pages causes one run, not one each."""
        while not stop.wait(2):
            try:
                with eng.connect() as conn:
                    dirty = db.get_state(conn, "dirty") == "1"
                if dirty:
                    core.refresh(eng)
            except Exception:
                log.exception("rescoring failed, will retry")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if worker:
            threading.Thread(target=work, daemon=True).start()
        yield
        stop.set()

    app = FastAPI(title="Overscope", lifespan=lifespan)
    app.state.engine = eng

    @app.middleware("http")
    async def limit_body(request: Request, call_next):
        if int(request.headers.get("content-length") or 0) > MAX_BODY:
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "Send smaller pages (5 MB at most)."}, 413)
        return await call_next(request)

    @app.get("/healthz")
    def health():
        with eng.connect() as conn:
            conn.execute(select(1))
        return {"ok": True}

    @app.get("/api/overview", dependencies=[Depends(role)])
    def overview():
        with eng.connect() as conn:
            recs = recommendations(conn)
            return {"summary": summary(conn), "recommendations": recs, "permissions": permission_cards(recs)}

    @app.post("/api/recommendations/{rec_id}/decision")
    def decide(rec_id: str, d: Decision, who: str = Depends(approver)):
        try:
            return {"decision": core.decide(eng, rec_id, d.action, d.version, who, d.note, d.spare)}
        except KeyError:
            raise HTTPException(404, "That recommendation no longer exists.") from None
        except core.Conflict as e:
            raise HTTPException(409, str(e)) from None

    @app.post("/api/decisions/{decision}/undo")
    def undo(decision: int, who: str = Depends(approver)):
        try:
            return {"decision": core.undo(eng, decision, who)}
        except KeyError:
            raise HTTPException(404, "No such decision.") from None
        except core.Conflict as e:
            raise HTTPException(409, str(e)) from None

    @app.post("/api/recommendations/{rec_id}/explain", dependencies=[Depends(role)])
    def explain_(rec_id: str):
        e = db.explanations
        with eng.connect() as conn:
            row = conn.execute(select(db.recommendations).where(db.recommendations.c.id == rec_id)).mappings().first()
            if not row:
                raise HTTPException(404, "That recommendation no longer exists.")
            rec = core.present(row, app_cards(conn)[row["app_id"]])
            cached = conn.execute(select(e.c.text, e.c.source, e.c.note).where(
                e.c.recommendation_id == rec_id, e.c.version == rec["version"])).mappings().first()
        if cached:
            return dict(cached)
        result = explain.write(rec)            # no transaction is open while we wait for the model
        if result["source"] == "model":
            with db.write(eng) as conn:
                conn.execute(db.upsert(conn, e).values(recommendation_id=rec_id, version=rec["version"], **result)
                             .on_conflict_do_nothing())
        return result

    @app.get("/api/history", dependencies=[Depends(role)])
    def history_():
        with eng.connect() as conn:
            return history(conn)

    @app.get("/api/plan", dependencies=[Depends(role)])
    def plan_():
        """Approved removals as the admin API requests that would carry them out. Overscope never sends them."""
        g = db.grants
        q = (select(db.people.c.email, db.apps.c.id, db.apps.c.vendor).join(g, g.c.person_id == db.people.c.id)
             .join(db.apps, db.apps.c.id == g.c.app_id).where(g.c.revoked_by.is_not(None)).order_by(db.apps.c.id))
        base = "https://admin.googleapis.com/admin/directory/v1/users"
        with eng.connect() as conn:
            return [{"person": email, "app": app_id,
                     "request": f"DELETE {base}/{email}/tokens/{app_id}" if vendor == "google" else None,
                     "by_hand": None if vendor == "google" else "Remove it under Enterprise applications in Microsoft Entra."}
                    for email, app_id, vendor in conn.execute(q)]

    @app.get("/api/evaluation", dependencies=[Depends(role)])
    def evaluation():
        return {"results": json.loads((ROOT / "data" / "evaluation.json").read_text()), "sources": sources()}

    @app.post("/api/ingest/google", dependencies=[Depends(approver)])
    def ingest_google(page: dict):
        try:
            return ingest.google_tokens(eng, page)
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise HTTPException(422, f"This doesn't look like a token activity page ({type(e).__name__}: {e}).") from None

    dist = ROOT.parent / "frontend" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True))
    return app
