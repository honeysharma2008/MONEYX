"""Authentication, session, email verification, and password reset endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from config import get_settings
from database import get_db
from schemas.auth import (
    AuthSessionResponse,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    SessionInfoResponse,
    UserPublic,
    VerifyEmailRequest,
)
from security.authentication import (
    AuthenticatedContext,
    clear_session_cookies,
    get_current_auth,
    set_session_cookies,
)
from security.rate_limiter import get_client_ip, rate_limiter
from services.auth_service import (
    change_password,
    list_active_sessions,
    login_user,
    logout_session,
    register_user,
    request_password_reset,
    resend_verification_email,
    reset_password_with_token,
    revoke_user_session,
    verify_email_token,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> UserPublic:
    settings = get_settings()
    ip = get_client_ip(request)
    rate_limiter.check(
        f"register:ip:{ip}",
        settings.auth_rate_limit_max_attempts,
        settings.auth_rate_limit_window_seconds,
    )
    user, _ = register_user(
        db,
        full_name=payload.full_name,
        email=payload.email,
        password=payload.password,
        ip_address=ip,
    )
    return UserPublic.model_validate(user)


@router.post("/login", response_model=AuthSessionResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthSessionResponse:
    settings = get_settings()
    ip = get_client_ip(request)
    rate_limiter.check(
        f"login:ip:{ip}",
        settings.login_rate_limit_max_attempts,
        settings.login_rate_limit_window_seconds,
    )
    rate_limiter.check(
        f"login:email:{payload.email}",
        settings.login_rate_limit_max_attempts,
        settings.login_rate_limit_window_seconds,
    )
    user, user_session, raw_session_token = login_user(
        db,
        email=payload.email,
        password=payload.password,
        user_agent=request.headers.get("user-agent"),
        ip_address=ip,
    )
    set_session_cookies(response, raw_session_token, user_session.csrf_token)
    return AuthSessionResponse(
        user=UserPublic.model_validate(user),
        csrf_token=user_session.csrf_token,
        session_id=user_session.id,
        expires_at=user_session.expires_at,
    )


@router.post("/logout", response_model=MessageResponse)
def logout(
    request: Request,
    response: Response,
    auth: AuthenticatedContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> MessageResponse:
    logout_session(
        db,
        user=auth.user,
        user_session=auth.session,
        ip_address=get_client_ip(request),
    )
    clear_session_cookies(response)
    return MessageResponse(message="Logged out successfully.")


@router.post("/verify-email", response_model=MessageResponse)
def verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> MessageResponse:
    settings = get_settings()
    ip = get_client_ip(request)
    rate_limiter.check(
        f"verify_email:ip:{ip}",
        settings.auth_rate_limit_max_attempts,
        settings.auth_rate_limit_window_seconds,
    )
    verify_email_token(db, raw_token=payload.token, ip_address=ip)
    return MessageResponse(message="Email verified successfully. You can now log in.")


@router.post("/resend-verification", response_model=MessageResponse)
def resend_verification(
    payload: ResendVerificationRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> MessageResponse:
    settings = get_settings()
    ip = get_client_ip(request)
    rate_limiter.check(
        f"resend_verify:ip:{ip}",
        settings.auth_rate_limit_max_attempts,
        settings.auth_rate_limit_window_seconds,
    )
    resend_verification_email(db, email=payload.email)
    return MessageResponse(
        message="If an unverified account exists for that email, a verification link has been sent."
    )


@router.post("/forgot-password", response_model=MessageResponse)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> MessageResponse:
    settings = get_settings()
    ip = get_client_ip(request)
    rate_limiter.check(
        f"forgot_pw:ip:{ip}",
        settings.auth_rate_limit_max_attempts,
        settings.auth_rate_limit_window_seconds,
    )
    request_password_reset(db, email=payload.email, ip_address=ip)
    return MessageResponse(
        message="If an account exists for that email, a password reset link has been sent."
    )


@router.post("/reset-password", response_model=MessageResponse)
def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> MessageResponse:
    settings = get_settings()
    ip = get_client_ip(request)
    rate_limiter.check(
        f"reset_pw:ip:{ip}",
        settings.auth_rate_limit_max_attempts,
        settings.auth_rate_limit_window_seconds,
    )
    reset_password_with_token(
        db,
        raw_token=payload.token,
        new_password=payload.new_password,
        ip_address=ip,
    )
    return MessageResponse(message="Password has been reset. Please log in again.")


@router.post("/change-password", response_model=MessageResponse)
def change_current_password(
    payload: ChangePasswordRequest,
    request: Request,
    auth: AuthenticatedContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> MessageResponse:
    change_password(
        db,
        user=auth.user,
        current_session_id=auth.session.id,
        current_password=payload.current_password,
        new_password=payload.new_password,
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message="Password updated successfully.")


@router.get("/me", response_model=AuthSessionResponse)
def get_me(auth: AuthenticatedContext = Depends(get_current_auth)) -> AuthSessionResponse:
    return AuthSessionResponse(
        user=UserPublic.model_validate(auth.user),
        csrf_token=auth.session.csrf_token,
        session_id=auth.session.id,
        expires_at=auth.session.expires_at,
    )


@router.get("/sessions", response_model=list[SessionInfoResponse])
def get_sessions(
    auth: AuthenticatedContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> list[SessionInfoResponse]:
    sessions = list_active_sessions(db, user_id=auth.user.id)
    return [
        SessionInfoResponse(
            id=s.id,
            user_agent=s.user_agent,
            ip_address=s.ip_address,
            last_seen_at=s.last_seen_at,
            expires_at=s.expires_at,
            created_at=s.created_at,
            is_current=(s.id == auth.session.id),
        )
        for s in sessions
    ]


@router.delete("/sessions/{session_id}", response_model=MessageResponse)
def revoke_session(
    session_id: uuid.UUID,
    request: Request,
    auth: AuthenticatedContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> MessageResponse:
    revoke_user_session(
        db,
        user_id=auth.user.id,
        session_id=session_id,
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message="Session revoked.")
