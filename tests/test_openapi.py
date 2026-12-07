"""OpenAPI document exposes exactly the three ticket endpoints."""
from __future__ import annotations


def test_openapi_contains_three_lead_pool_paths(client):
    spec = client.get("/openapi.json").json()
    assert "/api/sales/pool/leads/{lead_id}/claim" in spec["paths"]
    assert "/api/sales/leads/{lead_id}/release" in spec["paths"]
    assert "/api/sales/leads/{lead_id}/transfer" in spec["paths"]
    claim = spec["paths"]["/api/sales/pool/leads/{lead_id}/claim"]["post"]
    assert claim["responses"]["200"]["content"]["application/json"]
