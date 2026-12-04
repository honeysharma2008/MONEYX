"""Group invitation request and response schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from schemas.auth import normalize_and_validate_email


class CreateInvitationRequest(BaseModel):
    invited_email: str | None = Field(default=None, max_length=255)
    max_uses: int = Field(default=1, ge=1, le=50)
    expires_in_hours: int = Field(default=72, ge=1, le=720)

    @field_validator("invited_email")
    @classmethod
    def clean_email(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        return normalize_and_validate_email(v)


class InvitationCreatedResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    group_id: uuid.UUID
    invited_email: str | None
    invite_code: str
    status: str
    max_uses: int
    use_count: int
    expires_at: datetime
    created_at: datetime


class InvitationSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    group_id: uuid.UUID
    invited_by: uuid.UUID
    invited_email: str | None
    status: str
    max_uses: int
    use_count: int
    expires_at: datetime
    revoked_at: datetime | None
    created_at: datetime


class JoinByInvitationRequest(BaseModel):
    invite_code: str = Field(..., min_length=8, max_length=256)

    @field_validator("invite_code")
    @classmethod
    def clean_code(cls, v: str) -> str:
        return v.strip()
