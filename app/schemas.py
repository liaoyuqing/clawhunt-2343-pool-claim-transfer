"""Request / response models (Pydantic v2)."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ReleaseReason = Literal["invalid_lead", "demand_deferred", "long_unreachable", "other"]


class ReleaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: ReleaseReason = Field(..., description="无效线索 / 需求暂缓 / 长期联系不上 / 其他")
    note: str | None = Field(default=None, max_length=500)


class TransferRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_consultant_id: uuid.UUID
    note: str | None = Field(default=None, max_length=500)


class LeadActionResponse(BaseModel):
    lead_id: uuid.UUID
    action: Literal["claim", "release", "transfer"]
    pool_status: Literal["public", "owned"]
    owner_id: uuid.UUID | None
    stage: str
    assigned_at: datetime | None
    registered_at: datetime | None
    log_id: uuid.UUID
    notifications_created: int = 0


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict = {}


class ErrorResponse(BaseModel):
    error: ErrorBody
