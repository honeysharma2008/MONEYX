"""Expense management request and response schemas."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from schemas.contribution import validate_positive_money


class CreateExpenseRequest(BaseModel):
    amount: Decimal = Field(..., gt=0)
    category: str = Field(..., min_length=1, max_length=64)
    description: str = Field(..., min_length=1, max_length=500)
    payment_source: Literal["monthly_budget", "personal_savings"] = "monthly_budget"
    expense_date: date | None = None
    idempotency_key: str | None = Field(default=None, min_length=4, max_length=100)

    @field_validator("amount")
    @classmethod
    def check_amount(cls, v: Decimal) -> Decimal:
        return validate_positive_money(v)

    @field_validator("category")
    @classmethod
    def clean_category(cls, v: str) -> str:
        cleaned = " ".join(v.strip().split())
        if not cleaned:
            raise ValueError("Category is required.")
        return cleaned

    @field_validator("description")
    @classmethod
    def clean_description(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Description is mandatory.")
        return cleaned


class ReverseExpenseRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=255)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 3:
            raise ValueError("Reversal reason must be at least 3 characters.")
        return cleaned


class ExpenseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    group_id: uuid.UUID
    budget_id: uuid.UUID | None
    user_id: uuid.UUID
    user_full_name: str | None = None
    amount: Decimal
    category: str
    description: str
    payment_source: str
    expense_date: date
    status: str
    reversed_by_id: uuid.UUID | None
    reversal_reason: str | None
    reversed_at: datetime | None
    created_at: datetime
    updated_at: datetime
