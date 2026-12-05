"""Expense recording, filtering, searching, and reversal endpoints."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from schemas.expense import CreateExpenseRequest, ExpenseResponse, ReverseExpenseRequest
from security.authentication import get_current_user
from security.rate_limiter import get_client_ip
from services.expense_service import (
    create_expense,
    get_expense_detail,
    list_expenses,
    reverse_expense,
)

router = APIRouter(prefix="/groups/{group_id}/expenses", tags=["Expenses"])


@router.post("", response_model=ExpenseResponse, status_code=status.HTTP_201_CREATED)
def add_group_expense(
    group_id: uuid.UUID,
    payload: CreateExpenseRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ExpenseResponse:
    return create_expense(
        db,
        group_id=group_id,
        user_id=current_user.id,
        amount=payload.amount,
        category=payload.category,
        description=payload.description,
        payment_source=payload.payment_source,
        expense_date=payload.expense_date,
        idempotency_key=payload.idempotency_key,
        ip_address=get_client_ip(request),
    )


@router.get("", response_model=list[ExpenseResponse])
def get_group_expenses(
    group_id: uuid.UUID,
    category: str | None = Query(default=None, max_length=64),
    member_id: uuid.UUID | None = Query(default=None),
    payment_source: Literal["monthly_budget", "personal_savings"] | None = Query(default=None),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    year: int | None = Query(default=None, ge=2000, le=2100),
    month: int | None = Query(default=None, ge=1, le=12),
    search: str | None = Query(default=None, max_length=200),
    mine_only: bool = Query(default=False),
    limit: int | None = Query(default=None, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ExpenseResponse]:
    return list_expenses(
        db,
        group_id=group_id,
        user_id=current_user.id,
        category=category,
        member_id=member_id,
        payment_source=payment_source,
        start_date=start_date,
        end_date=end_date,
        year=year,
        month=month,
        search=search,
        mine_only=mine_only,
        limit=limit,
        offset=offset,
    )


@router.get("/{expense_id}", response_model=ExpenseResponse)
def get_single_expense(
    group_id: uuid.UUID,
    expense_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ExpenseResponse:
    return get_expense_detail(
        db,
        group_id=group_id,
        expense_id=expense_id,
        user_id=current_user.id,
    )


@router.post("/{expense_id}/reverse", response_model=ExpenseResponse)
def reverse_group_expense(
    group_id: uuid.UUID,
    expense_id: uuid.UUID,
    payload: ReverseExpenseRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ExpenseResponse:
    return reverse_expense(
        db,
        group_id=group_id,
        expense_id=expense_id,
        actor_id=current_user.id,
        reason=payload.reason,
        ip_address=get_client_ip(request),
    )
