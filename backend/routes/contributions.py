"""Group contribution endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from schemas.contribution import ContributionResponse, CreateContributionRequest
from security.authentication import get_current_user
from security.rate_limiter import get_client_ip
from services.budget_service import add_contribution, list_contributions

router = APIRouter(prefix="/groups/{group_id}/contributions", tags=["Contributions"])


@router.post("", response_model=ContributionResponse, status_code=status.HTTP_201_CREATED)
def create_contribution(
    group_id: uuid.UUID,
    payload: CreateContributionRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ContributionResponse:
    return add_contribution(
        db,
        group_id=group_id,
        user_id=current_user.id,
        amount=payload.amount,
        note=payload.note,
        contribution_date=payload.contribution_date,
        idempotency_key=payload.idempotency_key,
        ip_address=get_client_ip(request),
    )


@router.get("", response_model=list[ContributionResponse])
def get_contributions(
    group_id: uuid.UUID,
    year: int | None = Query(default=None, ge=2000, le=2100),
    month: int | None = Query(default=None, ge=1, le=12),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ContributionResponse]:
    return list_contributions(
        db,
        group_id=group_id,
        user_id=current_user.id,
        year=year,
        month=month,
    )
