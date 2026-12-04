"""Expense model with mandatory description, payment source, and non-destructive reversal."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from database import Base
from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from models.user import utc_now


class Expense(Base):
    __tablename__ = "expenses"
    __table_args__ = (
        CheckConstraint("amount > 0", name="expense_amount_positive"),
        CheckConstraint("length(trim(description)) > 0", name="expense_description_nonempty"),
        CheckConstraint("length(trim(category)) > 0", name="expense_category_nonempty"),
        CheckConstraint(
            "payment_source IN ('monthly_budget', 'personal_savings')",
            name="expense_payment_source_valid",
        ),
        CheckConstraint("status IN ('posted', 'reversed')", name="expense_status_valid"),
        Index(
            "uq_expenses_idempotency",
            "group_id",
            "user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
            sqlite_where=text("idempotency_key IS NOT NULL"),
        ),
        Index("ix_expenses_group_date", "group_id", "expense_date"),
        Index("ix_expenses_group_category", "group_id", "category"),
        Index("ix_expenses_budget_status", "budget_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("groups.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    budget_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("monthly_budgets.id", ondelete="RESTRICT"),
        nullable=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    payment_source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="monthly_budget"
    )
    expense_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="posted")
    reversed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    reversal_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    user = relationship("User", foreign_keys=[user_id])
    reversed_by = relationship("User", foreign_keys=[reversed_by_id])
    budget = relationship("MonthlyBudget")
