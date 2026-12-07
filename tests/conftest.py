"""Fixtures: real PostgreSQL 16 via TEST_DATABASE_URL, real Alembic migration, live HTTP for concurrency."""
from __future__ import annotations

import os
import pathlib
import socket
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEST_URL = os.getenv("TEST_DATABASE_URL")
if not TEST_URL:
    raise RuntimeError("TEST_DATABASE_URL must point at the PostgreSQL 16 test database")
os.environ["DATABASE_URL"] = TEST_URL
os.environ.setdefault("DAILY_CLAIM_LIMIT", "10")
os.environ.setdefault("LEAD_HOLDING_LIMIT", "150")
os.environ.setdefault("RECLAIM_COOLDOWN_DAYS", "30")

from alembic import command  # noqa: E402
from alembic.config import Config as AlembicConfig  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import models  # noqa: E402
from app.config import load_settings  # noqa: E402
from app.main import create_app  # noqa: E402
from tests.helpers import ADMIN_ID, ORG_ID, SITE_ID, TEAM_ID, Person  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    cfg = AlembicConfig(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    # DATABASE_URL (already exported above) wins inside alembic/env.py; do not set
    # sqlalchemy.url here because configparser would choke on the %-escaped password.
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def app(migrated_database):
    application = create_app(load_settings())
    yield application
    application.state.engine.dispose()


@pytest.fixture(scope="session")
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def clean_database(app):
    with app.state.engine.begin() as conn:
        conn.exec_driver_sql(
            "TRUNCATE sales_notifications, sales_lead_owner_logs, sales_leads, sales_consultants"
        )
    yield


@pytest.fixture()
def session(app):
    db = app.state.session_factory()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


@pytest.fixture()
def make_person(app):
    def _make(role: str = "consultant", team_id=TEAM_ID, status: str = "active", name: str = "演示顾问"):
        db = app.state.session_factory()
        try:
            person = models.Consultant(
                id=uuid.uuid4(),
                org_id=ORG_ID,
                site_id=SITE_ID,
                created_by=ADMIN_ID,
                display_name=name,
                role=role,
                status=status,
                team_id=team_id,
            )
            db.add(person)
            db.commit()
            db.refresh(person)
            return Person(id=person.id, role=role)
        finally:
            db.close()

    return _make


@pytest.fixture()
def make_lead(app):
    def _make(**overrides):
        registered_at = overrides.pop(
            "registered_at", datetime(2026, 11, 1, 2, 0, tzinfo=timezone.utc)
        )
        payload = {
            "org_id": ORG_ID,
            "site_id": SITE_ID,
            "created_by": ADMIN_ID,
            "lead_no": f"DEMO-{uuid.uuid4().hex[:8].upper()}",
            "title": "演示会员线索",
            "source": "demo",
            "stage": "contacted",
            "pool_status": "public",
            "owner_id": None,
            "team_id": TEAM_ID,
            "assigned_at": None,
            "registered_at": registered_at,
            "released_at": None,
            "release_reason": None,
            "release_note": None,
            "recycled_from_owner_id": None,
            "reclaim_blocked_until": None,
        }
        payload.update(overrides)
        if payload["pool_status"] == "public":
            payload["owner_id"] = None
        db = app.state.session_factory()
        try:
            lead = models.Lead(**payload)
            db.add(lead)
            db.commit()
            db.refresh(lead)
            return lead.id
        finally:
            db.close()

    return _make


@pytest.fixture(scope="session")
def live_server(app):
    import uvicorn

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 20
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    if not server.started:
        raise RuntimeError("uvicorn test server failed to start")
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)
