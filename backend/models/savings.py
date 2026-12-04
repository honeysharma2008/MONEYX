"""Individually owned member savings account and ledger transaction models."""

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
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from models.user import utc_now


class SavingsAccount(Base):
    __tablename__ = "savings_accounts"
    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_savings_accounts_group_user"),
        CheckConstraint("balance >= 0", name="savings_account_balance_nonneg"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("groups.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    balance: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    user = relationship("User")
    transactions = relationship("SavingsTransaction", back_populates="savings_account")


class SavingsTransaction(Base):
    __tablename__ = "savings_transactions"
    __table_args__ = (
        CheckConstraint("amount > 0", name="savings_tx_amount_positive"),
        CheckConstraint("balance_after >= 0", name="savings_tx_balance_after_nonneg"),
        CheckConstraint("direction IN ('credit', 'debit')", name="savings_tx_direction_valid"),
        CheckConstraint(
            "transaction_type IN ('deposit', 'withdrawal', 'personal_expense', "
            "'personal_expense_reversal', 'monthly_rollover', 'exit_settlement', "
            "'group_closure_settlement')",
            name="savings_tx_type_valid",
        ),
        Index(
            "uq_savings_tx_idempotency",
            "savings_account_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
            sqlite_where=text("idempotency_key IS NOT NULL"),
        ),
        Index("ix_savings_tx_group_user_created", "group_id", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    savings_account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("savings_accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("groups.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    transaction_type: Mapped[str] = mapped_column(String(32), nullable=False)
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    reference_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    savings_account = relationship("SavingsAccount", back_populates="transactions")
