"""Contribution schemas and strict Decimal money validation."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def validate_positive_money(value: Decimal) -> Decimal:
    """Validate finite positive monetary amount with at most 2 decimal places."""
    if not value.is_finite():
        raise ValueError("Monetary amount must be a finite number.")
    exponent = value.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise ValueError("Monetary amount cannot have more than 2 decimal places.")
    quantized = value.quantize(Decimal("0.01"))
    if quantized <= Decimal("0.00"):
        raise ValueError("Monetary amount must be greater than zero.")
    if quantized > Decimal("999999999999.99"):
        raise ValueError("Monetary amount exceeds maximum supported value.")
    return quantized


class CreateContributionRequest(BaseModel):
    amount: Decimal = Field(..., gt=0)
    note: str | None = Field(default=None, max_length=255)
    contribution_date: date | None = None
    idempotency_key: str | None = Field(default=None, min_length=4, max_length=100)

    @field_validator("amount")
    @classmethod
    def check_amount(cls, v: Decimal) -> Decimal:
        return validate_positive_money(v)

    @field_validator("note")
    @classmethod
    def clean_note(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None


class ContributionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    group_id: uuid.UUID
    budget_id: uuid.UUID
    user_id: uuid.UUID
    user_full_name: str | None = None
    amount: Decimal
    note: str | None
    settled_on_exit: bool
    contributed_at: datetime
    created_at: datetime
