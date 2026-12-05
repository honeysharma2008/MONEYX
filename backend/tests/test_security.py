"""Security verification tests: SQLi, IDOR, privilege escalation, CSRF, cookies, leakage, size limit."""

from __future__ import annotations

import json
import smtplib
from io import BytesIO
from urllib.error import HTTPError
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from config import get_settings
from services import auth_service

from tests.conftest import register_and_verify_user


def test_csrf_protection_enforced(app, sent_emails):
    c1, _, csrf1 = register_and_verify_user(app, sent_emails, full_name="CSRF User", email="csrf@example.com")

    # Missing CSRF token -> 403.
    no_csrf = c1.post("/api/v1/groups", json={"name": "No CSRF"})
    assert no_csrf.status_code == 403

    # Wrong CSRF token -> 403.
    bad_csrf = c1.post(
        "/api/v1/groups",
        json={"name": "Bad CSRF"},
        headers={"X-CSRF-Token": "wrong-token"},
    )
    assert bad_csrf.status_code == 403

    # Valid CSRF token -> 201.
    ok_csrf = c1.post(
        "/api/v1/groups",
        json={"name": "Valid CSRF"},
        headers={"X-CSRF-Token": csrf1},
    )
    assert ok_csrf.status_code == 201


def test_idor_privilege_escalation_and_cross_group_isolation(app, sent_emails):
    c1, _, csrf1 = register_and_verify_user(app, sent_emails, full_name="Owner", email="sec_own@example.com")
    c2, _, csrf2 = register_and_verify_user(app, sent_emails, full_name="Member", email="sec_mem@example.com")
    c3, _, csrf3 = register_and_verify_user(app, sent_emails, full_name="Attacker", email="sec_atk@example.com")

    g1 = c1.post("/api/v1/groups", json={"name": "Private Group 1"}, headers={"X-CSRF-Token": csrf1}).json()
    g2 = c3.post("/api/v1/groups", json={"name": "Attacker Group 2"}, headers={"X-CSRF-Token": csrf3}).json()

    inv = c1.post(
        f"/api/v1/groups/{g1['id']}/invitations",
        json={"max_uses": 1},
        headers={"X-CSRF-Token": csrf1},
    ).json()
    c2.post("/api/v1/invitations/join", json={"invite_code": inv["invite_code"]}, headers={"X-CSRF-Token": csrf2})

    c1.post(f"/api/v1/groups/{g1['id']}/contributions", json={"amount": "500.00"}, headers={"X-CSRF-Token": csrf1})
    exp1 = c1.post(
        f"/api/v1/groups/{g1['id']}/expenses",
        json={"amount": "100.00", "category": "Food", "description": "Groceries"},
        headers={"X-CSRF-Token": csrf1},
    ).json()

    # Privilege escalation: non-owner member c2 cannot close group or create/revoke invitations.
    assert c2.post(f"/api/v1/groups/{g1['id']}/close", headers={"X-CSRF-Token": csrf2}).status_code == 403
    assert c2.post(
        f"/api/v1/groups/{g1['id']}/invitations",
        json={"max_uses": 1},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 403
    assert c2.post(
        f"/api/v1/invitations/{inv['id']}/revoke",
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 403

    # Cross-group IDOR: attacker c3 cannot access g1's dashboard, savings, budgets, reports, or exp1 via g2.
    assert c3.get(f"/api/v1/groups/{g1['id']}/dashboard").status_code == 403
    assert c3.get(f"/api/v1/groups/{g1['id']}/reports/monthly").status_code == 403
    assert c3.get(f"/api/v1/groups/{g1['id']}/savings").status_code == 403
    assert c3.get(f"/api/v1/groups/{g2['id']}/expenses/{exp1['id']}").status_code == 404


def test_sql_injection_attempts_safely_handled(app, sent_emails):
    c1, _, csrf1 = register_and_verify_user(app, sent_emails, full_name="SQLi Tester", email="sqli@example.com")
    group = c1.post("/api/v1/groups", json={"name": "SQLi Safe"}, headers={"X-CSRF-Token": csrf1}).json()
    c1.post(f"/api/v1/groups/{group['id']}/contributions", json={"amount": "200.00"}, headers={"X-CSRF-Token": csrf1})
    c1.post(
        f"/api/v1/groups/{group['id']}/expenses",
        json={"amount": "50.00", "category": "Food", "description": "Normal lunch"},
        headers={"X-CSRF-Token": csrf1},
    )

    sqli_payload = "'; DROP TABLE expenses; --"
    resp = c1.get(f"/api/v1/groups/{group['id']}/expenses", params={"search": sqli_payload})
    assert resp.status_code == 200
    assert resp.json() == []

    # Table still exists and normal query works.
    all_resp = c1.get(f"/api/v1/groups/{group['id']}/expenses")
    assert all_resp.status_code == 200
    assert len(all_resp.json()) == 1


def test_session_cookie_security_no_leakage_and_request_size_limit(app, sent_emails):
    c1, _user, csrf1 = register_and_verify_user(app, sent_emails, full_name="Sec", email="leak@example.com")

    # Cookie security headers & attributes.
    me_resp = c1.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert me_resp.headers.get("X-Frame-Options") == "DENY"
    assert me_resp.headers.get("Cache-Control") == "no-store"

    # Sensitive fields must never appear in responses.
    text_body = me_resp.text
    assert "password_hash" not in text_body
    assert "session_token_hash" not in text_body
    assert "DATABASE_URL" not in text_body

    # Check HttpOnly on Set-Cookie from fresh login.
    fresh = c1.post(
        "/api/v1/auth/login",
        json={"email": "leak@example.com", "password": "StrongPass!123"},
    )
    set_cookie_headers = fresh.headers.get_list("set-cookie")
    session_cookie_hdr = next(h for h in set_cookie_headers if "moneyx_session=" in h)
    assert "HttpOnly" in session_cookie_hdr
    assert "SameSite=lax" in session_cookie_hdr

    # Oversized payload rejected with 413.
    oversized = "A" * (get_settings().max_request_bytes + 1024)
    big_resp = c1.post(
        "/api/v1/groups",
        content=oversized,
        headers={"Content-Type": "application/json", "X-CSRF-Token": csrf1},
    )
    assert big_resp.status_code == 413


def test_smtp_stdlib_dispatch(monkeypatch):
    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SMTP_ENABLED", "true")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.local")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USERNAME", "user")
    monkeypatch.setenv("SMTP_PASSWORD", "pass")
    monkeypatch.setenv("SMTP_USE_TLS", "true")
    get_settings.cache_clear()

    mock_server = MagicMock()
    mock_smtp_cls = MagicMock()
    mock_smtp_cls.return_value.__enter__.return_value = mock_server
    monkeypatch.setattr(smtplib, "SMTP", mock_smtp_cls)

    auth_service.send_transactional_email(
        to_email="recipient@example.com",
        subject="MoneyX Test",
        body_text="Verification body",
    )

    mock_smtp_cls.assert_called_once_with("smtp.example.local", 587, timeout=15)
    mock_server.starttls.assert_called_once()
    mock_server.login.assert_called_once_with("user", "pass")
    mock_server.send_message.assert_called_once()

    monkeypatch.setenv("SMTP_ENABLED", "false")
    get_settings.cache_clear()


def test_resend_provider_sends_configured_html_email(monkeypatch):
    monkeypatch.setenv("EMAIL_PROVIDER", "resend")
    monkeypatch.setenv("RESEND_API_KEY", "test-resend-key")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "noreply@moneyx.test")
    get_settings.cache_clear()

    mock_response = MagicMock()
    mock_response.status = 200
    mock_urlopen = MagicMock()
    mock_urlopen.return_value.__enter__.return_value = mock_response
    monkeypatch.setattr(auth_service, "urlopen", mock_urlopen)

    auth_service.send_transactional_email(
        to_email="recipient@example.test",
        subject="Verify your MoneyX email address",
        body_text="Verify your account.",
        body_html="<p>Verify your account.</p>",
    )

    request = mock_urlopen.call_args.args[0]
    payload = json.loads(request.data)
    assert request.full_url == "https://api.resend.com/emails"
    assert request.get_header("Authorization") == "Bearer test-resend-key"
    assert payload["from"] == "MoneyX <noreply@moneyx.test>"
    assert payload["to"] == ["recipient@example.test"]
    assert payload["html"] == "<p>Verify your account.</p>"
    mock_urlopen.assert_called_once()


def test_resend_missing_key_fails_instead_of_skipping(monkeypatch):
    monkeypatch.setenv("EMAIL_PROVIDER", "resend")
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.setenv("SMTP_FROM_EMAIL", "noreply@moneyx.test")
    get_settings.cache_clear()

    with pytest.raises(HTTPException) as exc_info:
        auth_service.send_transactional_email(
            to_email="recipient@example.test",
            subject="Test",
            body_text="Test",
        )

    assert exc_info.value.status_code == 503
    assert "RESEND_API_KEY is missing" in exc_info.value.detail


def test_resend_rejection_is_logged_and_reported(monkeypatch, caplog):
    monkeypatch.setenv("EMAIL_PROVIDER", "resend")
    monkeypatch.setenv("RESEND_API_KEY", "test-resend-key")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "noreply@moneyx.test")
    get_settings.cache_clear()
    error = HTTPError(
        "https://api.resend.com/emails",
        403,
        "Forbidden",
        {},
        BytesIO(b'{"message":"domain is not verified"}'),
    )
    monkeypatch.setattr(auth_service, "urlopen", MagicMock(side_effect=error))

    with pytest.raises(HTTPException) as exc_info:
        auth_service.send_transactional_email(
            to_email="recipient@example.test",
            subject="Test",
            body_text="Test",
        )

    assert exc_info.value.status_code == 503
    assert "HTTP 403" in exc_info.value.detail
    assert "domain is not verified" in caplog.text
