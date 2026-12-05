"""Authentication, session management, email verification, password reset, and account deletion."""

from __future__ import annotations

import html
import json
import logging
import smtplib
import uuid
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from config import Settings, get_settings
from models.group import Group
from models.group_member import GroupMember
from models.session import UserSession
from models.user import AuthToken, User
from security.password import (
    generate_secure_token,
    hash_password,
    hash_token,
    needs_rehash,
    verify_password,
)
from services import record_audit_log

logger = logging.getLogger(__name__)

# Precomputed dummy Argon2id hash to equalize timing when a login email does not exist.
_DUMMY_HASH = "$argon2id$v=19$m=19456,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
_RESEND_API_URL = "https://api.resend.com/emails"


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def validate_email_delivery_configuration(settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    if settings.email_provider == "resend":
        if not settings.resend_api_key:
            logger.error("Email delivery is not configured: RESEND_API_KEY is missing.")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Email delivery is not configured: RESEND_API_KEY is missing.",
            )
    elif settings.email_provider == "smtp":
        if not settings.smtp_enabled:
            logger.error("Email delivery is not configured: SMTP_ENABLED is false.")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Email delivery is not configured: SMTP_ENABLED is false.",
            )
        if not settings.smtp_host or settings.smtp_host == "smtp.example.com":
            logger.error("Email delivery is not configured: SMTP_HOST is a placeholder.")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Email delivery is not configured: SMTP_HOST is a placeholder.",
            )
    else:
        logger.error("Unsupported EMAIL_PROVIDER value: %s", settings.email_provider)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email delivery is not configured: EMAIL_PROVIDER must be resend or smtp.",
        )

    if (
        not settings.smtp_from_email
        or settings.smtp_from_email.lower().endswith(".example.com")
    ):
        logger.error("Email delivery is not configured: SMTP_FROM_EMAIL is a placeholder.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email delivery is not configured: set SMTP_FROM_EMAIL to your verified sender address.",
        )


def send_transactional_email(
    *,
    to_email: str,
    subject: str,
    body_text: str,
    body_html: str | None = None,
) -> None:
    """Deliver transactional mail through the configured Resend API or SMTP provider."""
    settings = get_settings()
    validate_email_delivery_configuration(settings)

    if settings.email_provider == "resend":
        payload = {
            "from": f"MoneyX <{settings.smtp_from_email}>",
            "to": [to_email],
            "subject": subject,
            "text": body_text,
        }
        if body_html is not None:
            payload["html"] = body_html
        request = Request(
            _RESEND_API_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {settings.resend_api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=15) as response:
                if not 200 <= response.status < 300:
                    logger.error(
                        "Resend rejected email with HTTP %s.",
                        response.status,
                    )
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail=f"Resend rejected the email (HTTP {response.status}).",
                    )
                response.read()
        except HTTPError as exc:
            response_body = exc.read(2048).decode("utf-8", errors="replace")
            logger.error(
                "Resend rejected email with HTTP %s: %s",
                exc.code,
                response_body,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Resend rejected the email (HTTP {exc.code}); check backend logs for provider details.",
            ) from exc
        except URLError as exc:
            logger.error("Could not connect to Resend: %s", exc.reason)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Could not connect to Resend; check backend network settings.",
            ) from exc
        except OSError as exc:
            logger.exception("Resend email request failed: %s", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Resend email request failed; check backend logs for details.",
            ) from exc
        return

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.smtp_from_email
    msg["To"] = to_email
    msg.set_content(body_text)
    if body_html is not None:
        msg.add_alternative(body_html, subtype="html")

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as server:
            if settings.smtp_use_tls:
                server.starttls()
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        logger.exception("SMTP email delivery failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SMTP email delivery failed; check backend logs for the exact provider error.",
        ) from exc


def _send_verification_email(user: User, raw_token: str, settings) -> None:
    verify_url = (
        f"{settings.frontend_base_url.rstrip('/')}/verify-email.html"
        f"?token={raw_token}"
    )
    safe_name = html.escape(user.full_name)
    safe_url = html.escape(verify_url, quote=True)
    body_text = (
        f"Hello {user.full_name},\n\n"
        f"Verify your MoneyX email address using this secure link:\n{verify_url}\n\n"
        f"This link expires in {settings.email_verify_ttl_minutes} minutes. "
        "If you did not create this account, you can ignore this email."
    )
    body_html = f"""\
<!doctype html>
<html lang="en">
  <body style="margin:0;background:#f4f7f5;color:#18251f;font-family:Arial,sans-serif">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="padding:32px 12px">
      <tr><td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background:#fff;border-radius:16px;padding:36px">
          <tr><td>
            <p style="margin:0 0 24px;color:#16865b;font-size:14px;font-weight:bold;letter-spacing:2px">MONEYX</p>
            <h1 style="margin:0 0 16px;font-size:25px">Verify your email address</h1>
            <p style="font-size:16px;line-height:1.6">Hello {safe_name},</p>
            <p style="font-size:16px;line-height:1.6">Confirm your email to finish setting up your MoneyX account.</p>
            <p style="margin:28px 0">
              <a href="{safe_url}" style="display:inline-block;border-radius:8px;background:#16865b;color:#fff;padding:14px 22px;text-decoration:none;font-weight:bold">Verify email</a>
            </p>
            <p style="font-size:14px;line-height:1.6;color:#59665f">This secure link expires in {settings.email_verify_ttl_minutes} minutes. If you did not create this account, you can ignore this email.</p>
            <p style="font-size:12px;line-height:1.6;color:#78837d">If the button does not work, copy this link into your browser:<br><a href="{safe_url}" style="color:#16865b">{safe_url}</a></p>
          </td></tr>
        </table>
      </td></tr>
    </table>
  </body>
</html>"""
    send_transactional_email(
        to_email=user.email,
        subject="Verify your MoneyX email address",
        body_text=body_text,
        body_html=body_html,
    )


def _issue_auth_token(
    db: Session,
    *,
    user_id: uuid.UUID,
    token_type: str,
    ttl_minutes: int,
) -> str:
    now = datetime.now(timezone.utc)
    db.execute(
        update(AuthToken)
        .where(
            AuthToken.user_id == user_id,
            AuthToken.token_type == token_type,
            AuthToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    raw_token = generate_secure_token(32)
    token_record = AuthToken(
        user_id=user_id,
        token_type=token_type,
        token_hash=hash_token(raw_token),
        expires_at=now + timedelta(minutes=ttl_minutes),
    )
    db.add(token_record)
    return raw_token


def register_user(
    db: Session,
    *,
    full_name: str,
    email: str,
    password: str,
    ip_address: str | None = None,
) -> tuple[User, str]:
    settings = get_settings()
    validate_email_delivery_configuration(settings)
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        full_name=full_name,
        email=email,
        password_hash=hash_password(password),
        email_verified=False,
        is_active=True,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        if db.scalar(select(User.id).where(User.email == email)) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            ) from None
        raise

    raw_token = _issue_auth_token(
        db,
        user_id=user.id,
        token_type="email_verification",
        ttl_minutes=settings.email_verify_ttl_minutes,
    )
    record_audit_log(
        db,
        action="user.register",
        entity_type="user",
        entity_id=user.id,
        actor_id=user.id,
        after_state={"email": user.email, "full_name": user.full_name},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(user)

    _send_verification_email(user, raw_token, settings)
    return user, raw_token


def verify_email_token(
    db: Session,
    *,
    raw_token: str,
    ip_address: str | None = None,
) -> User:
    token_hash_val = hash_token(raw_token)
    token_row = db.scalar(
        select(AuthToken)
        .where(
            AuthToken.token_hash == token_hash_val,
            AuthToken.token_type == "email_verification",
        )
        .with_for_update()
    )
    now = datetime.now(timezone.utc)
    if (
        token_row is None
        or token_row.used_at is not None
        or _ensure_utc(token_row.expires_at) <= now
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification token.",
        )

    user = db.scalar(select(User).where(User.id == token_row.user_id).with_for_update())
    if user is None or not user.is_active or user.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification token.",
        )

    token_row.used_at = now
    user.email_verified = True
    record_audit_log(
        db,
        action="user.email_verified",
        entity_type="user",
        entity_id=user.id,
        actor_id=user.id,
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(user)
    return user


def resend_verification_email(
    db: Session,
    *,
    email: str,
) -> str | None:
    settings = get_settings()
    validate_email_delivery_configuration(settings)
    user = db.scalar(select(User).where(User.email == email))
    if (
        user is None
        or not user.is_active
        or user.deleted_at is not None
        or user.email_verified
    ):
        return None

    raw_token = _issue_auth_token(
        db,
        user_id=user.id,
        token_type="email_verification",
        ttl_minutes=settings.email_verify_ttl_minutes,
    )
    db.commit()

    _send_verification_email(user, raw_token, settings)
    return raw_token


def login_user(
    db: Session,
    *,
    email: str,
    password: str,
    user_agent: str | None,
    ip_address: str | None,
) -> tuple[User, UserSession, str]:
    settings = get_settings()
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not user.is_active or user.deleted_at is not None:
        verify_password(password, _DUMMY_HASH)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not verify_password(password, user.password_hash):
        record_audit_log(
            db,
            action="user.login_failed",
            entity_type="user",
            entity_id=user.id,
            actor_id=user.id,
            ip_address=ip_address,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email address is not verified. Please verify your email before logging in.",
        )

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)

    now = datetime.now(timezone.utc)
    raw_session_token = generate_secure_token(48)
    csrf_token = generate_secure_token(32)
    user_session = UserSession(
        user_id=user.id,
        session_token_hash=hash_token(raw_session_token),
        csrf_token=csrf_token,
        user_agent=(user_agent or "")[:255] or None,
        ip_address=ip_address,
        expires_at=now + timedelta(hours=settings.session_ttl_hours),
        last_seen_at=now,
    )
    db.add(user_session)
    db.flush()

    record_audit_log(
        db,
        action="user.login",
        entity_type="session",
        entity_id=user_session.id,
        actor_id=user.id,
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(user_session)
    return user, user_session, raw_session_token


def logout_session(
    db: Session,
    *,
    user: User,
    user_session: UserSession,
    ip_address: str | None = None,
) -> None:
    now = datetime.now(timezone.utc)
    user_session.revoked_at = now
    record_audit_log(
        db,
        action="user.logout",
        entity_type="session",
        entity_id=user_session.id,
        actor_id=user.id,
        ip_address=ip_address,
    )
    db.commit()


def list_active_sessions(db: Session, *, user_id: uuid.UUID) -> list[UserSession]:
    now = datetime.now(timezone.utc)
    stmt = (
        select(UserSession)
        .where(
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
        )
        .order_by(UserSession.created_at.desc())
    )
    return list(db.scalars(stmt).all())


def revoke_user_session(
    db: Session,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    ip_address: str | None = None,
) -> None:
    target = db.scalar(
        select(UserSession).where(
            UserSession.id == session_id,
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
        )
    )
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found.",
        )
    target.revoked_at = datetime.now(timezone.utc)
    record_audit_log(
        db,
        action="user.session_revoked",
        entity_type="session",
        entity_id=target.id,
        actor_id=user_id,
        ip_address=ip_address,
    )
    db.commit()


def request_password_reset(
    db: Session,
    *,
    email: str,
    ip_address: str | None = None,
) -> str | None:
    settings = get_settings()
    validate_email_delivery_configuration(settings)
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not user.is_active or user.deleted_at is not None:
        return None

    raw_token = _issue_auth_token(
        db,
        user_id=user.id,
        token_type="password_reset",
        ttl_minutes=settings.password_reset_ttl_minutes,
    )
    record_audit_log(
        db,
        action="user.password_reset_requested",
        entity_type="user",
        entity_id=user.id,
        actor_id=user.id,
        ip_address=ip_address,
    )
    db.commit()

    reset_url = (
        f"{settings.frontend_base_url.rstrip('/')}/reset-password.html"
        f"?token={raw_token}"
    )
    send_transactional_email(
        to_email=user.email,
        subject="Reset your MoneyX password",
        body_text=(
            f"Hello {user.full_name},\n\n"
            f"Reset your password using this single-use link:\n{reset_url}\n\n"
            f"This link expires in {settings.password_reset_ttl_minutes} minutes."
        ),
    )
    return raw_token


def reset_password_with_token(
    db: Session,
    *,
    raw_token: str,
    new_password: str,
    ip_address: str | None = None,
) -> None:
    token_hash_val = hash_token(raw_token)
    token_row = db.scalar(
        select(AuthToken)
        .where(
            AuthToken.token_hash == token_hash_val,
            AuthToken.token_type == "password_reset",
        )
        .with_for_update()
    )
    now = datetime.now(timezone.utc)
    if (
        token_row is None
        or token_row.used_at is not None
        or _ensure_utc(token_row.expires_at) <= now
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    user = db.scalar(select(User).where(User.id == token_row.user_id).with_for_update())
    if user is None or not user.is_active or user.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    token_row.used_at = now
    user.password_hash = hash_password(new_password)

    # Revoke all active sessions on password reset.
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    record_audit_log(
        db,
        action="user.password_reset",
        entity_type="user",
        entity_id=user.id,
        actor_id=user.id,
        ip_address=ip_address,
    )
    db.commit()


def change_password(
    db: Session,
    *,
    user: User,
    current_session_id: uuid.UUID,
    current_password: str,
    new_password: str,
    ip_address: str | None = None,
) -> None:
    if not verify_password(current_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    now = datetime.now(timezone.utc)
    user.password_hash = hash_password(new_password)
    # Revoke all other active sessions across devices.
    db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == user.id,
            UserSession.id != current_session_id,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    record_audit_log(
        db,
        action="user.password_changed",
        entity_type="user",
        entity_id=user.id,
        actor_id=user.id,
        ip_address=ip_address,
    )
    db.commit()


def update_user_profile(
    db: Session,
    *,
    user: User,
    full_name: str,
    ip_address: str | None = None,
) -> User:
    before = {"full_name": user.full_name}
    user.full_name = full_name
    record_audit_log(
        db,
        action="user.profile_updated",
        entity_type="user",
        entity_id=user.id,
        actor_id=user.id,
        before_state=before,
        after_state={"full_name": full_name},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(user)
    return user


def delete_user_account(
    db: Session,
    *,
    user: User,
    password: str,
    ip_address: str | None = None,
) -> None:
    """Soft-delete user account while retaining immutable financial history."""
    from services.group_service import close_group, leave_group

    if not verify_password(password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password verification failed.",
        )

    active_memberships = list(
        db.scalars(
            select(GroupMember)
            .join(Group, Group.id == GroupMember.group_id)
            .where(
                GroupMember.user_id == user.id,
                GroupMember.status == "active",
                Group.status == "active",
            )
        ).all()
    )

    for membership in active_memberships:
        if membership.role == "owner":
            other_active_count = len(
                db.scalars(
                    select(GroupMember).where(
                        GroupMember.group_id == membership.group_id,
                        GroupMember.user_id != user.id,
                        GroupMember.status == "active",
                    )
                ).all()
            )
            if other_active_count > 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="You own an active group with other members. Close the group before deleting your account.",
                )
            close_group(
                db,
                group_id=membership.group_id,
                actor_id=user.id,
                ip_address=ip_address,
            )
        else:
            leave_group(
                db,
                group_id=membership.group_id,
                user_id=user.id,
                ip_address=ip_address,
            )

    now = datetime.now(timezone.utc)
    before = {"email": user.email, "full_name": user.full_name, "is_active": user.is_active}
    user.is_active = False
    user.deleted_at = now
    user.email = f"deleted_{user.id}@deleted.moneyx.local"
    user.full_name = "Deleted User"
    user.password_hash = "!DELETED!"

    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.execute(
        update(AuthToken)
        .where(AuthToken.user_id == user.id, AuthToken.used_at.is_(None))
        .values(used_at=now)
    )
    record_audit_log(
        db,
        action="user.account_deleted",
        entity_type="user",
        entity_id=user.id,
        actor_id=user.id,
        before_state={"is_active": before["is_active"]},
        after_state={"is_active": False, "deleted_at": now.isoformat()},
        ip_address=ip_address,
    )
    db.commit()
