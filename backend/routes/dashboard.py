"""Dashboard and monthly financial report endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from schemas.budget import DashboardResponse, MonthlyReportResponse
from security.authentication import get_current_user
from services.budget_service import build_dashboard, build_monthly_report

router = APIRouter(prefix="/groups/{group_id}", tags=["Dashboard & Reports"])


@router.get("/dashboard", response_model=DashboardResponse)
def group_dashboard(
    group_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DashboardResponse:
    return build_dashboard(db, group_id=group_id, user_id=current_user.id)


@router.get("/reports/monthly", response_model=MonthlyReportResponse)
def monthly_report(
    group_id: uuid.UUID,
    year: int | None = Query(default=None, ge=2000, le=2100),
    month: int | None = Query(default=None, ge=1, le=12),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MonthlyReportResponse:
    return build_monthly_report(
        db,
        group_id=group_id,
        user_id=current_user.id,
        year=year,
        month=month,
    )
