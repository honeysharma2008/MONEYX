"""Individual and group savings schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from schemas.budget import MemberSavingsSummary
from schemas.contribution import validate_positive_money


class SavingsAmountRequest(BaseModel):
    amount: Decimal = Field(..., gt=0)
    description: str = Field(..., min_length=1, max_length=255)
    idempotency_key: str | None = Field(default=None, min_length=4, max_length=100)

    @field_validator("amount")
    @classmethod
    def check_amount(cls, v: Decimal) -> Decimal:
        return validate_positive_money(v)

    @field_validator("description")
    @classmethod
    def clean_description(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Description is required.")
        return cleaned


class SavingsAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    group_id: uuid.UUID
    user_id: uuid.UUID
    balance: Decimal
    updated_at: datetime


class GroupSavingsOverviewResponse(BaseModel):
    group_id: uuid.UUID
    currency: str
    total_group_savings: Decimal
    members: list[MemberSavingsSummary]


class SavingsTransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    savings_account_id: uuid.UUID
    group_id: uuid.UUID
    user_id: uuid.UUID
    user_full_name: str | None = None
    transaction_type: str
    direction: str
    amount: Decimal
    balance_after: Decimal
    description: str
    reference_id: uuid.UUID | None
    created_at: datetime
