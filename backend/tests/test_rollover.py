"""Monthly rollover, proportional rounding, idempotency, concurrency, rollback, and boundary tests."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from database import get_session_factory
from models.contribution import Contribution
from models.group import Group
from models.group_member import GroupMember
from models.monthly_budget import MonthlyBudget, MonthlyRollover
from models.savings import SavingsAccount
from models.user import User
from security.password import hash_password
from services.rollover_service import (
    calculate_proportional_allocations,
    rollover_single_budget,
    run_monthly_rollover_job,
)
from sqlalchemy import select
from sqlalchemy.orm import Session


def _seed_group_with_users(
    db: Session,
    *,
    year: int,
    month: int,
    contribs: list[tuple[str, Decimal]],
    expenses: Decimal,
) -> tuple[Group, MonthlyBudget, list[User]]:
    users: list[User] = []
    owner = User(
        full_name="User 0",
        email=f"roll_0_{uuid.uuid4().hex[:6]}@example.com",
        password_hash=hash_password("StrongPass!123"),
        email_verified=True,
    )
    db.add(owner)
    db.flush()
    users.append(owner)

    group = Group(
        name="Rollover Group",
        currency="INR",
        owner_id=owner.id,
        status="active",
    )
    db.add(group)
    db.flush()

    db.add(GroupMember(group_id=group.id, user_id=owner.id, role="owner", status="active"))
    db.add(SavingsAccount(group_id=group.id, user_id=owner.id, balance=Decimal("0.00")))

    for idx in range(1, len(contribs)):
        u = User(
            full_name=f"User {idx}",
            email=f"roll_{idx}_{uuid.uuid4().hex[:6]}@example.com",
            password_hash=hash_password("StrongPass!123"),
            email_verified=True,
        )
        db.add(u)
        db.flush()
        db.add(GroupMember(group_id=group.id, user_id=u.id, role="member", status="active"))
        db.add(SavingsAccount(group_id=group.id, user_id=u.id, balance=Decimal("0.00")))
        users.append(u)

    total_contrib = sum((amt for _, amt in contribs), Decimal("0.00"))
    remaining = total_contrib - expenses
    budget = MonthlyBudget(
        group_id=group.id,
        year=year,
        month=month,
        total_contributions=total_contrib,
        total_expenses=expenses,
        total_settled_exit=Decimal("0.00"),
        remaining_balance=remaining,
        status="open",
    )
    db.add(budget)
    db.flush()

    for idx, (_, amt) in enumerate(contribs):
        if amt > Decimal("0.00"):
            db.add(
                Contribution(
                    group_id=group.id,
                    budget_id=budget.id,
                    user_id=users[idx].id,
                    amount=amt,
                )
            )
    db.commit()
    return group, budget, users


def test_exact_proportional_rounding() -> None:
    u1, u2, u3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    alloc = calculate_proportional_allocations(
        Decimal("100.00"),
        {u1: Decimal("1000.00"), u2: Decimal("1000.00"), u3: Decimal("1000.00")},
    )
    assert sum(alloc.values()) == Decimal("100.00")
    assert sorted(alloc.values()) == [
        Decimal("33.33"),
        Decimal("33.33"),
        Decimal("33.34"),
    ]


def test_rollover_proportional_distribution_and_idempotency(db_session: Session) -> None:
    group, _, users = _seed_group_with_users(
        db_session,
        year=2026,
        month=11,
        contribs=[("u1", Decimal("1000.00")), ("u2", Decimal("1500.00"))],
        expenses=Decimal("2000.00"),
    )

    session_factory = get_session_factory()
    tick_time = datetime(2026, 12, 1, 0, 5, tzinfo=UTC)
    processed_first = run_monthly_rollover_job(session_factory, now=tick_time)
    assert len(processed_first) == 1

    # Duplicate run must be strictly idempotent.
    processed_second = run_monthly_rollover_job(session_factory, now=tick_time)
    assert processed_second == []

    db_session.expire_all()
    s1 = db_session.scalar(
        select(SavingsAccount).where(
            SavingsAccount.group_id == group.id, SavingsAccount.user_id == users[0].id
        )
    )
    s2 = db_session.scalar(
        select(SavingsAccount).where(
            SavingsAccount.group_id == group.id, SavingsAccount.user_id == users[1].id
        )
    )
    assert s1 is not None
    assert s1.balance == Decimal("200.00")
    assert s2 is not None
    assert s2.balance == Decimal("300.00")

    next_budget = db_session.scalar(
        select(MonthlyBudget).where(
            MonthlyBudget.group_id == group.id,
            MonthlyBudget.year == 2026,
            MonthlyBudget.month == 12,
        )
    )
    assert next_budget is not None
    assert next_budget.status == "open"


def test_concurrent_rollover_execution(db_session: Session) -> None:
    group, _, _users = _seed_group_with_users(
        db_session,
        year=2025,
        month=12,
        contribs=[("u1", Decimal("600.00")), ("u2", Decimal("400.00"))],
        expenses=Decimal("500.00"),
    )

    session_factory = get_session_factory()
    tick_time = datetime(2026, 1, 1, 0, 5, tzinfo=UTC)

    def _run():
        return run_monthly_rollover_job(session_factory, now=tick_time)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: _run(), range(4)))

    total_processed = sum(len(r) for r in results)
    assert total_processed == 1

    db_session.expire_all()
    rollovers = list(
        db_session.scalars(
            select(MonthlyRollover).where(MonthlyRollover.group_id == group.id)
        ).all()
    )
    assert len(rollovers) == 1
    assert rollovers[0].distributed_amount == Decimal("500.00")

    balances = list(
        db_session.scalars(
            select(SavingsAccount.balance).where(SavingsAccount.group_id == group.id)
        ).all()
    )
    assert sorted(balances) == [Decimal("200.00"), Decimal("300.00")]

    # Verify Dec -> Jan year boundary created 2026-01 budget.
    jan_budget = db_session.scalar(
        select(MonthlyBudget).where(
            MonthlyBudget.group_id == group.id,
            MonthlyBudget.year == 2026,
            MonthlyBudget.month == 1,
        )
    )
    assert jan_budget is not None


def test_failed_rollover_rolls_back_atomically(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group, budget, users = _seed_group_with_users(
        db_session,
        year=2024,
        month=2,  # Leap year February
        contribs=[("u1", Decimal("500.00"))],
        expenses=Decimal("100.00"),
    )

    from services import rollover_service

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated mid-rollover crash")

    monkeypatch.setattr(rollover_service, "ensure_monthly_budget_exists", _boom)

    session_factory = get_session_factory()
    with session_factory() as db:
        with pytest.raises(RuntimeError):
            rollover_single_budget(db, budget_id=budget.id)
        db.rollback()

    db_session.expire_all()
    refreshed_budget = db_session.scalar(
        select(MonthlyBudget).where(MonthlyBudget.id == budget.id)
    )
    assert refreshed_budget is not None
    assert refreshed_budget.status == "open"
    s1 = db_session.scalar(
        select(SavingsAccount).where(
            SavingsAccount.group_id == group.id, SavingsAccount.user_id == users[0].id
        )
    )
    assert s1 is not None
    assert s1.balance == Decimal("0.00")


def test_empty_budget_and_zero_remaining_rollover(db_session: Session) -> None:
    _, b_empty, _ = _seed_group_with_users(
        db_session,
        year=2026,
        month=1,
        contribs=[],
        expenses=Decimal("0.00"),
    )
    g_zero, b_zero, users_zero = _seed_group_with_users(
        db_session,
        year=2026,
        month=1,
        contribs=[("u1", Decimal("500.00"))],
        expenses=Decimal("500.00"),
    )

    session_factory = get_session_factory()
    processed = run_monthly_rollover_job(
        session_factory, now=datetime(2026, 2, 1, 0, 5, tzinfo=UTC)
    )
    assert len(processed) == 2

    db_session.expire_all()
    empty_budget = db_session.scalar(
        select(MonthlyBudget).where(MonthlyBudget.id == b_empty.id)
    )
    zero_budget = db_session.scalar(
        select(MonthlyBudget).where(MonthlyBudget.id == b_zero.id)
    )
    assert empty_budget is not None
    assert empty_budget.status == "rolled_over"
    assert zero_budget is not None
    assert zero_budget.status == "rolled_over"
    s_zero = db_session.scalar(
        select(SavingsAccount).where(
            SavingsAccount.group_id == g_zero.id, SavingsAccount.user_id == users_zero[0].id
        )
    )
    assert s_zero is not None
    assert s_zero.balance == Decimal("0.00")
