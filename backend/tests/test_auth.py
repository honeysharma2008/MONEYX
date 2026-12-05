"""Authentication, session security, password reset, rate limiting, and account deletion tests."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from config import get_settings
from fastapi.testclient import TestClient
from models.session import UserSession
from models.user import AuthToken, User
from security.password import verify_password
from sqlalchemy import select
from sqlalchemy.orm import Session

from services import auth_service
from security.password import hash_token
from tests.conftest import extract_token_from_email, register_and_verify_user


def test_registration_password_hashing_and_verification(
    client: TestClient,
    db_session: Session,
    sent_emails: list[dict],
) -> None:
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Alice Sharma",
            "email": "Alice@Example.com",
            "password": "StrongPass!123",
            "confirm_password": "StrongPass!123",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["email"] == "alice@example.com"
    assert data["email_verified"] is False
    assert "password_hash" not in data

    user = db_session.scalar(select(User).where(User.email == "alice@example.com"))
    assert user is not None
    assert user.password_hash.startswith("$argon2id$")
    assert verify_password("StrongPass!123", user.password_hash)
    token = extract_token_from_email(sent_emails[-1]["body_text"])
    token_row = db_session.scalar(
        select(AuthToken).where(AuthToken.user_id == user.id)
    )
    assert token_row is not None
    assert token_row.token_hash == hash_token(token)
    assert token_row.token_hash != token

    # Cannot log in before verifying email.
    pre_login = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "StrongPass!123"},
    )
    assert pre_login.status_code == 403

    vresp = client.post("/api/v1/auth/verify-email", json={"token": token})
    assert vresp.status_code == 200

    # Verification token is single-use.
    reuse_resp = client.post("/api/v1/auth/verify-email", json={"token": token})
    assert reuse_resp.status_code == 400


def test_duplicate_email_rejected(client: TestClient) -> None:
    payload = {
        "full_name": "Bob Verma",
        "email": "bob@example.com",
        "password": "StrongPass!123",
        "confirm_password": "StrongPass!123",
    }
    assert client.post("/api/v1/auth/register", json=payload).status_code == 201
    dup = client.post("/api/v1/auth/register", json=payload)
    assert dup.status_code == 409


def test_development_registration_still_requires_email_verification(
    client: TestClient,
    db_session: Session,
    sent_emails: list[dict],
    monkeypatch,
) -> None:
    development_settings = replace(
        get_settings(),
        app_env="development",
        smtp_enabled=False,
    )
    monkeypatch.setattr(auth_service, "get_settings", lambda: development_settings)
    payload = {
        "full_name": "Local User",
        "email": "local@example.com",
        "password": "StrongPass!123",
        "confirm_password": "StrongPass!123",
    }

    registered = client.post("/api/v1/auth/register", json=payload)

    assert registered.status_code == 201
    assert registered.json()["email_verified"] is False
    user = db_session.scalar(select(User).where(User.email == "local@example.com"))
    assert user is not None
    assert user.password_hash.startswith("$argon2id$")
    assert user.password_hash != payload["password"]
    token = extract_token_from_email(sent_emails[-1]["body_text"])
    assert "/verify-email.html?token=" in sent_emails[-1]["body_text"]

    blocked_login = client.post(
        "/api/v1/auth/login",
        json={"email": payload["email"], "password": payload["password"]},
    )
    assert blocked_login.status_code == 403
    assert client.post("/api/v1/auth/verify-email", json={"token": token}).status_code == 200
    login = client.post(
        "/api/v1/auth/login",
        json={"email": payload["email"], "password": payload["password"]},
    )
    assert login.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 200


def test_registration_fails_before_creating_user_without_email_configuration(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    settings = replace(
        get_settings(),
        email_provider="resend",
        resend_api_key="",
    )
    monkeypatch.setattr(auth_service, "get_settings", lambda: settings)
    payload = {
        "full_name": "No Mail User",
        "email": "no-mail@example.com",
        "password": "StrongPass!123",
        "confirm_password": "StrongPass!123",
    }

    response = client.post("/api/v1/auth/register", json=payload)

    assert response.status_code == 503
    assert "RESEND_API_KEY is missing" in response.json()["detail"]
    assert db_session.scalar(
        select(User).where(User.email == payload["email"])
    ) is None


def test_resend_verification_replaces_token_without_duplicate_user(
    client: TestClient,
    db_session: Session,
    sent_emails: list[dict],
) -> None:
    payload = {
        "full_name": "Resend User",
        "email": "resend@example.com",
        "password": "StrongPass!123",
        "confirm_password": "StrongPass!123",
    }
    assert client.post("/api/v1/auth/register", json=payload).status_code == 201
    first_token = extract_token_from_email(sent_emails[-1]["body_text"])

    resend = client.post(
        "/api/v1/auth/resend-verification",
        json={"email": payload["email"]},
    )

    assert resend.status_code == 200
    assert len(sent_emails) == 2
    second_token = extract_token_from_email(sent_emails[-1]["body_text"])
    assert first_token != second_token
    assert client.post(
        "/api/v1/auth/verify-email", json={"token": first_token}
    ).status_code == 400
    assert client.post(
        "/api/v1/auth/verify-email", json={"token": second_token}
    ).status_code == 200
    assert db_session.scalar(
        select(User).where(User.email == payload["email"])
    ) is not None


def test_invalid_and_expired_verification_tokens_are_rejected(
    client: TestClient,
    db_session: Session,
    sent_emails: list[dict],
) -> None:
    payload = {
        "full_name": "Expired User",
        "email": "expired@example.com",
        "password": "StrongPass!123",
        "confirm_password": "StrongPass!123",
    }
    assert client.post("/api/v1/auth/register", json=payload).status_code == 201
    token = extract_token_from_email(sent_emails[-1]["body_text"])
    token_row = db_session.scalar(
        select(AuthToken).where(AuthToken.token_type == "email_verification")
    )
    assert token_row is not None
    token_row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()

    invalid = client.post(
        "/api/v1/auth/verify-email",
        json={"token": "invalid-verification-token"},
    )
    expired = client.post("/api/v1/auth/verify-email", json={"token": token})

    assert invalid.status_code == 400
    assert expired.status_code == 400
    user = db_session.scalar(select(User).where(User.email == payload["email"]))
    assert user is not None and user.email_verified is False


def test_invalid_login_uses_generic_error_and_rate_limits(
    app,
    client: TestClient,
    sent_emails: list[dict],
) -> None:
    _, _, _ = register_and_verify_user(
        app, sent_emails, full_name="Charlie", email="charlie@example.com"
    )

    r1 = client.post(
        "/api/v1/auth/login",
        json={"email": "nonexistent@example.com", "password": "WrongPass!123"},
    )
    r2 = client.post(
        "/api/v1/auth/login",
        json={"email": "charlie@example.com", "password": "WrongPass!123"},
    )
    assert r1.status_code == 401
    assert r2.status_code == 401
    assert r1.json()["detail"] == r2.json()["detail"] == "Invalid email or password."

    # Trigger login rate limit (default 5 attempts per window).
    for _ in range(3):
        client.post(
            "/api/v1/auth/login",
            json={"email": "charlie@example.com", "password": "WrongPass!123"},
        )
    limited = client.post(
        "/api/v1/auth/login",
        json={"email": "charlie@example.com", "password": "WrongPass!123"},
    )
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers


def test_session_expiration_logout_and_multi_device(
    app,
    db_session: Session,
    sent_emails: list[dict],
) -> None:
    c1, user, csrf1 = register_and_verify_user(
        app, sent_emails, full_name="Dana", email="dana@example.com"
    )
    c2 = TestClient(app)
    login2 = c2.post(
        "/api/v1/auth/login",
        json={"email": "dana@example.com", "password": "StrongPass!123"},
    )
    assert login2.status_code == 200
    session2_id = login2.json()["session_id"]

    sessions_resp = c1.get("/api/v1/auth/sessions")
    assert sessions_resp.status_code == 200
    assert len(sessions_resp.json()) == 2

    # Revoke device 2 from device 1.
    rev = c1.delete(
        f"/api/v1/auth/sessions/{session2_id}",
        headers={"X-CSRF-Token": csrf1},
    )
    assert rev.status_code == 200
    assert c2.get("/api/v1/auth/me").status_code == 401

    # Simulate session expiration on device 1.
    sess1 = db_session.scalar(
        select(UserSession).where(
            UserSession.user_id == uuid.UUID(user["id"]), UserSession.revoked_at.is_(None)
        )
    )
    assert sess1 is not None
    sess1.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()

    assert c1.get("/api/v1/auth/me").status_code == 401

    # Unauthenticated access rejected.
    anon = TestClient(app)
    assert anon.get("/api/v1/auth/me").status_code == 401
    assert anon.get("/api/v1/groups").status_code == 401


def test_password_reset_single_use_and_revokes_sessions(
    app,
    db_session: Session,
    sent_emails: list[dict],
) -> None:
    user_client, _, _ = register_and_verify_user(
        app, sent_emails, full_name="Evan", email="evan@example.com"
    )

    fresp = user_client.post("/api/v1/auth/forgot-password", json={"email": "evan@example.com"})
    assert fresp.status_code == 200
    reset_token = extract_token_from_email(sent_emails[-1]["body_text"])

    rresp = user_client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": reset_token,
            "new_password": "NewStrongPass!456",
            "confirm_password": "NewStrongPass!456",
        },
    )
    assert rresp.status_code == 200

    # Existing session must be revoked after password reset.
    assert user_client.get("/api/v1/auth/me").status_code == 401

    # Token cannot be reused.
    reuse = user_client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": reset_token,
            "new_password": "AnotherPass!789",
            "confirm_password": "AnotherPass!789",
        },
    )
    assert reuse.status_code == 400

    # Expired token rejected.
    db_session.query(AuthToken).delete()
    db_session.commit()
    fresp = user_client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "evan@example.com"},
    )
    assert fresp.status_code == 200
    expired_token = extract_token_from_email(sent_emails[-1]["body_text"])
    token_row = db_session.scalar(select(AuthToken).where(AuthToken.token_type == "password_reset"))
    assert token_row is not None
    token_row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()
    exp_resp = user_client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": expired_token,
            "new_password": "AnotherPass!789",
            "confirm_password": "AnotherPass!789",
        },
    )
    assert exp_resp.status_code == 400


def test_account_deletion_preserves_financial_records(
    app,
    sent_emails: list[dict],
) -> None:
    owner_client, _, owner_csrf = register_and_verify_user(
        app, sent_emails, full_name="Owner", email="owner_del@example.com"
    )
    member_client, _, member_csrf = register_and_verify_user(
        app, sent_emails, full_name="Member", email="member_del@example.com"
    )

    gresp = owner_client.post(
        "/api/v1/groups",
        json={"name": "Retention Group", "currency": "INR"},
        headers={"X-CSRF-Token": owner_csrf},
    )
    assert gresp.status_code == 201
    group_id = gresp.json()["id"]

    inv_resp = owner_client.post(
        f"/api/v1/groups/{group_id}/invitations",
        json={"max_uses": 1},
        headers={"X-CSRF-Token": owner_csrf},
    )
    assert inv_resp.status_code == 201
    inv = inv_resp.json()
    join_resp = member_client.post(
        "/api/v1/invitations/join",
        json={"invite_code": inv["invite_code"]},
        headers={"X-CSRF-Token": member_csrf},
    )
    assert join_resp.status_code == 200
    contribution_resp = member_client.post(
        f"/api/v1/groups/{group_id}/contributions",
        json={"amount": "500.00", "note": "Initial"},
        headers={"X-CSRF-Token": member_csrf},
    )
    assert contribution_resp.status_code == 201

    del_resp = member_client.post(
        "/api/v1/users/me/delete",
        json={"password": "StrongPass!123"},
        headers={"X-CSRF-Token": member_csrf},
    )
    assert del_resp.status_code == 200
    assert member_client.get("/api/v1/auth/me").status_code == 401

    # Contribution record still exists in group history.
    contribs = owner_client.get(f"/api/v1/groups/{group_id}/contributions").json()
    assert len(contribs) == 1
    assert contribs[0]["amount"] == "500.00"
