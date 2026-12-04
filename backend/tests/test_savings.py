"""Individual savings ownership, deposits, withdrawals, personal expenses, and totals tests."""

from __future__ import annotations

from decimal import Decimal

from tests.conftest import register_and_verify_user


def test_individual_savings_ownership_totals_and_personal_expense(app, sent_emails):
    c1, u1, csrf1 = register_and_verify_user(app, sent_emails, full_name="Alice", email="sav_a@example.com")
    c2, u2, csrf2 = register_and_verify_user(app, sent_emails, full_name="Bob", email="sav_b@example.com")
    c3, _, csrf3 = register_and_verify_user(app, sent_emails, full_name="Outsider", email="sav_out@example.com")

    group = c1.post("/api/v1/groups", json={"name": "Savings Group"}, headers={"X-CSRF-Token": csrf1}).json()
    inv = c1.post(
        f"/api/v1/groups/{group['id']}/invitations",
        json={"max_uses": 1},
        headers={"X-CSRF-Token": csrf1},
    ).json()
    c2.post("/api/v1/invitations/join", json={"invite_code": inv["invite_code"]}, headers={"X-CSRF-Token": csrf2})

    # Contribute 1000 to monthly budget to verify personal savings expense doesn't touch it.
    c1.post(f"/api/v1/groups/{group['id']}/contributions", json={"amount": "1000.00"}, headers={"X-CSRF-Token": csrf1})

    # Alice deposits 2000, Bob deposits 3000.
    d1 = c1.post(
        f"/api/v1/groups/{group['id']}/savings/deposit",
        json={"amount": "2000.00", "description": "Alice reserve", "idempotency_key": "dep-a-1"},
        headers={"X-CSRF-Token": csrf1},
    )
    assert d1.status_code == 201
    # Duplicate deposit idempotency.
    d1_dup = c1.post(
        f"/api/v1/groups/{group['id']}/savings/deposit",
        json={"amount": "2000.00", "description": "Alice reserve", "idempotency_key": "dep-a-1"},
        headers={"X-CSRF-Token": csrf1},
    )
    assert d1_dup.status_code == 201
    assert d1.json()["id"] == d1_dup.json()["id"]

    assert c2.post(
        f"/api/v1/groups/{group['id']}/savings/deposit",
        json={"amount": "3000.00", "description": "Bob reserve"},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 201

    overview = c1.get(f"/api/v1/groups/{group['id']}/savings").json()
    assert Decimal(overview["total_group_savings"]) == Decimal("5000.00")
    balances = {m["user_id"]: Decimal(m["balance"]) for m in overview["members"]}
    assert balances[u1["id"]] == Decimal("2000.00")
    assert balances[u2["id"]] == Decimal("3000.00")

    # Bob cannot withdraw more than his balance (even though total group savings is 5000).
    assert c2.post(
        f"/api/v1/groups/{group['id']}/savings/withdraw",
        json={"amount": "3500.00", "description": "Overdraw attempt"},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 400

    # Alice withdraws 500 with idempotency key; duplicate withdrawal does not double-debit.
    w1 = c1.post(
        f"/api/v1/groups/{group['id']}/savings/withdraw",
        json={"amount": "500.00", "description": "Emergency", "idempotency_key": "w-a-1"},
        headers={"X-CSRF-Token": csrf1},
    )
    w1_dup = c1.post(
        f"/api/v1/groups/{group['id']}/savings/withdraw",
        json={"amount": "500.00", "description": "Emergency", "idempotency_key": "w-a-1"},
        headers={"X-CSRF-Token": csrf1},
    )
    assert w1.status_code == 201
    assert w1.json()["id"] == w1_dup.json()["id"]
    assert Decimal(c1.get(f"/api/v1/groups/{group['id']}/savings/me").json()["balance"]) == Decimal("1500.00")

    # Spend from personal_savings: deducts from Bob's savings, NOT shared monthly budget.
    pexp = c2.post(
        f"/api/v1/groups/{group['id']}/expenses",
        json={
            "amount": "400.00",
            "category": "Personal",
            "description": "Personal headphones",
            "payment_source": "personal_savings",
        },
        headers={"X-CSRF-Token": csrf2},
    )
    assert pexp.status_code == 201
    assert Decimal(c2.get(f"/api/v1/groups/{group['id']}/savings/me").json()["balance"]) == Decimal("2600.00")
    assert Decimal(c1.get(f"/api/v1/groups/{group['id']}/budgets/current").json()["remaining_balance"]) == Decimal("1000.00")

    # Outsider cannot access or withdraw savings.
    assert c3.get(f"/api/v1/groups/{group['id']}/savings").status_code == 403
    assert c3.post(
        f"/api/v1/groups/{group['id']}/savings/withdraw",
        json={"amount": "100.00", "description": "Steal"},
        headers={"X-CSRF-Token": csrf3},
    ).status_code == 403
