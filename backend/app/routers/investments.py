from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.routers.auth import require_unlocked
from app.services.analytics import compute_investments_overview

router = APIRouter(
    prefix="/api/investments",
    tags=["investments"],
    dependencies=[Depends(require_unlocked)],
)


@router.get("/overview")
def investments_overview(
    display_currency: str = Query(default="USD"),
    currency_filter: str | None = Query(default=None),
    months: int = Query(default=6, ge=0, le=120),
    account_id: uuid.UUID | None = Query(default=None),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    return compute_investments_overview(
        db,
        display_currency=display_currency.upper(),
        currency_filter=currency_filter,
        months=months,
        account_id=account_id,
        start_date=start_date,
        end_date=end_date,
    )
