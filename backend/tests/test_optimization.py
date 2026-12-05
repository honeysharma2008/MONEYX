"""Query and payload optimizations must preserve financial history results."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from models.contribution import Contribution
from models.expense import Expense
from models.group import Group
from models.group_member import GroupMember
from models.monthly_budget import MonthlyBudget
from models.savings import SavingsAccount, SavingsTransaction
from models.user import User
from services import get_current_period
from services.budget_service import build_dashboard, get_budget_history
from services.expense_service import list_expenses
from services.savings_service import list_savings_transactions
from sqlalchemy import event
from sqlalchemy.orm import Session


def _create_group(db: Session, member_names: tuple[str, ...]) -> tuple[Group, list[User]]:
    users = [
        User(
            full_name=name,
            email=f"{uuid.uuid4().hex}@moneyx.test",
            password_hash="unused-test-hash",
            email_verified=True,
        )
        for name in member_names
    ]
    db.add_all(users)
    db.flush()
    group = Group(name="Optimization test group", owner_id=users[0].id, status="active")
    db.add(group)
    db.flush()
    db.add_all(
        [
            GroupMember(
                group_id=group.id,
                user_id=user.id,
                role="owner" if index == 0 else "member",
                status="active",
            )
            for index, user in enumerate(users)
        ]
    )
    db.flush()
    return group, users


def test_budget_history_batches_member_contributions(db_session: Session) -> None:
    group, users = _create_group(db_session, ("Owner", "Member"))
    january = MonthlyBudget(
        group_id=group.id,
        year=2026,
        month=1,
        total_contributions=Decimal("150.00"),
        total_expenses=Decimal("0.00"),
        total_settled_exit=Decimal("0.00"),
        remaining_balance=Decimal("150.00"),
        status="closed",
    )
    february = MonthlyBudget(
        group_id=group.id,
        year=2026,
        month=2,
        total_contributions=Decimal("100.00"),
        total_expenses=Decimal("0.00"),
        total_settled_exit=Decimal("0.00"),
        remaining_balance=Decimal("100.00"),
        status="open",
    )
    db_session.add_all([january, february])
    db_session.flush()
    db_session.add_all(
        [
            Contribution(
                group_id=group.id,
                budget_id=january.id,
                user_id=users[0].id,
                amount=Decimal("100.00"),
            ),
            Contribution(
                group_id=group.id,
                budget_id=january.id,
                user_id=users[1].id,
                amount=Decimal("50.00"),
            ),
            Contribution(
                group_id=group.id,
                budget_id=february.id,
                user_id=users[0].id,
                amount=Decimal("25.00"),
            ),
            Contribution(
                group_id=group.id,
                budget_id=february.id,
                user_id=users[1].id,
                amount=Decimal("75.00"),
            ),
        ]
    )
    db_session.commit()

    query_count = 0

    def count_selects(_conn, _cursor, statement, _parameters, _context, _executemany):
        nonlocal query_count
        if statement.lstrip().upper().startswith("SELECT"):
            query_count += 1

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", count_selects)
    try:
        history = get_budget_history(db_session, group_id=group.id, user_id=users[0].id)
    finally:
        event.remove(engine, "before_cursor_execute", count_selects)

    assert query_count == 3
    assert [(budget.year, budget.month) for budget in history] == [(2026, 2), (2026, 1)]
    assert [
        (member.full_name, member.total_contributed)
        for member in history[0].member_contributions
    ] == [("Member", Decimal("75.00")), ("Owner", Decimal("25.00"))]
    assert history[1].id == january.id


def test_dashboard_recent_expenses_match_history_order(db_session: Session) -> None:
    now = datetime.now(UTC)
    group, users = _create_group(db_session, ("Owner",))
    year, month = get_current_period(now)
    db_session.add(
        MonthlyBudget(
            group_id=group.id,
            year=year,
            month=month,
            total_contributions=Decimal("0.00"),
            total_expenses=Decimal("0.00"),
            total_settled_exit=Decimal("0.00"),
            remaining_balance=Decimal("0.00"),
            status="open",
        )
    )
    db_session.flush()
    for index in range(12):
        db_session.add(
            Expense(
                group_id=group.id,
                user_id=users[0].id,
                amount=Decimal("10.00"),
                category="Other",
                description=f"Personal history item {index}",
                payment_source="personal_savings",
                expense_date=now.date() - timedelta(days=index),
                status="posted",
                created_at=now - timedelta(days=11 - index),
            )
        )
    db_session.commit()

    dashboard = build_dashboard(db_session, group_id=group.id, user_id=users[0].id)
    expense_history = list_expenses(db_session, group_id=group.id, user_id=users[0].id)

    assert len(dashboard.recent_expenses) == 10
    assert [expense.id for expense in dashboard.recent_expenses] == [
        expense.id for expense in expense_history[:10]
    ]


def test_transaction_history_pagination_preserves_unbounded_defaults(db_session: Session) -> None:
    group, users = _create_group(db_session, ("Owner",))
    account = SavingsAccount(
        group_id=group.id,
        user_id=users[0].id,
        balance=Decimal("60.00"),
    )
    db_session.add(account)
    db_session.flush()
    now = datetime.now(UTC)
    for index in range(3):
        db_session.add(
            Expense(
                group_id=group.id,
                user_id=users[0].id,
                amount=Decimal("10.00"),
                category="Other",
                description=f"Expense {index}",
                payment_source="personal_savings",
                expense_date=now.date() - timedelta(days=index),
                status="posted",
                created_at=now - timedelta(days=index),
            )
        )
        db_session.add(
            SavingsTransaction(
                savings_account_id=account.id,
                group_id=group.id,
                user_id=users[0].id,
                transaction_type="deposit",
                direction="credit",
                amount=Decimal("10.00"),
                balance_after=Decimal("10.00") * (index + 1),
                description=f"Deposit {index}",
                created_at=now - timedelta(days=index),
            )
        )
    db_session.commit()

    all_expenses = list_expenses(db_session, group_id=group.id, user_id=users[0].id)
    expense_page = list_expenses(
        db_session, group_id=group.id, user_id=users[0].id, limit=2, offset=1
    )
    all_savings = list_savings_transactions(
        db_session, group_id=group.id, user_id=users[0].id
    )
    savings_page = list_savings_transactions(
        db_session, group_id=group.id, user_id=users[0].id, limit=2, offset=1
    )

    assert len(all_expenses) == len(all_savings) == 3
    assert [item.id for item in expense_page] == [item.id for item in all_expenses[1:]]
    assert [item.id for item in savings_page] == [item.id for item in all_savings[1:]]
