"""Sales workbench endpoints for the lead pool (3 routes)."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.services import leads as lead_service
from app.iam import Actor, get_actor
from app.schemas import LeadActionResponse, ReleaseRequest, TransferRequest

router = APIRouter(prefix="/api/sales", tags=["sales-leads"])


def get_db(request: Request):
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


@router.post("/pool/leads/{lead_id}/claim", response_model=LeadActionResponse, status_code=200)
def claim_lead(
    lead_id: uuid.UUID,
    request: Request,
    actor: Actor = Depends(get_actor),
    db: Session = Depends(get_db),
) -> LeadActionResponse:
    result = lead_service.claim_lead(db, lead_id, actor, request.app.state.settings)
    return LeadActionResponse(**result)


@router.post("/leads/{lead_id}/release", response_model=LeadActionResponse, status_code=200)
def release_lead(
    lead_id: uuid.UUID,
    payload: ReleaseRequest,
    request: Request,
    actor: Actor = Depends(get_actor),
    db: Session = Depends(get_db),
) -> LeadActionResponse:
    result = lead_service.release_lead(
        db, lead_id, actor, request.app.state.settings, payload.reason, payload.note
    )
    return LeadActionResponse(**result)


@router.post("/leads/{lead_id}/transfer", response_model=LeadActionResponse, status_code=200)
def transfer_lead(
    lead_id: uuid.UUID,
    payload: TransferRequest,
    request: Request,
    actor: Actor = Depends(get_actor),
    db: Session = Depends(get_db),
) -> LeadActionResponse:
    if actor.role not in lead_service.TRANSFER_ROLES:
        raise ApiError(403, "FORBIDDEN", "only a supervisor or club manager can transfer a lead")
    result = lead_service.transfer_lead(
        db, lead_id, actor, request.app.state.settings, payload.target_consultant_id, payload.note
    )
    return LeadActionResponse(**result)
