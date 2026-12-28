from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.routers.auth import require_unlocked
from app.services.analytics import compute_cash_flow, compute_dashboard_overview

router = APIRouter(prefix="/api/analytics", tags=["analytics"], dependencies=[Depends(require_unlocked)])


@router.get("/overview")
def dashboard_overview(
    display_currency: str = Query(default="USD"),
    currency_filter: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    return compute_dashboard_overview(
        db,
        display_currency=display_currency.upper(),
        currency_filter=currency_filter,
    )


@router.get("/cash-flow")
def cash_flow(
    months: int = Query(default=6, ge=1, le=24),
    target_month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    display_currency: str = Query(default="USD"),
    currency_filter: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    return compute_cash_flow(
        db,
        months=months,
        display_currency=display_currency.upper(),
        currency_filter=currency_filter,
        target_month=target_month,
    )
