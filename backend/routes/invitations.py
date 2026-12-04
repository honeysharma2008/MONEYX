"""Group invitation creation, listing, joining, and revocation endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from config import get_settings
from database import get_db
from models.user import User
from schemas.group import GroupSummaryResponse
from schemas.invitation import (
    CreateInvitationRequest,
    InvitationCreatedResponse,
    InvitationSummaryResponse,
    JoinByInvitationRequest,
)
from security.authentication import get_current_user
from security.rate_limiter import get_client_ip, rate_limiter
from services.group_service import (
    create_invitation,
    join_by_invitation,
    list_invitations,
    revoke_invitation,
)

router = APIRouter(tags=["Invitations"])


@router.post(
    "/groups/{group_id}/invitations",
    response_model=InvitationCreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_group_invitation(
    group_id: uuid.UUID,
    payload: CreateInvitationRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InvitationCreatedResponse:
    settings = get_settings()
    ip = get_client_ip(request)
    rate_limiter.check(
        f"invite_create:user:{current_user.id}",
        settings.invite_rate_limit_max_attempts,
        settings.invite_rate_limit_window_seconds,
    )
    return create_invitation(
        db,
        group_id=group_id,
        actor_id=current_user.id,
        invited_email=payload.invited_email,
        max_uses=payload.max_uses,
        expires_in_hours=payload.expires_in_hours,
        ip_address=ip,
    )


@router.get("/groups/{group_id}/invitations", response_model=list[InvitationSummaryResponse])
def get_group_invitations(
    group_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[InvitationSummaryResponse]:
    return list_invitations(db, group_id=group_id, actor_id=current_user.id)


@router.post("/invitations/join", response_model=GroupSummaryResponse)
def join_group(
    payload: JoinByInvitationRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GroupSummaryResponse:
    settings = get_settings()
    ip = get_client_ip(request)
    rate_limiter.check(
        f"invite_join:user:{current_user.id}",
        settings.invite_rate_limit_max_attempts,
        settings.invite_rate_limit_window_seconds,
    )
    return join_by_invitation(
        db,
        invite_code=payload.invite_code,
        user=current_user,
        ip_address=ip,
    )


@router.post("/invitations/{invitation_id}/revoke", response_model=InvitationSummaryResponse)
def revoke_group_invitation(
    invitation_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InvitationSummaryResponse:
    return revoke_invitation(
        db,
        invitation_id=invitation_id,
        actor_id=current_user.id,
        ip_address=get_client_ip(request),
    )
