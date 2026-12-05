"""Expense recording, filtering, search, and non-destructive reversal service."""

from __future__ import annotations

import calendar
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import get_settings
from models.expense import Expense
from models.monthly_budget import MonthlyBudget
from models.transaction import Transaction
from models.user import User
from schemas.expense import ExpenseResponse
from security.permissions import require_group_member
from services import get_current_period, record_audit_log
from services.rollover_service import ensure_monthly_budget_exists
from services.savings_service import apply_savings_credit, apply_savings_debit


def _to_response(expense: Expense, full_name: str | None) -> ExpenseResponse:
    return ExpenseResponse(
        id=expense.id,
        group_id=expense.group_id,
        budget_id=expense.budget_id,
        user_id=expense.user_id,
        user_full_name=full_name,
        amount=expense.amount,
        category=expense.category,
        description=expense.description,
        payment_source=expense.payment_source,
        expense_date=expense.expense_date,
        status=expense.status,
        reversed_by_id=expense.reversed_by_id,
        reversal_reason=expense.reversal_reason,
        reversed_at=expense.reversed_at,
        created_at=expense.created_at,
        updated_at=expense.updated_at,
    )


def create_expense(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    amount: Decimal,
    category: str,
    description: str,
    payment_source: str,
    expense_date: date | None,
    idempotency_key: str | None = None,
    ip_address: str | None = None,
) -> ExpenseResponse:
    group, _ = require_group_member(db, group_id, user_id, allow_closed=False)

    if idempotency_key:
        existing = db.scalar(
            select(Expense).where(
                Expense.group_id == group_id,
                Expense.user_id == user_id,
                Expense.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            user_name = db.scalar(select(User.full_name).where(User.id == existing.user_id))
            return _to_response(existing, user_name)

    tz = get_settings().get_rollover_tz()
    local_today = datetime.now(timezone.utc).astimezone(tz).date()
    effective_date = expense_date or local_today
    curr_year, curr_month = get_current_period()

    budget_id: uuid.UUID | None = None
    before_state: dict = {}
    after_state: dict = {"amount": str(amount), "payment_source": payment_source}

    if payment_source == "monthly_budget":
        if (effective_date.year, effective_date.month) != (curr_year, curr_month):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Budget expenses must be dated within the current open month.",
            )

        ensure_monthly_budget_exists(db, group_id=group.id, year=curr_year, month=curr_month)
        budget = db.scalar(
            select(MonthlyBudget)
            .where(
                MonthlyBudget.group_id == group.id,
                MonthlyBudget.year == curr_year,
                MonthlyBudget.month == curr_month,
            )
            .with_for_update()
        )
        if budget is None or budget.status != "open":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current monthly budget is locked or closed.",
            )

        remaining = Decimal(budget.remaining_balance)
        if remaining < amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Insufficient monthly budget remaining balance.",
            )

        before_state = {
            "total_expenses": str(budget.total_expenses),
            "remaining_balance": str(budget.remaining_balance),
        }
        budget.total_expenses = Decimal(budget.total_expenses) + amount
        budget.remaining_balance = remaining - amount
        budget_id = budget.id
        after_state.update(
            {
                "total_expenses": str(budget.total_expenses),
                "remaining_balance": str(budget.remaining_balance),
            }
        )

    expense = Expense(
        group_id=group.id,
        budget_id=budget_id,
        user_id=user_id,
        amount=amount,
        category=category,
        description=description,
        payment_source=payment_source,
        expense_date=effective_date,
        status="posted",
        idempotency_key=idempotency_key,
    )
    db.add(expense)
    db.flush()

    if payment_source == "monthly_budget":
        db.add(
            Transaction(
                group_id=group.id,
                user_id=user_id,
                budget_id=budget_id,
                transaction_type="budget_expense",
                amount=amount,
                description=f"[{category}] {description}",
                reference_type="expense",
                reference_id=expense.id,
            )
        )
    else:
        apply_savings_debit(
            db,
            group_id=group.id,
            user_id=user_id,
            amount=amount,
            savings_tx_type="personal_expense",
            ledger_tx_type="savings_expense",
            description=f"[{category}] {description}",
            actor_id=user_id,
            reference_type="expense",
            reference_id=expense.id,
            idempotency_key=f"expense:{expense.id}",
            audit_action=None,
            ip_address=ip_address,
        )

    record_audit_log(
        db,
        action="expense.created",
        entity_type="expense",
        entity_id=expense.id,
        actor_id=user_id,
        group_id=group.id,
        before_state=before_state or None,
        after_state=after_state,
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(expense)

    user_name = db.scalar(select(User.full_name).where(User.id == user_id))
    return _to_response(expense, user_name)


def list_expenses(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    category: str | None = None,
    member_id: uuid.UUID | None = None,
    payment_source: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    year: int | None = None,
    month: int | None = None,
    search: str | None = None,
    mine_only: bool = False,
    limit: int | None = None,
    offset: int = 0,
) -> list[ExpenseResponse]:
    require_group_member(db, group_id, user_id, allow_closed=True)

    stmt = (
        select(Expense, User.full_name)
        .join(User, User.id == Expense.user_id)
        .where(Expense.group_id == group_id)
    )
    if mine_only:
        stmt = stmt.where(Expense.user_id == user_id)
    elif member_id is not None:
        stmt = stmt.where(Expense.user_id == member_id)

    if category:
        stmt = stmt.where(Expense.category.ilike(category.strip()))
    if payment_source:
        stmt = stmt.where(Expense.payment_source == payment_source)
    if start_date is not None:
        stmt = stmt.where(Expense.expense_date >= start_date)
    if end_date is not None:
        stmt = stmt.where(Expense.expense_date <= end_date)
    if year is not None and month is not None:
        last_day = calendar.monthrange(year, month)[1]
        stmt = stmt.where(
            Expense.expense_date >= date(year, month, 1),
            Expense.expense_date <= date(year, month, last_day),
        )
    elif year is not None:
        stmt = stmt.where(
            Expense.expense_date >= date(year, 1, 1),
            Expense.expense_date <= date(year, 12, 31),
        )
    if search and search.strip():
        escaped = search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        stmt = stmt.where(Expense.description.ilike(f"%{escaped}%", escape="\\"))

    stmt = stmt.order_by(Expense.expense_date.desc(), Expense.created_at.desc())
    if limit is not None:
        stmt = stmt.limit(limit).offset(offset)
    rows = db.execute(stmt).all()
    return [_to_response(expense, full_name) for expense, full_name in rows]


def get_expense_detail(
    db: Session,
    *,
    group_id: uuid.UUID,
    expense_id: uuid.UUID,
    user_id: uuid.UUID,
) -> ExpenseResponse:
    require_group_member(db, group_id, user_id, allow_closed=True)
    row = db.execute(
        select(Expense, User.full_name)
        .join(User, User.id == Expense.user_id)
        .where(Expense.id == expense_id, Expense.group_id == group_id)
    ).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found.",
        )
    expense, full_name = row
    return _to_response(expense, full_name)


def reverse_expense(
    db: Session,
    *,
    group_id: uuid.UUID,
    expense_id: uuid.UUID,
    actor_id: uuid.UUID,
    reason: str,
    ip_address: str | None = None,
) -> ExpenseResponse:
    _, actor_membership = require_group_member(db, group_id, actor_id, allow_closed=False)

    expense = db.scalar(
        select(Expense)
        .where(Expense.id == expense_id, Expense.group_id == group_id)
        .with_for_update()
    )
    if expense is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found.",
        )

    if expense.user_id != actor_id and actor_membership.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the expense creator or group owner can reverse an expense.",
        )

    if expense.status != "posted":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Expense has already been reversed.",
        )

    now = datetime.now(timezone.utc)
    before_state = {
        "status": expense.status,
        "amount": str(expense.amount),
        "payment_source": expense.payment_source,
    }

    if expense.payment_source == "monthly_budget":
        budget = db.scalar(
            select(MonthlyBudget)
            .where(MonthlyBudget.id == expense.budget_id)
            .with_for_update()
        )
        if budget is None or budget.status != "open":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot reverse an expense from a locked or rolled-over monthly budget.",
            )
        budget.total_expenses = Decimal(budget.total_expenses) - Decimal(expense.amount)
        budget.remaining_balance = Decimal(budget.remaining_balance) + Decimal(expense.amount)

        db.add(
            Transaction(
                group_id=group_id,
                user_id=expense.user_id,
                budget_id=budget.id,
                transaction_type="budget_expense_reversal",
                amount=expense.amount,
                description=f"Reversal: {reason} ({expense.description})",
                reference_type="expense",
                reference_id=expense.id,
            )
        )
    else:
        apply_savings_credit(
            db,
            group_id=group_id,
            user_id=expense.user_id,
            amount=Decimal(expense.amount),
            savings_tx_type="personal_expense_reversal",
            ledger_tx_type="savings_expense_reversal",
            description=f"Reversal: {reason} ({expense.description})",
            actor_id=actor_id,
            reference_type="expense",
            reference_id=expense.id,
            idempotency_key=f"expense_reversal:{expense.id}",
            audit_action=None,
            ip_address=ip_address,
        )

    expense.status = "reversed"
    expense.reversed_by_id = actor_id
    expense.reversal_reason = reason
    expense.reversed_at = now

    record_audit_log(
        db,
        action="expense.reversed",
        entity_type="expense",
        entity_id=expense.id,
        actor_id=actor_id,
        group_id=group_id,
        before_state=before_state,
        after_state={
            "status": "reversed",
            "reversal_reason": reason,
            "reversed_by_id": str(actor_id),
        },
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(expense)

    user_name = db.scalar(select(User.full_name).where(User.id == expense.user_id))
    return _to_response(expense, user_name)
