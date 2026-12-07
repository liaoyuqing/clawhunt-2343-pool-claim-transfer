"""IAM stub for S2-IAM (identity / role / data scope).

In production the caller identity comes from the IAM-issued token. Until S2-IAM is
integrated this stub reads the same claims from request headers, so swapping in the
real verifier only touches this module:

    X-Actor-Id    -> sub        (consultant / supervisor / club_manager user id)
    X-Actor-Role  -> role       (consultant | supervisor | club_manager)
    X-Org-Id      -> org_id     (tenant scope)
    X-Site-Id     -> site_id    (club / site scope)
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from fastapi import Request

from app.errors import ApiError
from app.models import ROLES


@dataclass(frozen=True)
class Actor:
    id: uuid.UUID
    org_id: uuid.UUID
    site_id: uuid.UUID
    role: str


def _uuid_header(request: Request, name: str) -> uuid.UUID:
    raw = request.headers.get(name)
    if not raw:
        raise ApiError(401, "UNAUTHENTICATED", f"missing identity header {name}")
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise ApiError(401, "UNAUTHENTICATED", f"invalid {name}") from exc


def get_actor(request: Request) -> Actor:
    if request.app.state.settings.iam_mode != "stub":
        raise ApiError(503, "IAM_NOT_CONFIGURED", "only IAM_MODE=stub is available in this ticket")
    role = request.headers.get("X-Actor-Role") or ""
    if role not in ROLES:
        raise ApiError(401, "UNAUTHENTICATED", "missing or unknown X-Actor-Role")
    return Actor(
        id=_uuid_header(request, "X-Actor-Id"),
        org_id=_uuid_header(request, "X-Org-Id"),
        site_id=_uuid_header(request, "X-Site-Id"),
        role=role,
    )
