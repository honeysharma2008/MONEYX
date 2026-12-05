"""Expense creation, validation, concurrency, reversal, filtering, and dashboard tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient

from config import get_settings
from tests.conftest import register_and_verify_user


def _setup_two_member_group(app, sent_emails):
    c1, u1, csrf1 = register_and_verify_user(app, sent_emails, full_name="Alice", email="exp_a@example.com")
    c2, u2, csrf2 = register_and_verify_user(app, sent_emails, full_name="Bob", email="exp_b@example.com")

    group = c1.post("/api/v1/groups", json={"name": "Shared Flat"}, headers={"X-CSRF-Token": csrf1}).json()
    inv = c1.post(
        f"/api/v1/groups/{group['id']}/invitations",
        json={"max_uses": 1},
        headers={"X-CSRF-Token": csrf1},
    ).json()
    c2.post("/api/v1/invitations/join", json={"invite_code": inv["invite_code"]}, headers={"X-CSRF-Token": csrf2})

    c1.post(f"/api/v1/groups/{group['id']}/contributions", json={"amount": "1000.00"}, headers={"X-CSRF-Token": csrf1})
    c2.post(f"/api/v1/groups/{group['id']}/contributions", json={"amount": "1500.00"}, headers={"X-CSRF-Token": csrf2})
    return (c1, u1, csrf1), (c2, u2, csrf2), group


def test_expense_validation_and_insufficient_balance(app, sent_emails):
    (c1, _, csrf1), (c2, _, csrf2), group = _setup_two_member_group(app, sent_emails)

    # Zero and negative amounts rejected.
    assert c1.post(
        f"/api/v1/groups/{group['id']}/expenses",
        json={"amount": "0.00", "category": "Food", "description": "Zero"},
        headers={"X-CSRF-Token": csrf1},
    ).status_code == 422
    assert c1.post(
        f"/api/v1/groups/{group['id']}/expenses",
        json={"amount": "-50.00", "category": "Food", "description": "Negative"},
        headers={"X-CSRF-Token": csrf1},
    ).status_code == 422

    # Missing/blank description rejected.
    assert c1.post(
        f"/api/v1/groups/{group['id']}/expenses",
        json={"amount": "50.00", "category": "Food", "description": "   "},
        headers={"X-CSRF-Token": csrf1},
    ).status_code == 422

    # Insufficient budget rejected (budget is 2500.00).
    assert c2.post(
        f"/api/v1/groups/{group['id']}/expenses",
        json={"amount": "2600.00", "category": "Rent", "description": "Too expensive"},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 400


def test_contribution_updates_shared_dashboard_and_is_idempotent(app, sent_emails):
    (c1, u1, csrf1), (c2, u2, csrf2), group = _setup_two_member_group(app, sent_emails)
    tz = get_settings().get_rollover_tz()
    contribution_date = datetime.now(timezone.utc).astimezone(tz).date()
    request_data = {
        "amount": "500.00",
        "note": "Monthly top-up",
        "contribution_date": contribution_date.isoformat(),
        "idempotency_key": "monthly-top-up-500-001",
        "user_id": u2["id"],
    }

    created = c1.post(
        f"/api/v1/groups/{group['id']}/contributions",
        json=request_data,
        headers={"X-CSRF-Token": csrf1},
    )
    duplicate = c1.post(
        f"/api/v1/groups/{group['id']}/contributions",
        json=request_data,
        headers={"X-CSRF-Token": csrf1},
    )
    assert created.status_code == 201
    assert duplicate.status_code == 201
    assert duplicate.json()["id"] == created.json()["id"]
    assert created.json()["user_id"] == u1["id"]
    assert created.json()["note"] == "Monthly top-up"
    assert (
        datetime.fromisoformat(created.json()["contributed_at"].replace("Z", "+00:00"))
        .astimezone(tz)
        .date()
        == contribution_date
    )

    for client in (c1, c2):
        dashboard = client.get(f"/api/v1/groups/{group['id']}/dashboard").json()
        assert Decimal(dashboard["total_monthly_budget"]) == Decimal("3000.00")
        assert Decimal(dashboard["total_monthly_expenses"]) == Decimal("0.00")
        assert Decimal(dashboard["remaining_monthly_budget"]) == Decimal("3000.00")
        totals = {
            entry["user_id"]: Decimal(entry["total_contributed"])
            for entry in dashboard["individual_contributions"]
        }
        assert totals[u1["id"]] == Decimal("1500.00")
        assert totals[u2["id"]] == Decimal("1500.00")

    assert len(c2.get(f"/api/v1/groups/{group['id']}/contributions").json()) == 3

    expense = c2.post(
        f"/api/v1/groups/{group['id']}/expenses",
        json={
            "amount": "750.00",
            "category": "Utilities",
            "description": "Monthly bill",
            "expense_date": contribution_date.isoformat(),
        },
        headers={"X-CSRF-Token": csrf2},
    )
    assert expense.status_code == 201
    dashboard = c1.get(f"/api/v1/groups/{group['id']}/dashboard").json()
    assert Decimal(dashboard["total_monthly_budget"]) - Decimal(dashboard["total_monthly_expenses"]) == Decimal(
        "2250.00"
    )
    assert Decimal(dashboard["remaining_monthly_budget"]) == Decimal("2250.00")

    assert c1.post(
        f"/api/v1/groups/{group['id']}/contributions",
        json={**request_data, "amount": "1.001", "idempotency_key": "invalid-precision"},
        headers={"X-CSRF-Token": csrf1},
    ).status_code == 422
    assert c1.post(
        f"/api/v1/groups/{group['id']}/contributions",
        json={**request_data, "amount": "-5.00", "idempotency_key": "negative-contribution"},
        headers={"X-CSRF-Token": csrf1},
    ).status_code == 422
    assert c1.post(
        f"/api/v1/groups/{group['id']}/contributions",
        json={
            **request_data,
            "contribution_date": (contribution_date + timedelta(days=1)).isoformat(),
            "idempotency_key": "future-contribution-001",
        },
        headers={"X-CSRF-Token": csrf1},
    ).status_code == 400

    outsider, _, outsider_csrf = register_and_verify_user(
        app, sent_emails, full_name="Outsider", email="exp_outside@example.com"
    )
    assert outsider.get(f"/api/v1/groups/{group['id']}/contributions").status_code == 403
    assert outsider.post(
        f"/api/v1/groups/{group['id']}/contributions",
        json=request_data,
        headers={"X-CSRF-Token": outsider_csrf},
    ).status_code == 403
    assert c2.patch(
        f"/api/v1/groups/{group['id']}/contributions/{created.json()['id']}",
        json={"amount": "5000.00"},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 404
    assert TestClient(app).get(f"/api/v1/groups/{group['id']}/contributions").status_code == 401


def test_expense_visibility_filtering_reversal_and_idempotency(app, sent_emails):
    (c1, _u1, csrf1), (c2, u2, csrf2), group = _setup_two_member_group(app, sent_emails)

    # Idempotent duplicate expense request.
    e1 = c1.post(
        f"/api/v1/groups/{group['id']}/expenses",
        json={
            "amount": "150.00",
            "category": "Food",
            "description": "Bought pizza with friends.",
            "idempotency_key": "pizza-001",
        },
        headers={"X-CSRF-Token": csrf1},
    )
    e1_dup = c1.post(
        f"/api/v1/groups/{group['id']}/expenses",
        json={
            "amount": "150.00",
            "category": "Food",
            "description": "Bought pizza with friends.",
            "idempotency_key": "pizza-001",
        },
        headers={"X-CSRF-Token": csrf1},
    )
    assert e1.status_code == 201
    assert e1_dup.status_code == 201
    assert e1.json()["id"] == e1_dup.json()["id"]

    # Second member adds expense and both can view & filter.
    e2 = c2.post(
        f"/api/v1/groups/{group['id']}/expenses",
        json={"amount": "350.00", "category": "Utilities", "description": "Electricity bill"},
        headers={"X-CSRF-Token": csrf2},
    ).json()

    assert len(c2.get(f"/api/v1/groups/{group['id']}/expenses").json()) == 2
    assert len(c1.get(f"/api/v1/groups/{group['id']}/expenses", params={"category": "food"}).json()) == 1
    assert len(c1.get(f"/api/v1/groups/{group['id']}/expenses", params={"search": "pizza"}).json()) == 1
    assert len(c1.get(f"/api/v1/groups/{group['id']}/expenses", params={"member_id": u2["id"]}).json()) == 1

    # Budget is 2500 - 150 - 350 = 2000.
    budget = c1.get(f"/api/v1/groups/{group['id']}/budgets/current").json()
    assert Decimal(budget["remaining_balance"]) == Decimal("2000.00")

    # Non-owner member c2 cannot reverse c1's expense; creator c1 can reverse.
    assert c2.post(
        f"/api/v1/groups/{group['id']}/expenses/{e1.json()['id']}/reverse",
        json={"reason": "Not mine"},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 403

    rev = c1.post(
        f"/api/v1/groups/{group['id']}/expenses/{e1.json()['id']}/reverse",
        json={"reason": "Entered wrong amount"},
        headers={"X-CSRF-Token": csrf1},
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "reversed"

    # Reversing twice fails.
    assert c1.post(
        f"/api/v1/groups/{group['id']}/expenses/{e1.json()['id']}/reverse",
        json={"reason": "Double reverse"},
        headers={"X-CSRF-Token": csrf1},
    ).status_code == 400

    # Remaining balance restored to 2150.00.
    dash = c2.get(f"/api/v1/groups/{group['id']}/dashboard").json()
    assert Decimal(dash["remaining_monthly_budget"]) == Decimal("2150.00")
    assert Decimal(dash["total_monthly_expenses"]) == Decimal("350.00")

    # Non-member cannot view expenses.
    c3, _, _ = register_and_verify_user(app, sent_emails, full_name="Outsider", email="exp_out@example.com")
    assert c3.get(f"/api/v1/groups/{group['id']}/expenses").status_code == 403
    assert c3.get(f"/api/v1/groups/{group['id']}/expenses/{e2['id']}").status_code == 403


def test_concurrent_expenses_cannot_overdraw_budget(app, sent_emails):
    (c1, _, csrf1), (c2, _, csrf2), group = _setup_two_member_group(app, sent_emails)
    # Remaining budget is 2500.00. Launch 6 concurrent requests of 1000.00 each: at most 2 may succeed.
    c1_cookies = dict(c1.cookies)
    c2_cookies = dict(c2.cookies)

    def _spend(idx: int) -> int:
        client = TestClient(app)
        if idx % 2 == 0:
            client.cookies.update(c1_cookies)
            csrf = csrf1
        else:
            client.cookies.update(c2_cookies)
            csrf = csrf2
        resp = client.post(
            f"/api/v1/groups/{group['id']}/expenses",
            json={
                "amount": "1000.00",
                "category": "Shopping",
                "description": f"Concurrent purchase {idx}",
            },
            headers={"X-CSRF-Token": csrf},
        )
        return resp.status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        statuses = list(pool.map(_spend, range(6)))

    assert statuses.count(201) == 2
    assert statuses.count(400) == 4
    budget = c1.get(f"/api/v1/groups/{group['id']}/budgets/current").json()
    assert Decimal(budget["remaining_balance"]) == Decimal("500.00")
