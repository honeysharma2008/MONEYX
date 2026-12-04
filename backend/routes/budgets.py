"""Monthly budget viewing endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from schemas.budget import MonthlyBudgetResponse
from security.authentication import get_current_user
from services.budget_service import get_budget_history, get_current_budget

router = APIRouter(prefix="/groups/{group_id}/budgets", tags=["Budgets"])


@router.get("/current", response_model=MonthlyBudgetResponse)
def current_monthly_budget(
    group_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MonthlyBudgetResponse:
    return get_current_budget(db, group_id=group_id, user_id=current_user.id)


@router.get("/history", response_model=list[MonthlyBudgetResponse])
def monthly_budget_history(
    group_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[MonthlyBudgetResponse]:
    return get_budget_history(db, group_id=group_id, user_id=current_user.id)
