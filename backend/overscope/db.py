"""Tables and transactions. Runs on PostgreSQL, or on SQLite with nothing to install."""
from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    event,
    insert,
    select,
    text,
)
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import Connection, Engine

meta = MetaData()

people = Table("people", meta, Column("id", Integer, primary_key=True), Column("email", String, unique=True, nullable=False),
               Column("name", String, nullable=False), Column("dept", String, nullable=False))
apps = Table("apps", meta, Column("id", String, primary_key=True), Column("name", String, nullable=False),
             Column("does", String, nullable=False, default=""), Column("vendor", String, nullable=False),
             Column("verified", Boolean))
grants = Table("grants", meta, Column("id", Integer, primary_key=True),
               Column("person_id", ForeignKey("people.id"), nullable=False), Column("app_id", ForeignKey("apps.id"), nullable=False),
               Column("permissions", JSON, nullable=False), Column("granted_on", Date, nullable=False),
               Column("revoked_on", Date), Column("revoked_by", Integer), Index("one_live_grant", "person_id", "app_id", unique=True))
usage = Table("usage", meta, Column("grant_id", ForeignKey("grants.id"), primary_key=True), Column("day", Date, primary_key=True),
              Column("call", String, primary_key=True), Column("calls", Integer, nullable=False),
              Column("bytes", BigInteger, nullable=False), Index("usage_by_day", "day"))
seen_events = Table("seen_events", meta, Column("key", String, primary_key=True))
recommendations = Table("recommendations", meta, Column("id", String, primary_key=True), Column("kind", String, nullable=False),
                        Column("app_id", ForeignKey("apps.id"), nullable=False), Column("status", String, nullable=False),
                        Column("version", String, nullable=False), Column("risk_removed", Float, nullable=False),
                        Column("evidence", JSON, nullable=False), Column("hidden_until", Date))
audit = Table("audit", meta, Column("id", Integer, primary_key=True), Column("at", String, nullable=False),
              Column("actor", String, nullable=False), Column("action", String, nullable=False),
              Column("recommendation_id", String), Column("detail", JSON, nullable=False), Column("undone_by", Integer),
              Column("prev", String, nullable=False), Column("hash", String, nullable=False))
explanations = Table("explanations", meta, Column("recommendation_id", String, primary_key=True),
                     Column("version", String, primary_key=True), Column("text", Text, nullable=False),
                     Column("source", String, nullable=False), Column("note", String))
state = Table("state", meta, Column("key", String, primary_key=True), Column("value", String, nullable=False))


def connect(url: str | None = None) -> Engine:
    url = url or os.environ.get("DATABASE_URL", "sqlite:///overscope.db")
    engine = create_engine(url, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def _setup(dbapi, _):
            dbapi.isolation_level = None       # we issue BEGIN ourselves, see below
            dbapi.execute("PRAGMA journal_mode=WAL")
            dbapi.execute("PRAGMA foreign_keys=ON")
            dbapi.execute("PRAGMA busy_timeout=10000")

        @event.listens_for(engine, "begin")
        def _begin(conn):
            conn.exec_driver_sql("BEGIN IMMEDIATE" if conn.get_execution_options().get("write") else "BEGIN")
    meta.create_all(engine)
    return engine


@contextmanager
def write(engine: Engine):
    """One writer at a time, so decisions and the audit chain can't interleave."""
    with engine.connect().execution_options(write=True) as conn, conn.begin():
        if engine.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(7301)"))
        yield conn


def upsert(conn: Connection, table: Table):
    """INSERT that supports ON CONFLICT on either database."""
    return (postgresql.insert if conn.dialect.name == "postgresql" else sqlite.insert)(table)


def set_state(conn: Connection, key: str, value: str) -> None:
    q = upsert(conn, state).values(key=key, value=value)
    conn.execute(q.on_conflict_do_update(index_elements=["key"], set_={"value": value}))


def get_state(conn: Connection, key: str) -> str | None:
    return conn.scalar(select(state.c.value).where(state.c.key == key))


def _digest(prev: str, row: dict) -> str:
    body = json.dumps({k: row[k] for k in ("at", "actor", "action", "recommendation_id", "detail")}, sort_keys=True)
    return hashlib.sha256((prev + body).encode()).hexdigest()


def record(conn: Connection, actor: str, action: str, recommendation_id: str | None, detail: dict) -> int:
    """Append to the audit log. Each row carries the hash of the one before, so edits and deletions show."""
    prev = conn.scalar(select(audit.c.hash).order_by(audit.c.id.desc()).limit(1)) or ""
    row = {"at": datetime.now(UTC).isoformat(timespec="seconds"), "actor": actor, "action": action,
           "recommendation_id": recommendation_id, "detail": detail}
    return conn.execute(insert(audit).values(**row, prev=prev, hash=_digest(prev, row))).inserted_primary_key[0]


def audit_intact(conn: Connection) -> bool:
    prev = ""
    for row in conn.execute(select(audit).order_by(audit.c.id)).mappings():
        if row["prev"] != prev or row["hash"] != _digest(prev, row):
            return False
        prev = row["hash"]
    return True
