"""Shared constants and factories for the test suite (all data is fictional)."""
from __future__ import annotations

import uuid
from dataclasses import dataclass

ORG_ID = uuid.UUID("00000000-0000-4000-8000-0000000000aa")
SITE_ID = uuid.UUID("00000000-0000-4000-8000-0000000000bb")
TEAM_ID = uuid.UUID("00000000-0000-4000-8000-0000000000cc")
OTHER_TEAM_ID = uuid.UUID("00000000-0000-4000-8000-0000000000dd")
ADMIN_ID = uuid.UUID("00000000-0000-4000-8000-0000000000ee")


@dataclass(frozen=True)
class Person:
    id: uuid.UUID
    role: str


def headers_for(person: Person, role: str | None = None) -> dict[str, str]:
    return {
        "X-Actor-Id": str(person.id),
        "X-Actor-Role": role or person.role,
        "X-Org-Id": str(ORG_ID),
        "X-Site-Id": str(SITE_ID),
    }
