"""Live evidence for the four acceptance criteria (real PostgreSQL, real HTTP).

Usage:
    export DATABASE_URL=postgresql+psycopg://user:pass@127.0.0.1:5432/db
    python scripts/ac_evidence.py

The script truncates the four tables, starts uvicorn on a free local port and
prints the status + error code of every acceptance scenario. Data is fictional.
"""
from __future__ import annotations

import json
import os
import pathlib
import socket
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import httpx

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import models  # noqa: E402
from app.config import load_settings  # noqa: E402
from app.main import create_app  # noqa: E402

ORG_ID = uuid.UUID("00000000-0000-4000-8000-0000000000aa")
SITE_ID = uuid.UUID("00000000-0000-4000-8000-0000000000bb")
TEAM_ID = uuid.UUID("00000000-0000-4000-8000-0000000000cc")
ADMIN_ID = uuid.UUID("00000000-0000-4000-8000-0000000000ee")


def headers(actor: dict) -> dict[str, str]:
    return {
        "X-Actor-Id": str(actor["id"]),
        "X-Actor-Role": actor["role"],
        "X-Org-Id": str(ORG_ID),
        "X-Site-Id": str(SITE_ID),
    }


def main() -> None:
    settings = load_settings()
    app = create_app(settings)
    with app.state.engine.begin() as conn:
        conn.exec_driver_sql(
            "TRUNCATE sales_notifications, sales_lead_owner_logs, sales_leads, sales_consultants"
        )
    factory = app.state.session_factory

    def person(role: str = "consultant", name: str = "演示顾问") -> dict:
        db = factory()
        try:
            row = models.Consultant(
                id=uuid.uuid4(), org_id=ORG_ID, site_id=SITE_ID, created_by=ADMIN_ID,
                display_name=name, role=role, status="active", team_id=TEAM_ID,
            )
            db.add(row)
            db.commit()
            return {"id": row.id, "role": role}
        finally:
            db.close()

    def lead(**overrides) -> str:
        db = factory()
        try:
            values = dict(
                org_id=ORG_ID, site_id=SITE_ID, created_by=ADMIN_ID,
                lead_no=f"DEMO-{uuid.uuid4().hex[:8].upper()}", title="演示会员线索",
                source="demo", stage="contacted", pool_status="public", owner_id=None,
                team_id=TEAM_ID, registered_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
            )
            values.update(overrides)
            row = models.Lead(**values)
            db.add(row)
            db.commit()
            return str(row.id)
        finally:
            db.close()

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 20
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    if not server.started:
        raise RuntimeError("server did not start")
    base = f"http://127.0.0.1:{port}"

    try:
        # AC1 - 10 concurrent claims on the same public lead
        consultant = person(name="演示顾问A")
        lead1 = lead()
        barrier = threading.Barrier(10)

        def claim_once(_: int):
            barrier.wait(timeout=30)
            r = httpx.post(f"{base}/api/sales/pool/leads/{lead1}/claim", headers=headers(consultant), timeout=60)
            return r.status_code, r.json()

        with ThreadPoolExecutor(max_workers=10) as pool:
            results = list(pool.map(claim_once, range(10)))
        statuses = [s for s, _ in results]
        codes = [b["error"]["code"] for s, b in results if s != 200]
        print(f"AC1 concurrent_claims=10 statuses={{200: {statuses.count(200)}, 409: {statuses.count(409)}}}")
        print(f"AC1 409_codes={sorted(set(codes))} distinct_codes={len(set(codes))}")
        print("AC1 sample_error_body=" + json.dumps(next(b for s, b in results if s == 409), ensure_ascii=False))

        # AC2 - 11th claim of the Shanghai day
        daily = person(name="演示顾问B")
        leads = [lead() for _ in range(11)]
        ok = 0
        for lead_id in leads[:10]:
            r = httpx.post(f"{base}/api/sales/pool/leads/{lead_id}/claim", headers=headers(daily), timeout=60)
            ok += int(r.status_code == 200)
        r11 = httpx.post(f"{base}/api/sales/pool/leads/{leads[10]}/claim", headers=headers(daily), timeout=60)
        print(f"AC2 first_10_claims_ok={ok} 11th_status={r11.status_code} 11th_body={json.dumps(r11.json(), ensure_ascii=False)}")

        # AC3 - previous owner inside the reclaim cooldown
        recycled = person(name="原负责人C")
        blocked_until = datetime.now(timezone.utc) + timedelta(hours=2)
        lead3 = lead(recycled_from_owner_id=recycled["id"], reclaim_blocked_until=blocked_until)
        r3 = httpx.post(f"{base}/api/sales/pool/leads/{lead3}/claim", headers=headers(recycled), timeout=60)
        print(f"AC3 original_owner_status={r3.status_code} body={json.dumps(r3.json(), ensure_ascii=False)}")

        # AC4 - consultant transfer 403, contracting release 422
        owner = person(name="负责人D")
        target = person(name="目标顾问E")
        plain = person(name="普通顾问F")
        supervisor = person(role="supervisor", name="演示主管G")
        lead4 = lead(pool_status="owned", owner_id=owner["id"])
        r4a = httpx.post(
            f"{base}/api/sales/leads/{lead4}/transfer",
            headers=headers(plain),
            json={"target_consultant_id": str(target["id"])},
            timeout=60,
        )
        contracting = lead(stage="contracting", pool_status="owned", owner_id=owner["id"])
        r4b = httpx.post(
            f"{base}/api/sales/leads/{contracting}/release",
            headers=headers(owner),
            json={"reason": "invalid_lead"},
            timeout=60,
        )
        r4c = httpx.post(
            f"{base}/api/sales/leads/{lead4}/transfer",
            headers=headers(supervisor),
            json={"target_consultant_id": str(target["id"]), "note": "演示：主管转派"},
            timeout=60,
        )
        print(f"AC4 consultant_transfer_status={r4a.status_code} body={json.dumps(r4a.json(), ensure_ascii=False)}")
        print(f"AC4 contracting_release_status={r4b.status_code} body={json.dumps(r4b.json(), ensure_ascii=False)}")
        print(f"AC4 supervisor_transfer_status={r4c.status_code} new_owner={r4c.json().get('owner_id')} notifications={r4c.json().get('notifications_created')}")
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        app.state.engine.dispose()


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    main()
