"""Group management request and response schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CreateGroupRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    currency: str = Field(default="INR", min_length=3, max_length=3)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        cleaned = " ".join(v.strip().split())
        if len(cleaned) < 2:
            raise ValueError("Group name must be at least 2 characters.")
        return cleaned

    @field_validator("description")
    @classmethod
    def clean_description(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None

    @field_validator("currency")
    @classmethod
    def clean_currency(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise ValueError("Currency must be a valid 3-letter ISO code.")
        return cleaned


class GroupMemberResponse(BaseModel):
    user_id: uuid.UUID
    full_name: str
    email: str
    role: str
    status: str
    joined_at: datetime
    left_at: datetime | None = None


class GroupSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    currency: str
    owner_id: uuid.UUID
    status: str
    created_at: datetime
    closed_at: datetime | None = None
    my_role: str | None = None


class GroupDetailResponse(GroupSummaryResponse):
    members: list[GroupMemberResponse]


class LeaveGroupResponse(BaseModel):
    group_id: uuid.UUID
    settled_amount: Decimal
    message: str


class CloseGroupResponse(BaseModel):
    group_id: uuid.UUID
    status: str
    distributed_amount: Decimal
    allocations: dict[str, Decimal]
    message: str
