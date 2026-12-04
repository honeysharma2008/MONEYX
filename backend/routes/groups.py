"""Group creation, viewing, leaving, and closure endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from schemas.group import (
    CloseGroupResponse,
    CreateGroupRequest,
    GroupDetailResponse,
    GroupSummaryResponse,
    LeaveGroupResponse,
)
from security.authentication import get_current_user
from security.rate_limiter import get_client_ip
from services.group_service import (
    close_group,
    create_group,
    get_group_detail,
    leave_group,
    list_user_groups,
)

router = APIRouter(prefix="/groups", tags=["Groups"])


@router.post("", response_model=GroupSummaryResponse, status_code=status.HTTP_201_CREATED)
def create_new_group(
    payload: CreateGroupRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GroupSummaryResponse:
    return create_group(
        db,
        owner_id=current_user.id,
        name=payload.name,
        description=payload.description,
        currency=payload.currency,
        ip_address=get_client_ip(request),
    )


@router.get("", response_model=list[GroupSummaryResponse])
def get_my_groups(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[GroupSummaryResponse]:
    return list_user_groups(db, user_id=current_user.id)


@router.get("/{group_id}", response_model=GroupDetailResponse)
def get_group(
    group_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GroupDetailResponse:
    return get_group_detail(db, group_id=group_id, user_id=current_user.id)


@router.post("/{group_id}/leave", response_model=LeaveGroupResponse)
def leave_existing_group(
    group_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LeaveGroupResponse:
    return leave_group(
        db,
        group_id=group_id,
        user_id=current_user.id,
        ip_address=get_client_ip(request),
    )


@router.post("/{group_id}/close", response_model=CloseGroupResponse)
def close_existing_group(
    group_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CloseGroupResponse:
    return close_group(
        db,
        group_id=group_id,
        actor_id=current_user.id,
        ip_address=get_client_ip(request),
    )
