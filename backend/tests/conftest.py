"""Pytest fixtures for real PostgreSQL integration and security testing."""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["APP_ENV"] = "testing"
os.environ["SCHEDULER_ENABLED"] = "false"
os.environ["COOKIE_SECURE"] = "false"
os.environ["SMTP_ENABLED"] = "false"
os.environ["EMAIL_PROVIDER"] = "resend"
os.environ["RESEND_API_KEY"] = "test-resend-api-key"
os.environ["SMTP_FROM_EMAIL"] = "noreply@moneyx.test"
os.environ.setdefault("SECRET_KEY", "test-secret-key-at-least-32-characters-long")

from config import _load_env_file, get_settings
from database import Base, get_engine, get_session_factory, reset_db_caches
from main import create_app
from security.rate_limiter import rate_limiter
from services import auth_service

_load_env_file(BACKEND_DIR / ".env")


def _require_test_database() -> None:
    get_settings.cache_clear()
    settings = get_settings()
    if not settings.active_database_url:
        raise RuntimeError(
            "TEST_DATABASE_URL must be configured to run PostgreSQL tests. "
            "It must point to a dedicated test database, not DATABASE_URL."
        )


@pytest.fixture(scope="session", autouse=True)
def setup_test_database() -> Generator[None, None, None]:
    _require_test_database()
    reset_db_caches()
    engine = get_engine()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)
    reset_db_caches()


@pytest.fixture(autouse=True)
def clean_state(monkeypatch: pytest.MonkeyPatch) -> Generator[list[dict], None, None]:
    get_settings.cache_clear()
    rate_limiter.clear_all()
    sent_emails: list[dict] = []

    def _capture_email(
        *, to_email: str, subject: str, body_text: str, body_html: str | None = None
    ) -> None:
        sent_emails.append(
            {
                "to_email": to_email,
                "subject": subject,
                "body_text": body_text,
                "body_html": body_html,
            }
        )

    monkeypatch.setattr(auth_service, "send_transactional_email", _capture_email)

    session_factory = get_session_factory()
    with session_factory() as db:
        table_names = [t.name for t in reversed(Base.metadata.sorted_tables)]
        if table_names:
            db.execute(text(f"TRUNCATE TABLE {', '.join(table_names)} RESTART IDENTITY CASCADE"))
            db.commit()

    yield sent_emails
    rate_limiter.clear_all()
    get_settings.cache_clear()


@pytest.fixture()
def sent_emails(clean_state: list[dict]) -> list[dict]:
    return clean_state


@pytest.fixture()
def db_session():
    session_factory = get_session_factory()
    with session_factory() as db:
        yield db


@pytest.fixture()
def app():
    return create_app()


@pytest.fixture()
def client(app) -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client


def extract_token_from_email(body_text: str) -> str:
    match = re.search(r"token=([A-Za-z0-9_\-]+)", body_text)
    assert match is not None, f"Token not found in email body: {body_text}"
    return match.group(1)


def register_and_verify_user(
    app,
    sent_emails: list[dict],
    *,
    full_name: str,
    email: str,
    password: str = "StrongPass!123",
) -> tuple[TestClient, dict, str]:
    """Create a dedicated TestClient, register, verify email, log in, and return (client, user_data, csrf_token)."""
    user_client = TestClient(app)
    resp = user_client.post(
        "/api/v1/auth/register",
        json={
            "full_name": full_name,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
    )
    assert resp.status_code == 201, resp.text
    verify_email = [e for e in sent_emails if e["to_email"] == email.lower()][-1]
    token = extract_token_from_email(verify_email["body_text"])

    vresp = user_client.post("/api/v1/auth/verify-email", json={"token": token})
    assert vresp.status_code == 200, vresp.text

    lresp = user_client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert lresp.status_code == 200, lresp.text
    login_data = lresp.json()
    return user_client, login_data["user"], login_data["csrf_token"]
