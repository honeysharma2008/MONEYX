"""Monthly budget, contributions, dashboard, and monthly reporting service."""

from __future__ import annotations

import calendar
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from config import get_settings
from models.contribution import Contribution
from models.expense import Expense
from models.group_member import GroupMember
from models.monthly_budget import MonthlyBudget, MonthlyRollover
from models.transaction import Transaction
from models.user import User
from schemas.budget import (
    CategorySpendingItem,
    DashboardResponse,
    MemberContributionSummary,
    MemberSpendingItem,
    MonthlyBudgetResponse,
    MonthlyReportResponse,
    RolloverRecordResponse,
)
from schemas.contribution import ContributionResponse
from schemas.expense import ExpenseResponse
from schemas.group import GroupMemberResponse
from security.permissions import require_group_member
from services import get_current_period, record_audit_log
from services.rollover_service import ensure_monthly_budget_exists
from services.savings_service import build_group_savings_overview


def _member_contributions_by_budget(
    db: Session, *, budget_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[MemberContributionSummary]]:
    if not budget_ids:
        return {}

    rows = db.execute(
        select(
            Contribution.budget_id,
            User.id,
            User.full_name,
            func.sum(Contribution.amount),
        )
        .join(User, User.id == Contribution.user_id)
        .where(Contribution.budget_id.in_(budget_ids))
        .group_by(Contribution.budget_id, User.id, User.full_name)
        .order_by(
            Contribution.budget_id,
            func.sum(Contribution.amount).desc(),
            User.full_name.asc(),
        )
    )

    summaries = {budget_id: [] for budget_id in budget_ids}
    for budget_id, user_id, full_name, total in rows:
        summaries[budget_id].append(
            MemberContributionSummary(
                user_id=user_id,
                full_name=full_name,
                total_contributed=Decimal(total).quantize(Decimal("0.01")),
            )
        )
    return summaries


def _to_monthly_budget_response(
    budget: MonthlyBudget,
    member_contributions: list[MemberContributionSummary],
) -> MonthlyBudgetResponse:
    return MonthlyBudgetResponse(
        id=budget.id,
        group_id=budget.group_id,
        year=budget.year,
        month=budget.month,
        total_contributions=budget.total_contributions,
        total_expenses=budget.total_expenses,
        total_settled_exit=budget.total_settled_exit,
        remaining_balance=budget.remaining_balance,
        status=budget.status,
        rollover_processed_at=budget.rollover_processed_at,
        created_at=budget.created_at,
        updated_at=budget.updated_at,
        member_contributions=member_contributions,
    )


def _to_contribution_response(db: Session, contribution: Contribution) -> ContributionResponse:
    user_name = db.scalar(select(User.full_name).where(User.id == contribution.user_id))
    return ContributionResponse(
        id=contribution.id,
        group_id=contribution.group_id,
        budget_id=contribution.budget_id,
        user_id=contribution.user_id,
        user_full_name=user_name,
        amount=contribution.amount,
        note=contribution.note,
        settled_on_exit=contribution.settled_on_exit,
        contributed_at=contribution.contributed_at,
        created_at=contribution.created_at,
    )


def get_current_budget(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
) -> MonthlyBudgetResponse:
    group, _ = require_group_member(db, group_id, user_id, allow_closed=True)
    year, month = get_current_period()
    budget = ensure_monthly_budget_exists(db, group_id=group.id, year=year, month=month)
    db.commit()
    db.refresh(budget)

    member_contributions = _member_contributions_by_budget(db, budget_ids=[budget.id])
    return _to_monthly_budget_response(
        budget,
        member_contributions[budget.id],
    )


def get_budget_history(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
) -> list[MonthlyBudgetResponse]:
    require_group_member(db, group_id, user_id, allow_closed=True)
    budgets = list(
        db.scalars(
            select(MonthlyBudget)
            .where(MonthlyBudget.group_id == group_id)
            .order_by(MonthlyBudget.year.desc(), MonthlyBudget.month.desc())
        ).all()
    )
    member_contributions = _member_contributions_by_budget(
        db, budget_ids=[budget.id for budget in budgets]
    )
    return [
        _to_monthly_budget_response(budget, member_contributions[budget.id])
        for budget in budgets
    ]


def add_contribution(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    amount: Decimal,
    note: str | None,
    contribution_date: date | None = None,
    idempotency_key: str | None = None,
    ip_address: str | None = None,
) -> ContributionResponse:
    group, _ = require_group_member(db, group_id, user_id, allow_closed=False)

    if idempotency_key:
        existing = db.scalar(
            select(Contribution).where(
                Contribution.group_id == group_id,
                Contribution.user_id == user_id,
                Contribution.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            return _to_contribution_response(db, existing)

    tz = get_settings().get_rollover_tz()
    local_today = datetime.now(timezone.utc).astimezone(tz).date()
    effective_date = contribution_date or local_today
    year, month = get_current_period()
    if effective_date > local_today or (effective_date.year, effective_date.month) != (year, month):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Contributions must be dated within the current open month and not in the future.",
        )

    ensure_monthly_budget_exists(db, group_id=group.id, year=year, month=month)

    budget = db.scalar(
        select(MonthlyBudget)
        .where(
            MonthlyBudget.group_id == group.id,
            MonthlyBudget.year == year,
            MonthlyBudget.month == month,
        )
        .with_for_update()
    )
    if budget is None or budget.status != "open":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current monthly budget is not open for contributions.",
        )

    if idempotency_key:
        existing = db.scalar(
            select(Contribution).where(
                Contribution.group_id == group_id,
                Contribution.user_id == user_id,
                Contribution.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            return _to_contribution_response(db, existing)

    now = datetime.combine(effective_date, datetime.now(tz).timetz()).astimezone(timezone.utc)
    before_budget = {
        "total_contributions": str(budget.total_contributions),
        "remaining_balance": str(budget.remaining_balance),
    }

    budget.total_contributions = Decimal(budget.total_contributions) + amount
    budget.remaining_balance = Decimal(budget.remaining_balance) + amount

    contribution = Contribution(
        group_id=group.id,
        budget_id=budget.id,
        user_id=user_id,
        amount=amount,
        note=note,
        idempotency_key=idempotency_key,
        contributed_at=now,
    )
    db.add(contribution)
    db.flush()

    db.add(
        Transaction(
            group_id=group.id,
            user_id=user_id,
            budget_id=budget.id,
            transaction_type="contribution",
            amount=amount,
            description=note or f"Monthly contribution for {year:04d}-{month:02d}",
            reference_type="contribution",
            reference_id=contribution.id,
        )
    )
    record_audit_log(
        db,
        action="contribution.created",
        entity_type="contribution",
        entity_id=contribution.id,
        actor_id=user_id,
        group_id=group.id,
        before_state=before_budget,
        after_state={
            "amount": str(amount),
            "total_contributions": str(budget.total_contributions),
            "remaining_balance": str(budget.remaining_balance),
        },
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(contribution)

    return _to_contribution_response(db, contribution)


def list_contributions(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    year: int | None = None,
    month: int | None = None,
) -> list[ContributionResponse]:
    require_group_member(db, group_id, user_id, allow_closed=True)
    stmt = (
        select(Contribution, User.full_name)
        .join(User, User.id == Contribution.user_id)
        .join(MonthlyBudget, MonthlyBudget.id == Contribution.budget_id)
        .where(Contribution.group_id == group_id)
    )
    if year is not None:
        stmt = stmt.where(MonthlyBudget.year == year)
    if month is not None:
        stmt = stmt.where(MonthlyBudget.month == month)
    stmt = stmt.order_by(Contribution.contributed_at.desc())

    rows = db.execute(stmt).all()
    return [
        ContributionResponse(
            id=c.id,
            group_id=c.group_id,
            budget_id=c.budget_id,
            user_id=c.user_id,
            user_full_name=full_name,
            amount=c.amount,
            note=c.note,
            settled_on_exit=c.settled_on_exit,
            contributed_at=c.contributed_at,
            created_at=c.created_at,
        )
        for c, full_name in rows
    ]


def _aggregate_spending(
    db: Session,
    *,
    group_id: uuid.UUID,
    period_start: date,
    period_end: date,
) -> tuple[list[CategorySpendingItem], list[MemberSpendingItem]]:
    cat_rows = db.execute(
        select(Expense.category, func.sum(Expense.amount), func.count(Expense.id))
        .where(
            Expense.group_id == group_id,
            Expense.status == "posted",
            Expense.expense_date >= period_start,
            Expense.expense_date <= period_end,
        )
        .group_by(Expense.category)
        .order_by(func.sum(Expense.amount).desc(), Expense.category.asc())
    ).all()
    categories = [
        CategorySpendingItem(
            category=cat,
            total_amount=Decimal(total).quantize(Decimal("0.01")),
            expense_count=int(cnt),
        )
        for cat, total, cnt in cat_rows
    ]

    member_rows = db.execute(
        select(
            User.id,
            User.full_name,
            Expense.payment_source,
            func.sum(Expense.amount),
            func.count(Expense.id),
        )
        .join(User, User.id == Expense.user_id)
        .where(
            Expense.group_id == group_id,
            Expense.status == "posted",
            Expense.expense_date >= period_start,
            Expense.expense_date <= period_end,
        )
        .group_by(User.id, User.full_name, Expense.payment_source)
    ).all()

    by_user: dict[uuid.UUID, dict] = {}
    for uid, full_name, source, total, cnt in member_rows:
        entry = by_user.setdefault(
            uid,
            {
                "user_id": uid,
                "full_name": full_name,
                "budget_spent": Decimal("0.00"),
                "savings_spent": Decimal("0.00"),
                "expense_count": 0,
            },
        )
        amt = Decimal(total).quantize(Decimal("0.01"))
        if source == "monthly_budget":
            entry["budget_spent"] += amt
        else:
            entry["savings_spent"] += amt
        entry["expense_count"] += int(cnt)

    member_stats = [
        MemberSpendingItem(
            user_id=item["user_id"],
            full_name=item["full_name"],
            budget_spent=item["budget_spent"],
            savings_spent=item["savings_spent"],
            total_spent=item["budget_spent"] + item["savings_spent"],
            expense_count=item["expense_count"],
        )
        for item in sorted(by_user.values(), key=lambda x: x["full_name"])
    ]
    return categories, member_stats


def build_dashboard(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
) -> DashboardResponse:
    group, _ = require_group_member(db, group_id, user_id, allow_closed=True)
    year, month = get_current_period()
    budget = ensure_monthly_budget_exists(db, group_id=group.id, year=year, month=month)
    db.commit()
    db.refresh(budget)

    member_rows = db.execute(
        select(GroupMember, User)
        .join(User, User.id == GroupMember.user_id)
        .where(GroupMember.group_id == group.id, GroupMember.status == "active")
        .order_by(GroupMember.joined_at.asc())
    ).all()
    members = [
        GroupMemberResponse(
            user_id=u.id,
            full_name=u.full_name,
            email=u.email,
            role=gm.role,
            status=gm.status,
            joined_at=gm.joined_at,
            left_at=gm.left_at,
        )
        for gm, u in member_rows
    ]

    contribs = _member_contributions_by_budget(db, budget_ids=[budget.id])[budget.id]
    savings_overview = build_group_savings_overview(db, group=group)

    recent_rows = db.execute(
        select(Expense, User.full_name)
        .join(User, User.id == Expense.user_id)
        .where(Expense.group_id == group.id)
        .order_by(Expense.expense_date.desc(), Expense.created_at.desc())
        .limit(10)
    ).all()
    recent_expenses = [
        ExpenseResponse(
            id=e.id,
            group_id=e.group_id,
            budget_id=e.budget_id,
            user_id=e.user_id,
            user_full_name=full_name,
            amount=e.amount,
            category=e.category,
            description=e.description,
            payment_source=e.payment_source,
            expense_date=e.expense_date,
            status=e.status,
            reversed_by_id=e.reversed_by_id,
            reversal_reason=e.reversal_reason,
            reversed_at=e.reversed_at,
            created_at=e.created_at,
            updated_at=e.updated_at,
        )
        for e, full_name in recent_rows
    ]

    last_day = calendar.monthrange(year, month)[1]
    period_start = date(year, month, 1)
    period_end = date(year, month, last_day)
    category_spending, individual_spending = _aggregate_spending(
        db, group_id=group.id, period_start=period_start, period_end=period_end
    )

    return DashboardResponse(
        group_id=group.id,
        group_name=group.name,
        currency=group.currency,
        group_status=group.status,
        year=year,
        month=month,
        members=members,
        individual_contributions=contribs,
        total_monthly_budget=budget.total_contributions,
        total_monthly_expenses=budget.total_expenses,
        total_settled_exit=budget.total_settled_exit,
        remaining_monthly_budget=budget.remaining_balance,
        total_group_savings=savings_overview.total_group_savings,
        individual_savings_breakdown=savings_overview.members,
        recent_expenses=recent_expenses,
        category_spending=category_spending,
        individual_spending_stats=individual_spending,
    )


def build_monthly_report(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    year: int | None = None,
    month: int | None = None,
) -> MonthlyReportResponse:
    group, _ = require_group_member(db, group_id, user_id, allow_closed=True)
    if year is None or month is None:
        curr_year, curr_month = get_current_period()
        year = year or curr_year
        month = month or curr_month

    budget = db.scalar(
        select(MonthlyBudget).where(
            MonthlyBudget.group_id == group.id,
            MonthlyBudget.year == year,
            MonthlyBudget.month == month,
        )
    )
    if budget is None:
        curr_year, curr_month = get_current_period()
        if (year, month) == (curr_year, curr_month):
            budget = ensure_monthly_budget_exists(db, group_id=group.id, year=year, month=month)
            db.commit()
            db.refresh(budget)
        else:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No monthly budget record found for the specified period.",
            )

    last_day = calendar.monthrange(year, month)[1]
    period_start = date(year, month, 1)
    period_end = date(year, month, last_day)

    contribs = _member_contributions_by_budget(db, budget_ids=[budget.id])[budget.id]
    category_spending, individual_spending = _aggregate_spending(
        db, group_id=group.id, period_start=period_start, period_end=period_end
    )

    rollover = db.scalar(
        select(MonthlyRollover).where(MonthlyRollover.budget_id == budget.id)
    )
    rollover_resp = (
        RolloverRecordResponse.model_validate(rollover) if rollover is not None else None
    )

    return MonthlyReportResponse(
        group_id=group.id,
        group_name=group.name,
        currency=group.currency,
        year=year,
        month=month,
        budget_status=budget.status,
        total_contributions=budget.total_contributions,
        total_expenses=budget.total_expenses,
        total_settled_exit=budget.total_settled_exit,
        remaining_balance=budget.remaining_balance,
        individual_contributions=contribs,
        category_spending=category_spending,
        individual_spending_stats=individual_spending,
        rollover=rollover_resp,
        period_start=period_start,
        period_end=period_end,
    )
