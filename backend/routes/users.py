"""User profile and account deletion endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from schemas.auth import MessageResponse, UserPublic
from schemas.user import DeleteAccountRequest, UpdateProfileRequest
from security.authentication import clear_session_cookies, get_current_user
from security.rate_limiter import get_client_ip
from services.auth_service import delete_user_account, update_user_profile

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("/me", response_model=UserPublic)
def get_profile(current_user: User = Depends(get_current_user)) -> UserPublic:
    return UserPublic.model_validate(current_user)


@router.patch("/me", response_model=UserPublic)
def patch_profile(
    payload: UpdateProfileRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserPublic:
    updated = update_user_profile(
        db,
        user=current_user,
        full_name=payload.full_name,
        ip_address=get_client_ip(request),
    )
    return UserPublic.model_validate(updated)


@router.post("/me/delete", response_model=MessageResponse)
def delete_my_account(
    payload: DeleteAccountRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageResponse:
    delete_user_account(
        db,
        user=current_user,
        password=payload.password,
        ip_address=get_client_ip(request),
    )
    clear_session_cookies(response)
    return MessageResponse(message="Account deleted while preserving financial audit records.")
