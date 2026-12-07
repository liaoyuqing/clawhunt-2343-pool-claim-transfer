"""AC1: ten concurrent HTTP claims on the same public lead -> exactly one wins."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
from sqlalchemy import text

from tests.helpers import headers_for


def test_ten_concurrent_claims_exactly_one_succeeds(live_server, make_person, make_lead, app):
    person = make_person()
    lead_id = make_lead()
    barrier = threading.Barrier(10)

    def worker(_: int):
        barrier.wait(timeout=20)
        response = httpx.post(
            f"{live_server}/api/sales/pool/leads/{lead_id}/claim",
            headers=headers_for(person),
            timeout=60,
        )
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(worker, range(10)))

    statuses = [status for status, _ in results]
    assert statuses.count(200) == 1, results
    assert statuses.count(409) == 9, results
    for status, body in results:
        if status == 409:
            assert body["error"]["code"] == "POOL_ALREADY_CLAIMED", body

    winner = next(body for status, body in results if status == 200)
    assert winner["owner_id"] == str(person.id)

    with app.state.engine.connect() as conn:
        owner_id = conn.execute(
            text("SELECT owner_id FROM sales_leads WHERE id = :id"), {"id": str(lead_id)}
        ).scalar_one()
        claim_logs = conn.execute(
            text("SELECT count(*) FROM sales_lead_owner_logs WHERE lead_id = :id AND action = 'claim'"),
            {"id": str(lead_id)},
        ).scalar_one()
    assert str(owner_id) == str(person.id)
    assert claim_logs == 1
