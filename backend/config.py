"""Application configuration loaded from environment variables and optional .env files."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


BASE_DIR = Path(__file__).resolve().parent


def _load_env_file(env_path: Path) -> None:
    """Load key=value pairs from a .env file into os.environ if not already set."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if (value.startswith('"') and value.endswith('"')) or (
            value.startswith("'") and value.endswith("'")
        ):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str | None, default: int) -> int:
    if value is None or not value.strip():
        return default
    return int(value.strip())


def _parse_csv(value: str | None, default: list[str]) -> list[str]:
    if value is None or not value.strip():
        return default
    return [item.strip() for item in value.split(",") if item.strip()]


def normalize_database_url(url: str) -> str:
    """Normalize PostgreSQL connection strings to use the psycopg v3 SQLAlchemy dialect."""
    cleaned = url.strip()
    if cleaned.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned[len("postgres://") :]
    if cleaned.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
    return cleaned


@dataclass(frozen=True)
class Settings:
    app_env: str
    app_name: str
    api_v1_prefix: str
    database_url: str
    test_database_url: str
    db_pool_size: int
    db_max_overflow: int
    db_echo: bool

    secret_key: str
    session_cookie_name: str
    csrf_cookie_name: str
    session_ttl_hours: int
    cookie_secure: bool
    cookie_samesite: str
    cookie_domain: str | None

    email_verify_ttl_minutes: int
    password_reset_ttl_minutes: int
    invitation_default_ttl_hours: int

    max_request_bytes: int
    login_rate_limit_max_attempts: int
    login_rate_limit_window_seconds: int
    auth_rate_limit_max_attempts: int
    auth_rate_limit_window_seconds: int
    invite_rate_limit_max_attempts: int
    invite_rate_limit_window_seconds: int

    cors_origins: list[str]
    frontend_base_url: str

    smtp_enabled: bool
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    smtp_use_tls: bool
    smtp_from_email: str
    email_provider: str
    resend_api_key: str

    scheduler_enabled: bool
    rollover_timezone: str

    @property
    def active_database_url(self) -> str:
        if self.app_env == "testing":
            return self.test_database_url
        return self.database_url

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    def get_rollover_tz(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.rollover_timezone)
        except ZoneInfoNotFoundError:
            return ZoneInfo("UTC")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    _load_env_file(BASE_DIR / ".env")
    app_env = os.getenv("APP_ENV", "development").strip().lower()
    if app_env not in {"development", "testing", "production"}:
        raise ValueError(f"Unsupported APP_ENV: {app_env}")

    raw_db_url = os.getenv("DATABASE_URL", "")
    raw_test_db_url = os.getenv("TEST_DATABASE_URL", "")
    secret_key = os.getenv("SECRET_KEY", "")

    if app_env == "production":
        if not raw_db_url or "CHANGE_ME" in raw_db_url:
            raise RuntimeError("DATABASE_URL must be configured for production.")
        if not secret_key or "CHANGE_ME" in secret_key or len(secret_key) < 32:
            raise RuntimeError("A strong SECRET_KEY (>= 32 chars) is required in production.")
        cookie_secure_default = True
    else:
        if not secret_key:
            secret_key = "dev-only-insecure-secret-key-change-before-production"
        cookie_secure_default = False

    cookie_samesite = os.getenv("COOKIE_SAMESITE", "lax").strip().lower()
    if cookie_samesite not in {"lax", "strict", "none"}:
        cookie_samesite = "lax"

    cookie_domain = os.getenv("COOKIE_DOMAIN", "").strip() or None
    smtp_enabled = _parse_bool(os.getenv("SMTP_ENABLED"), False)
    email_provider = os.getenv(
        "EMAIL_PROVIDER", "smtp" if smtp_enabled else "resend"
    ).strip().lower()

    return Settings(
        app_env=app_env,
        app_name=os.getenv("APP_NAME", "MoneyX API").strip(),
        api_v1_prefix=os.getenv("API_V1_PREFIX", "/api/v1").strip(),
        database_url=normalize_database_url(raw_db_url) if raw_db_url else "",
        test_database_url=normalize_database_url(raw_test_db_url) if raw_test_db_url else "",
        db_pool_size=_parse_int(os.getenv("DB_POOL_SIZE"), 5),
        db_max_overflow=_parse_int(os.getenv("DB_MAX_OVERFLOW"), 10),
        db_echo=_parse_bool(os.getenv("DB_ECHO"), False),
        secret_key=secret_key,
        session_cookie_name=os.getenv("SESSION_COOKIE_NAME", "moneyx_session").strip(),
        csrf_cookie_name=os.getenv("CSRF_COOKIE_NAME", "moneyx_csrf").strip(),
        session_ttl_hours=_parse_int(os.getenv("SESSION_TTL_HOURS"), 72),
        cookie_secure=_parse_bool(os.getenv("COOKIE_SECURE"), cookie_secure_default),
        cookie_samesite=cookie_samesite,
        cookie_domain=cookie_domain,
        email_verify_ttl_minutes=_parse_int(os.getenv("EMAIL_VERIFY_TTL_MINUTES"), 60),
        password_reset_ttl_minutes=_parse_int(os.getenv("PASSWORD_RESET_TTL_MINUTES"), 30),
        invitation_default_ttl_hours=_parse_int(os.getenv("INVITATION_DEFAULT_TTL_HOURS"), 72),
        max_request_bytes=_parse_int(os.getenv("MAX_REQUEST_BYTES"), 1048576),
        login_rate_limit_max_attempts=_parse_int(
            os.getenv("LOGIN_RATE_LIMIT_MAX_ATTEMPTS"), 5
        ),
        login_rate_limit_window_seconds=_parse_int(
            os.getenv("LOGIN_RATE_LIMIT_WINDOW_SECONDS"), 300
        ),
        auth_rate_limit_max_attempts=_parse_int(
            os.getenv("AUTH_RATE_LIMIT_MAX_ATTEMPTS"), 10
        ),
        auth_rate_limit_window_seconds=_parse_int(
            os.getenv("AUTH_RATE_LIMIT_WINDOW_SECONDS"), 300
        ),
        invite_rate_limit_max_attempts=_parse_int(
            os.getenv("INVITE_RATE_LIMIT_MAX_ATTEMPTS"), 10
        ),
        invite_rate_limit_window_seconds=_parse_int(
            os.getenv("INVITE_RATE_LIMIT_WINDOW_SECONDS"), 300
        ),
        cors_origins=_parse_csv(
            os.getenv("CORS_ORIGINS"), ["http://localhost:5500", "http://127.0.0.1:5500"]
        ),
        frontend_base_url=os.getenv("FRONTEND_BASE_URL", "http://localhost:5500").strip(),
        smtp_enabled=smtp_enabled,
        smtp_host=os.getenv("SMTP_HOST", "localhost").strip(),
        smtp_port=_parse_int(os.getenv("SMTP_PORT"), 587),
        smtp_username=os.getenv("SMTP_USERNAME", "").strip(),
        smtp_password=os.getenv("SMTP_PASSWORD", ""),
        smtp_use_tls=_parse_bool(os.getenv("SMTP_USE_TLS"), True),
        smtp_from_email=os.getenv("SMTP_FROM_EMAIL", "noreply@moneyx.example.com").strip(),
        email_provider=email_provider,
        resend_api_key=os.getenv("RESEND_API_KEY", "").strip(),
        scheduler_enabled=_parse_bool(os.getenv("SCHEDULER_ENABLED"), True),
        rollover_timezone=os.getenv("ROLLOVER_TIMEZONE", "UTC").strip(),
    )
