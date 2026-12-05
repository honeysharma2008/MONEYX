"""Group management, invitations, multi-group isolation, member exit, and closure tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from models.invitation import Invitation
from sqlalchemy import select

from tests.conftest import register_and_verify_user


def test_create_join_multiple_groups_and_isolation(app, sent_emails):
    c1, _u1, csrf1 = register_and_verify_user(app, sent_emails, full_name="User 1", email="u1@example.com")
    c2, _u2, csrf2 = register_and_verify_user(app, sent_emails, full_name="User 2", email="u2@example.com")
    c3, _u3, csrf3 = register_and_verify_user(app, sent_emails, full_name="User 3", email="u3@example.com")

    g_a = c1.post("/api/v1/groups", json={"name": "Group A"}, headers={"X-CSRF-Token": csrf1}).json()
    g_b = c1.post("/api/v1/groups", json={"name": "Group B"}, headers={"X-CSRF-Token": csrf1}).json()

    inv_a = c1.post(
        f"/api/v1/groups/{g_a['id']}/invitations",
        json={"max_uses": 1},
        headers={"X-CSRF-Token": csrf1},
    ).json()
    inv_b = c1.post(
        f"/api/v1/groups/{g_b['id']}/invitations",
        json={"max_uses": 1},
        headers={"X-CSRF-Token": csrf1},
    ).json()

    assert c2.post(
        "/api/v1/invitations/join",
        json={"invite_code": inv_a["invite_code"]},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 200
    assert c3.post(
        "/api/v1/invitations/join",
        json={"invite_code": inv_b["invite_code"]},
        headers={"X-CSRF-Token": csrf3},
    ).status_code == 200

    # User 2 cannot access Group B; User 3 cannot access Group A.
    assert c2.get(f"/api/v1/groups/{g_b['id']}").status_code == 403
    assert c3.get(f"/api/v1/groups/{g_a['id']}").status_code == 403

    # Independent budgets across groups.
    c1.post(
        f"/api/v1/groups/{g_a['id']}/contributions",
        json={"amount": "1000.00"},
        headers={"X-CSRF-Token": csrf1},
    )
    c1.post(
        f"/api/v1/groups/{g_b['id']}/contributions",
        json={"amount": "2500.00"},
        headers={"X-CSRF-Token": csrf1},
    )
    assert c1.get(f"/api/v1/groups/{g_a['id']}/budgets/current").json()["total_contributions"] == "1000.00"
    assert c1.get(f"/api/v1/groups/{g_b['id']}/budgets/current").json()["total_contributions"] == "2500.00"


def test_invalid_expired_revoked_and_duplicate_membership(app, db_session, sent_emails):
    c1, _, csrf1 = register_and_verify_user(app, sent_emails, full_name="Owner", email="inv_own@example.com")
    c2, _, csrf2 = register_and_verify_user(app, sent_emails, full_name="Joiner", email="inv_join@example.com")

    group = c1.post("/api/v1/groups", json={"name": "Invite Group"}, headers={"X-CSRF-Token": csrf1}).json()

    # Invalid invitation code.
    assert c2.post(
        "/api/v1/invitations/join",
        json={"invite_code": "nonexistent-code-123456"},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 404

    # Revoked invitation.
    inv1 = c1.post(
        f"/api/v1/groups/{group['id']}/invitations",
        json={"max_uses": 1},
        headers={"X-CSRF-Token": csrf1},
    ).json()
    assert c1.post(
        f"/api/v1/invitations/{inv1['id']}/revoke",
        headers={"X-CSRF-Token": csrf1},
    ).status_code == 200
    assert c2.post(
        "/api/v1/invitations/join",
        json={"invite_code": inv1["invite_code"]},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 400

    # Expired invitation.
    inv2 = c1.post(
        f"/api/v1/groups/{group['id']}/invitations",
        json={"max_uses": 2},
        headers={"X-CSRF-Token": csrf1},
    ).json()
    inv_row = db_session.scalar(select(Invitation).where(Invitation.id == uuid.UUID(inv2["id"])))
    inv_row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()
    assert c2.post(
        "/api/v1/invitations/join",
        json={"invite_code": inv2["invite_code"]},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 400

    # Valid invitation + duplicate membership check.
    inv3 = c1.post(
        f"/api/v1/groups/{group['id']}/invitations",
        json={"max_uses": 5},
        headers={"X-CSRF-Token": csrf1},
    ).json()
    assert c2.post(
        "/api/v1/invitations/join",
        json={"invite_code": inv3["invite_code"]},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 200
    assert c2.post(
        "/api/v1/invitations/join",
        json={"invite_code": inv3["invite_code"]},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 409


def test_member_leave_settlement_and_group_closure(app, sent_emails):
    c1, _, csrf1 = register_and_verify_user(app, sent_emails, full_name="Owner", email="exit_own@example.com")
    c2, _u2, csrf2 = register_and_verify_user(app, sent_emails, full_name="Leaver", email="exit_mem@example.com")

    group = c1.post("/api/v1/groups", json={"name": "Exit Group"}, headers={"X-CSRF-Token": csrf1}).json()
    inv = c1.post(
        f"/api/v1/groups/{group['id']}/invitations",
        json={"max_uses": 1},
        headers={"X-CSRF-Token": csrf1},
    ).json()
    c2.post(
        "/api/v1/invitations/join",
        json={"invite_code": inv["invite_code"]},
        headers={"X-CSRF-Token": csrf2},
    )

    # Contributions: Owner 1000, Leaver 1500 => Total 2500.
    c1.post(f"/api/v1/groups/{group['id']}/contributions", json={"amount": "1000.00"}, headers={"X-CSRF-Token": csrf1})
    c2.post(f"/api/v1/groups/{group['id']}/contributions", json={"amount": "1500.00"}, headers={"X-CSRF-Token": csrf2})

    # Shared expense: 500 => Remaining 2000.
    c1.post(
        f"/api/v1/groups/{group['id']}/expenses",
        json={"amount": "500.00", "category": "Food", "description": "Dinner"},
        headers={"X-CSRF-Token": csrf1},
    )

    # Member leaves mid-month: Leaver's 60% share of 2000 = 1200.00 settled to savings!
    leave_resp = c2.post(f"/api/v1/groups/{group['id']}/leave", headers={"X-CSRF-Token": csrf2})
    assert leave_resp.status_code == 200
    assert Decimal(leave_resp.json()["settled_amount"]) == Decimal("1200.00")

    # Leaver loses access to future group operations, but retains their savings!
    assert c2.get(f"/api/v1/groups/{group['id']}").status_code == 403
    assert Decimal(c2.get(f"/api/v1/groups/{group['id']}/savings/me").json()["balance"]) == Decimal("1200.00")

    # Remaining budget is 800.00; closing the group settles 800.00 to Owner.
    close_resp = c1.post(f"/api/v1/groups/{group['id']}/close", headers={"X-CSRF-Token": csrf1})
    assert close_resp.status_code == 200
    assert Decimal(close_resp.json()["distributed_amount"]) == Decimal("800.00")
    assert Decimal(c1.get(f"/api/v1/groups/{group['id']}/savings/me").json()["balance"]) == Decimal("800.00")
    # Closed group rejects new expenses.
    assert c1.post(
        f"/api/v1/groups/{group['id']}/expenses",
        json={"amount": "10.00", "category": "Food", "description": "Late"},
        headers={"X-CSRF-Token": csrf1},
    ).status_code == 400
