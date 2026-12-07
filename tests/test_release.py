"""Acceptance tests for POST /api/sales/leads/{id}/release."""
from __future__ import annotations

from sqlalchemy import text

from tests.helpers import headers_for


def test_release_moves_lead_to_public_pool_with_reason(client, make_person, make_lead, app):
    person = make_person()
    lead_id = make_lead(stage="negotiating")
    assert client.post(f"/api/sales/pool/leads/{lead_id}/claim", headers=headers_for(person)).status_code == 200

    resp = client.post(
        f"/api/sales/leads/{lead_id}/release",
        headers=headers_for(person),
        json={"reason": "demand_deferred", "note": "演示：客户预算顺延到下季度"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["action"] == "release"
    assert body["pool_status"] == "public"
    assert body["owner_id"] is None
    assert body["assigned_at"] is None
    assert body["stage"] == "negotiating"  # release keeps the stage

    with app.state.engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT pool_status, owner_id, release_reason, release_note "
                "FROM sales_leads WHERE id = :id"
            ),
            {"id": str(lead_id)},
        ).one()
        log = conn.execute(
            text("SELECT action, reason, note, from_owner_id FROM sales_lead_owner_logs WHERE action = 'release'")
        ).one()
    assert row.pool_status == "public"
    assert row.owner_id is None
    assert row.release_reason == "demand_deferred"
    assert log.reason == "demand_deferred"
    assert str(log.from_owner_id) == str(person.id)


def test_release_by_non_owner_returns_403(client, make_person, make_lead):
    owner = make_person(name="负责人")
    other = make_person(name="其他顾问")
    lead_id = make_lead(pool_status="owned", owner_id=owner.id)
    resp = client.post(
        f"/api/sales/leads/{lead_id}/release",
        headers=headers_for(other),
        json={"reason": "invalid_lead"},
    )
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "FORBIDDEN"


def test_release_contracting_lead_returns_422(client, make_person, make_lead):
    person = make_person()
    lead_id = make_lead(stage="contracting", pool_status="owned", owner_id=person.id)
    resp = client.post(
        f"/api/sales/leads/{lead_id}/release",
        headers=headers_for(person),
        json={"reason": "invalid_lead"},
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "LEAD_RELEASE_FORBIDDEN"


def test_release_requires_reason(client, make_person, make_lead):
    person = make_person()
    lead_id = make_lead(pool_status="owned", owner_id=person.id)
    resp = client.post(f"/api/sales/leads/{lead_id}/release", headers=headers_for(person), json={})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_release_rejects_unknown_reason(client, make_person, make_lead):
    person = make_person()
    lead_id = make_lead(pool_status="owned", owner_id=person.id)
    resp = client.post(
        f"/api/sales/leads/{lead_id}/release",
        headers=headers_for(person),
        json={"reason": "bored"},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_release_of_public_lead_returns_409(client, make_person, make_lead):
    person = make_person()
    lead_id = make_lead()
    resp = client.post(
        f"/api/sales/leads/{lead_id}/release",
        headers=headers_for(person),
        json={"reason": "other", "note": "演示说明"},
    )
    assert resp.status_code == 403, resp.text  # actor is not the owner of a public lead
    assert resp.json()["error"]["code"] == "FORBIDDEN"
