"""Monthly shared budget and idempotent rollover models."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from database import Base
from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from models.user import utc_now

JSONType = JSON().with_variant(JSONB(), "postgresql")


class MonthlyBudget(Base):
    __tablename__ = "monthly_budgets"
    __table_args__ = (
        UniqueConstraint("group_id", "year", "month", name="uq_monthly_budgets_group_year_month"),
        CheckConstraint("year >= 2000 AND year <= 2100", name="monthly_budget_year_range"),
        CheckConstraint("month >= 1 AND month <= 12", name="monthly_budget_month_range"),
        CheckConstraint("total_contributions >= 0", name="monthly_budget_contrib_nonneg"),
        CheckConstraint("total_expenses >= 0", name="monthly_budget_expenses_nonneg"),
        CheckConstraint("total_settled_exit >= 0", name="monthly_budget_settled_nonneg"),
        CheckConstraint("remaining_balance >= 0", name="monthly_budget_remaining_nonneg"),
        CheckConstraint(
            "remaining_balance = total_contributions - total_expenses - total_settled_exit",
            name="monthly_budget_balance_equation",
        ),
        CheckConstraint(
            "status IN ('open', 'locked', 'rolled_over', 'closed')",
            name="monthly_budget_status_valid",
        ),
        Index("ix_monthly_budgets_status_period", "status", "year", "month"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("groups.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    month: Mapped[int] = mapped_column(Integer, nullable=False)
    total_contributions: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    total_expenses: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    total_settled_exit: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    remaining_balance: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    rollover_processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    group = relationship("Group", back_populates="budgets")


class MonthlyRollover(Base):
    """Immutable rollover record guaranteeing database-level idempotency per group/month."""

    __tablename__ = "monthly_rollovers"
    __table_args__ = (
        UniqueConstraint("group_id", "year", "month", name="uq_monthly_rollovers_group_year_month"),
        UniqueConstraint("budget_id", name="uq_monthly_rollovers_budget_id"),
        CheckConstraint("distributed_amount >= 0", name="monthly_rollover_distributed_nonneg"),
        CheckConstraint("status IN ('completed')", name="monthly_rollover_status_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("groups.id", ondelete="RESTRICT"), nullable=False
    )
    budget_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("monthly_budgets.id", ondelete="RESTRICT"), nullable=False
    )
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    month: Mapped[int] = mapped_column(Integer, nullable=False)
    total_contributions: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_expenses: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    distributed_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    summary_data: Mapped[dict] = mapped_column(JSONType, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="completed")
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
