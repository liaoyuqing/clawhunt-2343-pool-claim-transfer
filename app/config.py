"""Environment-only configuration. No credentials or secrets live in code."""
from __future__ import annotations

import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Settings:
    database_url: str
    daily_claim_limit: int = 10
    holding_limit: int = 150
    reclaim_cooldown_days: int = 30
    business_timezone: str = "Asia/Shanghai"
    iam_mode: str = "stub"

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.business_timezone)


def load_settings() -> Settings:
    url = os.getenv("DATABASE_URL") or os.getenv("TEST_DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is required (never hard-coded)")
    return Settings(
        database_url=url,
        daily_claim_limit=int(os.getenv("DAILY_CLAIM_LIMIT", "10")),
        holding_limit=int(os.getenv("LEAD_HOLDING_LIMIT", "150")),
        reclaim_cooldown_days=int(os.getenv("RECLAIM_COOLDOWN_DAYS", "30")),
        business_timezone=os.getenv("BUSINESS_TIMEZONE", "Asia/Shanghai"),
        iam_mode=os.getenv("IAM_MODE", "stub"),
    )
