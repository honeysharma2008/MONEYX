"""Server-side session cookie authentication and CSRF verification dependencies."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from config import get_settings
from database import get_db
from fastapi import Depends, HTTPException, Request, Response, status
from models.session import UserSession
from models.user import User
from sqlalchemy import select
from sqlalchemy.orm import Session

from security.password import constant_time_compare, hash_token

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass(frozen=True)
class AuthenticatedContext:
    user: User
    session: UserSession


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def set_session_cookies(
    response: Response, raw_session_token: str, csrf_token: str
) -> None:
    settings = get_settings()
    max_age = settings.session_ttl_hours * 3600

    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_session_token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        domain=settings.cookie_domain,
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        domain=settings.cookie_domain,
        path="/",
    )


def clear_session_cookies(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=settings.session_cookie_name,
        domain=settings.cookie_domain,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )
    response.delete_cookie(
        key=settings.csrf_cookie_name,
        domain=settings.cookie_domain,
        path="/",
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )


def get_current_auth(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
) -> AuthenticatedContext:
    settings = get_settings()
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )

    token_hash = hash_token(raw_token)
    stmt = (
        select(UserSession, User)
        .join(User, User.id == UserSession.user_id)
        .where(UserSession.session_token_hash == token_hash)
    )
    row = db.execute(stmt).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session.",
        )

    user_session, user = row
    now = datetime.now(UTC)
    if user_session.revoked_at is not None or _ensure_utc(user_session.expires_at) <= now:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has expired or been revoked.",
        )

    if not user.is_active or user.deleted_at is not None or not user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is inactive or unverified.",
        )

    if request.method.upper() in _UNSAFE_METHODS:
        csrf_header = request.headers.get("x-csrf-token", "")
        if not csrf_header or not constant_time_compare(csrf_header, user_session.csrf_token):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF validation failed.",
            )

    last_seen = _ensure_utc(user_session.last_seen_at)
    if now - last_seen > timedelta(minutes=5):
        user_session.last_seen_at = now
        db.commit()

    return AuthenticatedContext(user=user, session=user_session)


def get_current_user(
    auth: AuthenticatedContext = Depends(get_current_auth),  # noqa: B008
) -> User:
    return auth.user
