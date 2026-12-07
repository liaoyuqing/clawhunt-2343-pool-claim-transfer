"""Lead pool business rules: claim / release / transfer."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.config import Settings
from app.errors import ApiError
from app.iam import Actor

TRANSFER_ROLES = ("supervisor", "club_manager")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def business_day_bounds(now: datetime, settings: Settings) -> tuple[datetime, datetime]:
    """[00:00, next 00:00) of the Asia/Shanghai natural day, as aware UTC instants."""
    local = now.astimezone(settings.tz)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    return start, end


def _holding_count(session: Session, owner_id: uuid.UUID) -> int:
    return session.execute(
        select(func.count())
        .select_from(models.Lead)
        .where(
            models.Lead.owner_id == owner_id,
            models.Lead.pool_status == "owned",
            models.Lead.deleted_at.is_(None),
        )
    ).scalar_one()


def _daily_claim_count(session: Session, actor_id: uuid.UUID, settings: Settings, now: datetime) -> int:
    start, end = business_day_bounds(now, settings)
    return session.execute(
        select(func.count())
        .select_from(models.LeadOwnerLog)
        .where(
            models.LeadOwnerLog.actor_id == actor_id,
            models.LeadOwnerLog.action == "claim",
            models.LeadOwnerLog.created_at >= start,
            models.LeadOwnerLog.created_at < end,
        )
    ).scalar_one()


def _lock_lead(session: Session, lead_id: uuid.UUID, actor: Actor) -> models.Lead:
    """SELECT ... FOR UPDATE inside the tenant scope: the row lock serialises concurrent claims."""
    lead = session.execute(
        select(models.Lead)
        .where(
            models.Lead.id == lead_id,
            models.Lead.org_id == actor.org_id,
            models.Lead.site_id == actor.site_id,
            models.Lead.deleted_at.is_(None),
        )
        .with_for_update()
    ).scalar_one_or_none()
    if lead is None:
        raise ApiError(404, "LEAD_NOT_FOUND", "lead not found in the caller data scope")
    return lead


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def claim_lead(session: Session, lead_id: uuid.UUID, actor: Actor, settings: Settings) -> dict:
    now = utcnow()
    lead = _lock_lead(session, lead_id, actor)

    if lead.pool_status != "public" or lead.owner_id is not None:
        raise ApiError(409, "POOL_ALREADY_CLAIMED", "this lead has already been claimed")

    if (
        lead.recycled_from_owner_id == actor.id
        and lead.reclaim_blocked_until is not None
        and now < lead.reclaim_blocked_until
    ):
        raise ApiError(
            422,
            "POOL_RECLAIM_COOLDOWN",
            "the previous owner cannot reclaim this lead during the cooldown window",
            {"reclaim_blocked_until": lead.reclaim_blocked_until.isoformat()},
        )

    if _daily_claim_count(session, actor.id, settings, now) >= settings.daily_claim_limit:
        raise ApiError(
            422,
            "POOL_DAILY_LIMIT",
            "daily claim limit reached",
            {"limit": settings.daily_claim_limit},
        )

    if _holding_count(session, actor.id) >= settings.holding_limit:
        raise ApiError(
            422,
            "LEAD_HOLDING_LIMIT",
            "holding limit reached",
            {"limit": settings.holding_limit},
        )

    previous_registered_at = lead.registered_at
    previous_stage = lead.stage
    lead.owner_id = actor.id
    lead.pool_status = "owned"
    lead.assigned_at = now
    lead.registered_at = now
    lead.released_at = None
    lead.release_reason = None
    lead.release_note = None
    lead.updated_at = now

    log = models.LeadOwnerLog(
        org_id=lead.org_id,
        site_id=lead.site_id,
        created_by=actor.id,
        lead_id=lead.id,
        action="claim",
        actor_id=actor.id,
        from_owner_id=None,
        to_owner_id=actor.id,
        payload={
            "previous_registered_at": _iso(previous_registered_at),
            "previous_stage": previous_stage,
            "stage_after": lead.stage,
        },
    )
    session.add(log)
    session.flush()
    session.commit()
    return {
        "lead_id": lead.id,
        "action": "claim",
        "pool_status": lead.pool_status,
        "owner_id": lead.owner_id,
        "stage": lead.stage,
        "assigned_at": lead.assigned_at,
        "registered_at": lead.registered_at,
        "log_id": log.id,
        "notifications_created": 0,
    }


def release_lead(
    session: Session,
    lead_id: uuid.UUID,
    actor: Actor,
    settings: Settings,
    reason: str,
    note: str | None,
) -> dict:
    now = utcnow()
    lead = _lock_lead(session, lead_id, actor)

    if lead.owner_id != actor.id:
        raise ApiError(403, "FORBIDDEN", "only the current owner can release this lead")
    if lead.pool_status != "owned":
        raise ApiError(409, "LEAD_NOT_OWNED", "the lead is not owned by anyone")
    if lead.stage == "contracting":
        raise ApiError(422, "LEAD_RELEASE_FORBIDDEN", "a lead in the contracting stage cannot be released")

    previous_stage = lead.stage
    previous_assigned_at = lead.assigned_at
    lead.pool_status = "public"
    lead.owner_id = None
    lead.assigned_at = None
    lead.released_at = now
    lead.release_reason = reason
    lead.release_note = note
    lead.recycled_from_owner_id = actor.id
    lead.reclaim_blocked_until = now + timedelta(days=settings.reclaim_cooldown_days)
    lead.updated_at = now

    log = models.LeadOwnerLog(
        org_id=lead.org_id,
        site_id=lead.site_id,
        created_by=actor.id,
        lead_id=lead.id,
        action="release",
        actor_id=actor.id,
        from_owner_id=actor.id,
        to_owner_id=None,
        reason=reason,
        note=note,
        payload={
            "previous_stage": previous_stage,
            "previous_assigned_at": _iso(previous_assigned_at),
            "reclaim_blocked_until": lead.reclaim_blocked_until.isoformat(),
        },
    )
    session.add(log)
    session.flush()
    session.commit()
    return {
        "lead_id": lead.id,
        "action": "release",
        "pool_status": lead.pool_status,
        "owner_id": None,
        "stage": lead.stage,
        "assigned_at": None,
        "registered_at": lead.registered_at,
        "log_id": log.id,
        "notifications_created": 0,
    }


def _check_transfer_target(session: Session, lead: models.Lead, target_id: uuid.UUID, settings: Settings) -> models.Consultant:
    target = session.execute(
        select(models.Consultant).where(
            models.Consultant.id == target_id,
            models.Consultant.org_id == lead.org_id,
            models.Consultant.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if target is None or target.status != "active" or target.role != "consultant":
        raise ApiError(422, "TRANSFER_TARGET_INVALID", "target must be an active consultant")
    if lead.team_id is not None and target.team_id != lead.team_id:
        raise ApiError(422, "TRANSFER_TARGET_OUT_OF_TEAM", "target belongs to another team")
    if _holding_count(session, target.id) >= settings.holding_limit:
        raise ApiError(
            422,
            "LEAD_HOLDING_LIMIT",
            "target consultant has reached the holding limit",
            {"limit": settings.holding_limit},
        )
    return target


def transfer_lead(
    session: Session,
    lead_id: uuid.UUID,
    actor: Actor,
    settings: Settings,
    target_id: uuid.UUID,
    note: str | None,
) -> dict:
    now = utcnow()
    lead = _lock_lead(session, lead_id, actor)

    if lead.pool_status != "owned" or lead.owner_id is None:
        raise ApiError(409, "LEAD_NOT_OWNED", "only an owned lead can be transferred")
    if target_id == lead.owner_id:
        raise ApiError(422, "TRANSFER_TARGET_INVALID", "lead already belongs to the target consultant")

    target = _check_transfer_target(session, lead, target_id, settings)
    previous_owner = lead.owner_id
    previous_stage = lead.stage

    lead.owner_id = target.id
    lead.pool_status = "owned"
    lead.assigned_at = now
    lead.updated_at = now

    log = models.LeadOwnerLog(
        org_id=lead.org_id,
        site_id=lead.site_id,
        created_by=actor.id,
        lead_id=lead.id,
        action="transfer",
        actor_id=actor.id,
        from_owner_id=previous_owner,
        to_owner_id=target.id,
        note=note,
        payload={"previous_stage": previous_stage, "stage_after": lead.stage, "note": note},
    )
    session.add(log)

    recipients = [previous_owner, target.id]
    for recipient in recipients:
        session.add(
            models.Notification(
                org_id=lead.org_id,
                site_id=lead.site_id,
                created_by=actor.id,
                recipient_id=recipient,
                channel="in_app",
                template="lead_transferred",
                payload={
                    "lead_id": str(lead.id),
                    "lead_no": lead.lead_no,
                    "from_owner_id": str(previous_owner),
                    "to_owner_id": str(target.id),
                    "transferred_by": str(actor.id),
                },
                status="pending",
            )
        )

    session.flush()
    session.commit()
    return {
        "lead_id": lead.id,
        "action": "transfer",
        "pool_status": lead.pool_status,
        "owner_id": lead.owner_id,
        "stage": lead.stage,
        "assigned_at": lead.assigned_at,
        "registered_at": lead.registered_at,
        "log_id": log.id,
        "notifications_created": len(recipients),
    }
