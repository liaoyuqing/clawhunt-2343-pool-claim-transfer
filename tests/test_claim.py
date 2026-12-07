"""Acceptance tests for POST /api/sales/pool/leads/{id}/claim."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from tests.helpers import ADMIN_ID, ORG_ID, SITE_ID, TEAM_ID, headers_for


def _count(app, sql: str, **params) -> int:
    with app.state.engine.connect() as conn:
        return conn.execute(text(sql), params).scalar_one()


def test_claim_success_updates_owner_and_refreshes_registration(client, make_person, make_lead, app):
    person = make_person()
    old = datetime(2026, 11, 1, 2, 0, tzinfo=timezone.utc)
    lead_id = make_lead(stage="negotiating", registered_at=old)

    resp = client.post(f"/api/sales/pool/leads/{lead_id}/claim", headers=headers_for(person))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["action"] == "claim"
    assert body["pool_status"] == "owned"
    assert body["owner_id"] == str(person.id)
    assert body["stage"] == "negotiating"  # stage is untouched by a claim
    new_registered = datetime.fromisoformat(body["registered_at"])
    assert new_registered > old
    assert datetime.fromisoformat(body["assigned_at"]) == new_registered

    with app.state.engine.connect() as conn:
        log = conn.execute(
            text("SELECT action, actor_id, from_owner_id, to_owner_id, payload FROM sales_lead_owner_logs")
        ).one()
    assert log.action == "claim"
    assert str(log.actor_id) == str(person.id)
    assert log.from_owner_id is None
    assert str(log.to_owner_id) == str(person.id)
    assert log.payload["previous_registered_at"].startswith("2026-11-01")
    assert log.payload["previous_stage"] == "negotiating"


def test_claim_already_owned_returns_409(client, make_person, make_lead):
    owner = make_person(name="先到顾问")
    lead_id = make_lead(pool_status="owned", owner_id=owner.id)
    late = make_person(name="后到顾问")

    resp = client.post(f"/api/sales/pool/leads/{lead_id}/claim", headers=headers_for(late))
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "POOL_ALREADY_CLAIMED"


def test_eleventh_claim_same_day_returns_422_daily_limit(client, make_person, make_lead, app):
    person = make_person()
    lead_ids = [make_lead() for _ in range(11)]

    for index, lead_id in enumerate(lead_ids[:10], start=1):
        resp = client.post(f"/api/sales/pool/leads/{lead_id}/claim", headers=headers_for(person))
        assert resp.status_code == 200, f"claim #{index} failed: {resp.text}"

    resp = client.post(f"/api/sales/pool/leads/{lead_ids[10]}/claim", headers=headers_for(person))
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "POOL_DAILY_LIMIT"
    assert _count(app, "SELECT count(*) FROM sales_lead_owner_logs WHERE action = 'claim'") == 10


def test_holding_limit_returns_422(client, make_person, make_lead, app):
    person = make_person()
    with app.state.engine.begin() as conn:
        for i in range(150):
            conn.execute(
                text(
                    "INSERT INTO sales_leads (id, org_id, site_id, created_by, lead_no, title, source, stage, "
                    "pool_status, owner_id, team_id, assigned_at, registered_at) "
                    "VALUES (:id, :org, :site, :admin, :lead_no, :title, 'demo', 'contacted', 'owned', "
                    ":owner, :team, now(), now())"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "org": str(ORG_ID),
                    "site": str(SITE_ID),
                    "admin": str(ADMIN_ID),
                    "lead_no": f"DEMO-HOLD-{i}",
                    "title": "演示持有线索",
                    "owner": str(person.id),
                    "team": str(TEAM_ID),
                },
            )
    lead_id = make_lead()
    resp = client.post(f"/api/sales/pool/leads/{lead_id}/claim", headers=headers_for(person))
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "LEAD_HOLDING_LIMIT"


def test_recycled_owner_inside_cooldown_returns_422(client, make_person, make_lead):
    person = make_person()
    lead_id = make_lead(
        recycled_from_owner_id=person.id,
        reclaim_blocked_until=datetime.now(timezone.utc) + timedelta(hours=2),
    )
    resp = client.post(f"/api/sales/pool/leads/{lead_id}/claim", headers=headers_for(person))
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "POOL_RECLAIM_COOLDOWN"


def test_recycled_owner_after_cooldown_can_claim(client, make_person, make_lead):
    person = make_person()
    lead_id = make_lead(
        recycled_from_owner_id=person.id,
        reclaim_blocked_until=datetime.now(timezone.utc) - timedelta(minutes=1),
    )
    resp = client.post(f"/api/sales/pool/leads/{lead_id}/claim", headers=headers_for(person))
    assert resp.status_code == 200, resp.text


def test_other_consultant_can_claim_recycled_lead(client, make_person, make_lead):
    previous_owner = make_person(name="原负责人")
    lead_id = make_lead(
        recycled_from_owner_id=previous_owner.id,
        reclaim_blocked_until=datetime.now(timezone.utc) + timedelta(days=5),
    )
    other = make_person(name="其他顾问")
    resp = client.post(f"/api/sales/pool/leads/{lead_id}/claim", headers=headers_for(other))
    assert resp.status_code == 200, resp.text
    assert resp.json()["owner_id"] == str(other.id)


def test_release_then_immediate_reclaim_by_same_owner_is_blocked(client, make_person, make_lead):
    person = make_person()
    lead_id = make_lead()
    assert client.post(f"/api/sales/pool/leads/{lead_id}/claim", headers=headers_for(person)).status_code == 200
    released = client.post(
        f"/api/sales/leads/{lead_id}/release",
        headers=headers_for(person),
        json={"reason": "long_unreachable", "note": "演示：连续三次未接通"},
    )
    assert released.status_code == 200, released.text

    again = client.post(f"/api/sales/pool/leads/{lead_id}/claim", headers=headers_for(person))
    assert again.status_code == 422
    assert again.json()["error"]["code"] == "POOL_RECLAIM_COOLDOWN"


def test_claim_is_scoped_by_org_and_site(client, make_person, make_lead):
    person = make_person()
    lead_id = make_lead(org_id=uuid.uuid4())
    resp = client.post(f"/api/sales/pool/leads/{lead_id}/claim", headers=headers_for(person))
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "LEAD_NOT_FOUND"


def test_claim_without_identity_returns_401(client, make_lead):
    lead_id = make_lead()
    resp = client.post(f"/api/sales/pool/leads/{lead_id}/claim")
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "UNAUTHENTICATED"
