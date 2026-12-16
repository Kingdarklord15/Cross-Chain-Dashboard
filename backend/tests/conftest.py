import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from overscope import api, db


def fresh_url(tmp_path) -> str:
    """SQLite by default. Set TEST_DATABASE_URL to run everything against PostgreSQL."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        return f"sqlite:///{tmp_path}/t.db"
    e = db.connect(url)
    with e.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE")); c.execute(text("CREATE SCHEMA public"))
    e.dispose()
    return url


@pytest.fixture
def client(tmp_path):
    with TestClient(api.create_app(fresh_url(tmp_path), demo=True, worker=False)) as c:
        yield c
    c.app.state.engine.dispose()


@pytest.fixture
def empty(tmp_path):
    with TestClient(api.create_app(fresh_url(tmp_path), demo=False, worker=False)) as c:
        yield c
    c.app.state.engine.dispose()
