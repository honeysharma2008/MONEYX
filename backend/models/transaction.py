"""Immutable unified financial ledger transaction model."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from database import Base
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from models.user import utc_now


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("amount >= 0", name="transaction_amount_nonneg"),
        CheckConstraint(
            "transaction_type IN ('contribution', 'budget_expense', 'budget_expense_reversal', "
            "'savings_deposit', 'savings_withdrawal', 'savings_expense', "
            "'savings_expense_reversal', 'rollover_transfer', 'exit_settlement', "
            "'closure_settlement')",
            name="transaction_type_valid",
        ),
        Index("ix_transactions_group_created", "group_id", "created_at"),
        Index("ix_transactions_user_created", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("groups.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    budget_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("monthly_budgets.id", ondelete="RESTRICT"), nullable=True
    )
    savings_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("savings_accounts.id", ondelete="RESTRICT"), nullable=True
    )
    transaction_type: Mapped[str] = mapped_column(String(40), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    reference_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    reference_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
