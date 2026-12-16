import threading

import httpx
import pytest
from sqlalchemy import update

from overscope import db, explain


def recs(c):
    return {r["id"]: r for r in c.get("/api/overview").json()["recommendations"]}


def decide(c, r, action="approve", **kw):
    return c.post(f"/api/recommendations/{r['id']}/decision", json={"action": action, "version": r["version"], **kw})


def summary(c):
    return c.get("/api/overview").json()["summary"]


def test_hijacked_app_comes_first(client):
    first = client.get("/api/overview").json()["recommendations"][0]
    assert first["id"] == "investigate-sortbox" and first["evidence"]["since"] >= "2026-12-08"
    assert sum(r.startswith("investigate") for r in recs(client)) == 1


def test_revoke_spare_and_undo(client):
    before, r = summary(client), recs(client)["revoke-pdfbench"]
    spared = r["evidence"]["grants"][0]["grant_id"]
    d = decide(client, r, spare=[spared]).json()["decision"]
    after = summary(client)
    assert before["grants"] - after["grants"] == len(r["evidence"]["grants"]) - 1
    assert after["risk"] < before["risk"]
    plan = client.get("/api/plan").json()
    assert len(plan) == len(r["evidence"]["grants"]) - 1
    assert plan[0]["request"].startswith("DELETE https://admin.googleapis.com/")
    assert client.post(f"/api/decisions/{d}/undo").status_code == 200
    assert summary(client) == before
    assert client.post(f"/api/decisions/{d}/undo").status_code == 409


def test_stale_evidence_is_refused(client):
    r = recs(client)["revoke-pdfbench"]
    assert decide(client, r | {"version": "old"}).status_code == 409
    assert decide(client, r, "dismiss").status_code == 200
    assert "revoke-pdfbench" not in recs(client)
    assert decide(client, r).status_code == 409


def test_approved_narrowing_does_not_come_back(client):
    r = recs(client)["narrow-inkform"]
    assert decide(client, r).status_code == 200
    assert "narrow-inkform" not in recs(client)


def test_two_admins_at_once(client):
    r, codes = recs(client)["revoke-scanpal"], []
    ts = [threading.Thread(target=lambda: codes.append(decide(client, r).status_code)) for _ in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sorted(codes) == [200] + [409] * 5


def test_audit_notices_tampering(client):
    decide(client, recs(client)["revoke-pdfbench"])
    decide(client, recs(client)["revoke-scanpal"])
    assert client.get("/api/history").json()["intact"]
    with db.write(client.app.state.engine) as conn:
        conn.execute(update(db.audit).where(db.audit.c.id == 1).values(actor="someone else"))
    assert not client.get("/api/history").json()["intact"]


def test_roles(client, monkeypatch):
    monkeypatch.setenv("OVERSCOPE_TOKENS", "viewer:v1,approver:a1")
    r = {"action": "dismiss", "version": "x"}
    url = "/api/recommendations/revoke-pdfbench/decision"
    assert client.get("/api/overview").status_code == 401
    assert client.get("/api/overview", headers={"Authorization": "Bearer v1"}).status_code == 200
    assert client.post(url, json=r, headers={"Authorization": "Bearer v1"}).status_code == 403
    assert client.post(url, json=r, headers={"Authorization": "Bearer a1"}).status_code == 409


def event(name, n, day="2026-12-01", **params):
    ps = [{"name": k, **({"multiValue": v} if isinstance(v, list) else {"intValue": str(v)} if isinstance(v, int) else {"value": v})}
          for k, v in params.items()]
    return {"id": {"time": f"{day}T10:00:00.000Z", "uniqueQualifier": str(n)}, "actor": {"email": "a@x.example"},
            "events": [{"type": "auth", "name": name, "parameters": ps}]}


AUTH = {"client_id": "c1", "app_name": "Thing"}


def test_google_log(empty):
    scope = ["https://www.googleapis.com/auth/drive", "https://mail.google.com/"]
    page = {"items": [event("authorize", 1, "2026-09-01", scope=scope, **AUTH)] + [
        event("activity", 10 + i, f"2026-{m:02}-{d:02}", api_name="drive", method_name=name, num_response_bytes=500, **AUTH)
        for i, (m, d, name) in enumerate([(9, 5, "drive.files.get"), (10, 5, "files.get"), (11, 5, "drive.files.get"),
                                         (12, 1, "drive.files.get"), (12, 1, "drive.files.get")])]}
    assert empty.post("/api/ingest/google", json=page).json() == {
        "accepted": 6, "duplicates": 0, "ignored": 0, "unrecognised_calls": 0}
    assert empty.post("/api/ingest/google", json=page).json()["duplicates"] == 6
    from overscope import engine
    engine.refresh(empty.app.state.engine)
    r = recs(empty)["narrow-c1"]
    assert r["evidence"]["add"] == ["drive.readonly"] and r["evidence"]["calls"][0]["calls"] == 5


def test_unrecognised_call_means_no_advice(empty):
    page = {"items": [event("authorize", 1, "2026-09-01", scope=["https://mail.google.com/"], **AUTH),
                      event("activity", 2, "2026-09-02", api_name="gmail", method_name="gmail.users.messages.list", **AUTH),
                      event("activity", 3, "2026-12-01", api_name="gmail", method_name="gmail.brand.new", **AUTH)]}
    assert empty.post("/api/ingest/google", json=page).json()["unrecognised_calls"] == 1
    from overscope import engine
    engine.refresh(empty.app.state.engine)
    assert "narrow-c1" not in recs(empty)


def test_bad_page(empty):
    assert empty.post("/api/ingest/google", json={"items": [{"nope": 1}]}).status_code == 422


REC = {"id": "x", "kind": "narrow", "app": {"name": "Inkform", "does": "E-signatures"}, "why": "It never needed drive.",
       "evidence": {"people": 41, "watched_days": 177, "keep": ["drive"], "add": ["gmail.send"], "drop": ["https://mail.google.com/"]}}


@pytest.mark.parametrize("text,source", [
    ("Over 177 days Inkform only sent mail, so gmail.send is enough for its 41 people.", "model"),
    ("Over 177 days Inkform only sent mail, so gmail.send is enough for its 52 people.", "template"),
    ("Inkform could move to gmail.readonly, which is a good deal safer for everyone involved.", "template"),
    ("Inkform was breached by seven attackers, so please cut off its access straight away.", "template"),
])
def test_model_text_is_checked(monkeypatch, text, source):
    monkeypatch.setenv("LLM_BASE_URL", "http://llm/v1"); monkeypatch.setenv("LLM_MODEL", "m")
    reply = httpx.MockTransport(lambda _: httpx.Response(200, json={"choices": [{"message": {"content": text}}]}))
    assert explain.write(REC, httpx.Client(transport=reply))["source"] == source


def test_model_down(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://llm/v1"); monkeypatch.setenv("LLM_MODEL", "m")
    down = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(500)))
    assert explain.write(REC, down)["source"] == "template"
