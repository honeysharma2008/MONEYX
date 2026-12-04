"""Proportional leftover allocation and idempotent monthly budget rollover service."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from decimal import ROUND_DOWN, Decimal

from config import get_settings
from models.contribution import Contribution
from models.group import Group
from models.monthly_budget import MonthlyBudget, MonthlyRollover
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from services import record_audit_log
from services.savings_service import apply_savings_credit

logger = logging.getLogger(__name__)


def previous_month(year: int, month: int) -> tuple[int, int]:
    if month == 1:
        return year - 1, 12
    return year, month - 1


def next_month(year: int, month: int) -> tuple[int, int]:
    if month == 12:
        return year + 1, 1
    return year, month + 1


def calculate_proportional_allocations(
    remaining_amount: Decimal,
    member_contributions: dict[uuid.UUID, Decimal],
) -> dict[uuid.UUID, Decimal]:
    """
    Distribute remaining_amount proportionally to member_contributions using exact Decimal math
    and the Largest Remainder Method so sum(allocations) == remaining_amount.
    """
    remaining = remaining_amount.quantize(Decimal("0.01"))
    if remaining <= Decimal("0.00") or not member_contributions:
        return {uid: Decimal("0.00") for uid in member_contributions}

    positive_contribs = {
        uid: Decimal(amt).quantize(Decimal("0.01"))
        for uid, amt in member_contributions.items()
        if Decimal(amt) > Decimal("0.00")
    }
    total_contrib = sum(positive_contribs.values(), Decimal("0.00"))
    if total_contrib <= Decimal("0.00"):
        return {uid: Decimal("0.00") for uid in member_contributions}

    allocations: dict[uuid.UUID, Decimal] = {}
    remainders: list[tuple[Decimal, Decimal, str, uuid.UUID]] = []

    for uid, contrib in positive_contribs.items():
        exact_share = (remaining * contrib) / total_contrib
        floored = exact_share.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
        allocations[uid] = floored
        remainders.append((exact_share - floored, contrib, str(uid), uid))

    allocated_sum = sum(allocations.values(), Decimal("0.00"))
    shortfall_cents = int(((remaining - allocated_sum) * 100).to_integral_value())

    # Deterministic largest-remainder ordering: highest remainder, then highest contribution, then UUID.
    remainders.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    for idx in range(shortfall_cents):
        uid = remainders[idx][3]
        allocations[uid] += Decimal("0.01")

    for uid in member_contributions:
        allocations.setdefault(uid, Decimal("0.00"))

    assert sum(allocations.values(), Decimal("0.00")) == remaining
    return allocations


def get_unsettled_member_contributions(
    db: Session, *, budget_id: uuid.UUID
) -> dict[uuid.UUID, Decimal]:
    rows = db.execute(
        select(Contribution.user_id, func.sum(Contribution.amount))
        .where(
            Contribution.budget_id == budget_id,
            Contribution.settled_on_exit.is_(False),
        )
        .group_by(Contribution.user_id)
    ).all()
    return {uid: Decimal(total).quantize(Decimal("0.01")) for uid, total in rows}


def ensure_monthly_budget_exists(
    db: Session,
    *,
    group_id: uuid.UUID,
    year: int,
    month: int,
) -> MonthlyBudget:
    existing = db.scalar(
        select(MonthlyBudget).where(
            MonthlyBudget.group_id == group_id,
            MonthlyBudget.year == year,
            MonthlyBudget.month == month,
        )
    )
    if existing is not None:
        return existing

    try:
        with db.begin_nested():
            budget = MonthlyBudget(
                group_id=group_id,
                year=year,
                month=month,
                total_contributions=Decimal("0.00"),
                total_expenses=Decimal("0.00"),
                total_settled_exit=Decimal("0.00"),
                remaining_balance=Decimal("0.00"),
                status="open",
            )
            db.add(budget)
            db.flush()
            return budget
    except IntegrityError:
        budget = db.scalar(
            select(MonthlyBudget).where(
                MonthlyBudget.group_id == group_id,
                MonthlyBudget.year == year,
                MonthlyBudget.month == month,
            )
        )
        if budget is None:
            raise
        return budget


def rollover_single_budget(
    db: Session,
    *,
    budget_id: uuid.UUID,
    actor_type: str = "system",
    actor_id: uuid.UUID | None = None,
    skip_locked: bool = False,
) -> MonthlyRollover | None:
    """Atomically lock and roll over one eligible MonthlyBudget into member savings."""
    stmt = select(MonthlyBudget).where(MonthlyBudget.id == budget_id)
    if skip_locked:
        stmt = stmt.with_for_update(skip_locked=True)
    else:
        stmt = stmt.with_for_update()

    budget = db.scalar(stmt)
    if budget is None:
        return None

    if budget.status in {"rolled_over", "closed"}:
        return db.scalar(
            select(MonthlyRollover).where(MonthlyRollover.budget_id == budget.id)
        )

    existing_rollover = db.scalar(
        select(MonthlyRollover).where(MonthlyRollover.budget_id == budget.id)
    )
    if existing_rollover is not None:
        budget.status = "rolled_over"
        budget.rollover_processed_at = existing_rollover.processed_at
        return existing_rollover

    group = db.scalar(select(Group).where(Group.id == budget.group_id).with_for_update())
    if group is None or group.status != "active":
        return None

    # Lock budget against any concurrent expenses or contributions.
    budget.status = "locked"
    db.flush()

    remaining = Decimal(budget.remaining_balance).quantize(Decimal("0.01"))
    member_contribs = get_unsettled_member_contributions(db, budget_id=budget.id)
    allocations = calculate_proportional_allocations(remaining, member_contribs)

    now = datetime.now(UTC)
    period_label = f"{budget.year:04d}-{budget.month:02d}"

    for member_id, alloc_amount in allocations.items():
        if alloc_amount <= Decimal("0.00"):
            continue
        apply_savings_credit(
            db,
            group_id=group.id,
            user_id=member_id,
            amount=alloc_amount,
            savings_tx_type="monthly_rollover",
            ledger_tx_type="rollover_transfer",
            description=f"Monthly budget leftover rollover for {period_label}",
            actor_id=actor_id,
            actor_type=actor_type,
            reference_type="monthly_budget",
            reference_id=budget.id,
            idempotency_key=f"rollover:{budget.id}:{member_id}",
            audit_action="savings.rollover_credit",
        )

    summary_data = {
        "year": budget.year,
        "month": budget.month,
        "total_contributions": str(budget.total_contributions),
        "total_expenses": str(budget.total_expenses),
        "total_settled_exit": str(budget.total_settled_exit),
        "distributed_amount": str(remaining),
        "allocations": {str(uid): str(amt) for uid, amt in allocations.items()},
    }

    rollover = MonthlyRollover(
        group_id=group.id,
        budget_id=budget.id,
        year=budget.year,
        month=budget.month,
        total_contributions=budget.total_contributions,
        total_expenses=budget.total_expenses,
        distributed_amount=remaining,
        summary_data=summary_data,
        status="completed",
        processed_at=now,
    )
    db.add(rollover)
    db.flush()

    budget.status = "rolled_over"
    budget.rollover_processed_at = now

    ny, nm = next_month(budget.year, budget.month)
    ensure_monthly_budget_exists(db, group_id=group.id, year=ny, month=nm)

    record_audit_log(
        db,
        action="budget.monthly_rollover",
        entity_type="monthly_budget",
        entity_id=budget.id,
        actor_id=actor_id,
        actor_type=actor_type,
        group_id=group.id,
        before_state={"status": "open", "remaining_balance": str(remaining)},
        after_state=summary_data,
    )
    return rollover


def run_monthly_rollover_job(
    session_factory: sessionmaker[Session],
    *,
    now: datetime | None = None,
) -> list[uuid.UUID]:
    """
    Process all eligible previous-month budgets atomically and idempotently.
    Safe under concurrent scheduler workers via row-level SKIP LOCKED + DB unique constraints.
    """
    settings = get_settings()
    tz = settings.get_rollover_tz()
    local_now = (now or datetime.now(UTC)).astimezone(tz)
    curr_year, curr_month = local_now.year, local_now.month

    with session_factory() as db:
        candidate_ids = list(
            db.scalars(
                select(MonthlyBudget.id)
                .join(Group, Group.id == MonthlyBudget.group_id)
                .where(
                    Group.status == "active",
                    MonthlyBudget.status.in_(["open", "locked"]),
                    or_(
                        MonthlyBudget.year < curr_year,
                        (MonthlyBudget.year == curr_year) & (MonthlyBudget.month < curr_month),
                    ),
                )
                .order_by(MonthlyBudget.year.asc(), MonthlyBudget.month.asc())
            ).all()
        )

    processed_ids: list[uuid.UUID] = []
    for budget_id in candidate_ids:
        with session_factory() as db:
            try:
                rollover = rollover_single_budget(
                    db,
                    budget_id=budget_id,
                    actor_type="system",
                    skip_locked=True,
                )
                db.commit()
                if rollover is not None:
                    processed_ids.append(rollover.id)
            except Exception:
                db.rollback()
                logger.exception("Failed monthly rollover for budget_id=%s", budget_id)

    return processed_ids
