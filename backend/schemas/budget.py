"""Monthly budget, rollover, dashboard, and reporting schemas."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from schemas.expense import ExpenseResponse
from schemas.group import GroupMemberResponse


class MemberContributionSummary(BaseModel):
    user_id: uuid.UUID
    full_name: str
    total_contributed: Decimal


class MonthlyBudgetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    group_id: uuid.UUID
    year: int
    month: int
    total_contributions: Decimal
    total_expenses: Decimal
    total_settled_exit: Decimal
    remaining_balance: Decimal
    status: str
    rollover_processed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    member_contributions: list[MemberContributionSummary] = []


class RolloverRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    group_id: uuid.UUID
    budget_id: uuid.UUID
    year: int
    month: int
    total_contributions: Decimal
    total_expenses: Decimal
    distributed_amount: Decimal
    summary_data: dict
    status: str
    processed_at: datetime


class MemberSavingsSummary(BaseModel):
    user_id: uuid.UUID
    full_name: str
    balance: Decimal
    member_status: str


class CategorySpendingItem(BaseModel):
    category: str
    total_amount: Decimal
    expense_count: int


class MemberSpendingItem(BaseModel):
    user_id: uuid.UUID
    full_name: str
    budget_spent: Decimal
    savings_spent: Decimal
    total_spent: Decimal
    expense_count: int


class DashboardResponse(BaseModel):
    group_id: uuid.UUID
    group_name: str
    currency: str
    group_status: str
    year: int
    month: int
    members: list[GroupMemberResponse]
    individual_contributions: list[MemberContributionSummary]
    total_monthly_budget: Decimal
    total_monthly_expenses: Decimal
    total_settled_exit: Decimal
    remaining_monthly_budget: Decimal
    total_group_savings: Decimal
    individual_savings_breakdown: list[MemberSavingsSummary]
    recent_expenses: list[ExpenseResponse]
    category_spending: list[CategorySpendingItem]
    individual_spending_stats: list[MemberSpendingItem]


class MonthlyReportResponse(BaseModel):
    group_id: uuid.UUID
    group_name: str
    currency: str
    year: int
    month: int
    budget_status: str
    total_contributions: Decimal
    total_expenses: Decimal
    total_settled_exit: Decimal
    remaining_balance: Decimal
    individual_contributions: list[MemberContributionSummary]
    category_spending: list[CategorySpendingItem]
    individual_spending_stats: list[MemberSpendingItem]
    rollover: RolloverRecordResponse | None = None
    period_start: date
    period_end: date
