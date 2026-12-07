"""Acceptance tests for POST /api/sales/leads/{id}/transfer."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from tests.helpers import ADMIN_ID, ORG_ID, OTHER_TEAM_ID, SITE_ID, TEAM_ID, headers_for


def test_supervisor_transfers_lead_and_notifies_both_sides(client, make_person, make_lead, app):
    owner = make_person(name="原负责人")
    target = make_person(name="接手顾问")
    supervisor = make_person(role="supervisor", name="演示主管")
    lead_id = make_lead(pool_status="owned", owner_id=owner.id, stage="site_visit")

    resp = client.post(
        f"/api/sales/leads/{lead_id}/transfer",
        headers=headers_for(supervisor),
        json={"target_consultant_id": str(target.id), "note": "演示：主管指派"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["action"] == "transfer"
    assert body["owner_id"] == str(target.id)
    assert body["stage"] == "site_visit"
    assert body["notifications_created"] == 2

    with app.state.engine.connect() as conn:
        log = conn.execute(
            text("SELECT from_owner_id, to_owner_id, actor_id FROM sales_lead_owner_logs WHERE action = 'transfer'")
        ).one()
        notifications = conn.execute(
            text("SELECT recipient_id, template, status FROM sales_notifications ORDER BY recipient_id")
        ).all()
    assert str(log.from_owner_id) == str(owner.id)
    assert str(log.to_owner_id) == str(target.id)
    assert str(log.actor_id) == str(supervisor.id)
    assert {str(n.recipient_id) for n in notifications} == {str(owner.id), str(target.id)}
    assert {n.template for n in notifications} == {"lead_transferred"}
    assert {n.status for n in notifications} == {"pending"}


def test_consultant_transfer_returns_403(client, make_person, make_lead):
    owner = make_person(name="负责人")
    target = make_person(name="目标顾问")
    consultant = make_person(name="普通顾问")
    lead_id = make_lead(pool_status="owned", owner_id=owner.id)

    resp = client.post(
        f"/api/sales/leads/{lead_id}/transfer",
        headers=headers_for(consultant),
        json={"target_consultant_id": str(target.id)},
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["error"]["code"] == "FORBIDDEN"


def test_club_manager_can_transfer(client, make_person, make_lead):
    owner = make_person(name="负责人")
    target = make_person(name="目标顾问")
    manager = make_person(role="club_manager", name="会所负责人")
    lead_id = make_lead(pool_status="owned", owner_id=owner.id)
    resp = client.post(
        f"/api/sales/leads/{lead_id}/transfer",
        headers=headers_for(manager),
        json={"target_consultant_id": str(target.id)},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["owner_id"] == str(target.id)


def test_transfer_to_consultant_of_another_team_returns_422(client, make_person, make_lead):
    owner = make_person(name="负责人")
    outsider = make_person(name="外团队顾问", team_id=OTHER_TEAM_ID)
    supervisor = make_person(role="supervisor", name="演示主管")
    lead_id = make_lead(pool_status="owned", owner_id=owner.id)
    resp = client.post(
        f"/api/sales/leads/{lead_id}/transfer",
        headers=headers_for(supervisor),
        json={"target_consultant_id": str(outsider.id)},
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "TRANSFER_TARGET_OUT_OF_TEAM"


def test_transfer_to_inactive_or_unknown_target_returns_422(client, make_person, make_lead):
    owner = make_person(name="负责人")
    supervisor = make_person(role="supervisor", name="演示主管")
    lead_id = make_lead(pool_status="owned", owner_id=owner.id)
    resp = client.post(
        f"/api/sales/leads/{lead_id}/transfer",
        headers=headers_for(supervisor),
        json={"target_consultant_id": str(uuid.uuid4())},
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "TRANSFER_TARGET_INVALID"


def test_transfer_respects_target_holding_limit(client, make_person, make_lead, app):
    owner = make_person(name="负责人")
    target = make_person(name="满仓顾问")
    supervisor = make_person(role="supervisor", name="演示主管")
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
                    "lead_no": f"DEMO-TGT-{i}",
                    "title": "演示目标持有线索",
                    "owner": str(target.id),
                    "team": str(TEAM_ID),
                },
            )
    lead_id = make_lead(pool_status="owned", owner_id=owner.id)
    resp = client.post(
        f"/api/sales/leads/{lead_id}/transfer",
        headers=headers_for(supervisor),
        json={"target_consultant_id": str(target.id)},
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "LEAD_HOLDING_LIMIT"


def test_transfer_of_public_lead_returns_409(client, make_person, make_lead):
    target = make_person(name="目标顾问")
    supervisor = make_person(role="supervisor", name="演示主管")
    lead_id = make_lead()
    resp = client.post(
        f"/api/sales/leads/{lead_id}/transfer",
        headers=headers_for(supervisor),
        json={"target_consultant_id": str(target.id)},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"]["code"] == "LEAD_NOT_OWNED"


def test_transfer_to_current_owner_returns_422(client, make_person, make_lead):
    owner = make_person(name="负责人")
    supervisor = make_person(role="supervisor", name="演示主管")
    lead_id = make_lead(pool_status="owned", owner_id=owner.id)
    resp = client.post(
        f"/api/sales/leads/{lead_id}/transfer",
        headers=headers_for(supervisor),
        json={"target_consultant_id": str(owner.id)},
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "TRANSFER_TARGET_INVALID"
