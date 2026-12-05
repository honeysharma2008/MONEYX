"""Group and individual savings endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from schemas.savings import (
    GroupSavingsOverviewResponse,
    SavingsAccountResponse,
    SavingsAmountRequest,
    SavingsTransactionResponse,
)
from security.authentication import get_current_user
from security.rate_limiter import get_client_ip
from services.savings_service import (
    deposit_to_savings,
    get_group_savings_overview,
    get_my_savings,
    list_savings_transactions,
    withdraw_from_savings,
)

router = APIRouter(prefix="/groups/{group_id}/savings", tags=["Savings"])


@router.get("", response_model=GroupSavingsOverviewResponse)
def group_savings(
    group_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GroupSavingsOverviewResponse:
    return get_group_savings_overview(db, group_id=group_id, user_id=current_user.id)


@router.get("/me", response_model=SavingsAccountResponse)
def my_savings_account(
    group_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SavingsAccountResponse:
    account = get_my_savings(db, group_id=group_id, user_id=current_user.id)
    return SavingsAccountResponse.model_validate(account)


@router.post("/deposit", response_model=SavingsTransactionResponse, status_code=status.HTTP_201_CREATED)
def deposit_savings(
    group_id: uuid.UUID,
    payload: SavingsAmountRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SavingsTransactionResponse:
    tx = deposit_to_savings(
        db,
        group_id=group_id,
        user_id=current_user.id,
        amount=payload.amount,
        description=payload.description,
        idempotency_key=payload.idempotency_key,
        ip_address=get_client_ip(request),
    )
    return SavingsTransactionResponse(
        id=tx.id,
        savings_account_id=tx.savings_account_id,
        group_id=tx.group_id,
        user_id=tx.user_id,
        user_full_name=current_user.full_name,
        transaction_type=tx.transaction_type,
        direction=tx.direction,
        amount=tx.amount,
        balance_after=tx.balance_after,
        description=tx.description,
        reference_id=tx.reference_id,
        created_at=tx.created_at,
    )


@router.post("/withdraw", response_model=SavingsTransactionResponse, status_code=status.HTTP_201_CREATED)
def withdraw_savings(
    group_id: uuid.UUID,
    payload: SavingsAmountRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SavingsTransactionResponse:
    tx = withdraw_from_savings(
        db,
        group_id=group_id,
        user_id=current_user.id,
        amount=payload.amount,
        description=payload.description,
        idempotency_key=payload.idempotency_key,
        ip_address=get_client_ip(request),
    )
    return SavingsTransactionResponse(
        id=tx.id,
        savings_account_id=tx.savings_account_id,
        group_id=tx.group_id,
        user_id=tx.user_id,
        user_full_name=current_user.full_name,
        transaction_type=tx.transaction_type,
        direction=tx.direction,
        amount=tx.amount,
        balance_after=tx.balance_after,
        description=tx.description,
        reference_id=tx.reference_id,
        created_at=tx.created_at,
    )


@router.get("/transactions", response_model=list[SavingsTransactionResponse])
def savings_transactions(
    group_id: uuid.UUID,
    member_id: uuid.UUID | None = Query(default=None),
    limit: int | None = Query(default=None, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SavingsTransactionResponse]:
    return list_savings_transactions(
        db,
        group_id=group_id,
        user_id=current_user.id,
        member_id=member_id,
        limit=limit,
        offset=offset,
    )
