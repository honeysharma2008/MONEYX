"""Shared service helpers for audit logging and consistent period calculation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from config import get_settings
from models.audit_log import AuditLog
from sqlalchemy.orm import Session


def get_current_period(now: datetime | None = None) -> tuple[int, int]:
    """Return (year, month) in the configured rollover timezone."""
    tz = get_settings().get_rollover_tz()
    current = (now or datetime.now(UTC)).astimezone(tz)
    return current.year, current.month


def record_audit_log(
    db: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: str | uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    actor_type: str = "user",
    group_id: uuid.UUID | None = None,
    before_state: dict | None = None,
    after_state: dict | None = None,
    ip_address: str | None = None,
) -> AuditLog:
    """Append an immutable audit log entry within the caller's transaction."""
    entry = AuditLog(
        actor_id=actor_id,
        actor_type=actor_type,
        group_id=group_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        before_state=before_state,
        after_state=after_state,
        ip_address=ip_address,
    )
    db.add(entry)
    return entry
