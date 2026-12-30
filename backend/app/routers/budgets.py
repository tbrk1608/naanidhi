from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Budget
from app.routers.auth import require_unlocked
from app.schemas import BudgetUpsert
from app.services.analytics import compute_annual_budgets, compute_budgets_for_month

router = APIRouter(prefix="/api/budgets", tags=["budgets"], dependencies=[Depends(require_unlocked)])


@router.get("")
def get_budgets(
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    display_currency: str = Query(default="USD"),
    currency_filter: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    target_month = month or date.today().strftime("%Y-%m")
    return compute_budgets_for_month(
        db,
        month_str=target_month,
        display_currency=display_currency.upper(),
        currency_filter=currency_filter,
    )


@router.get("/annual")
def get_annual_budgets(
    year: int | None = Query(default=None, ge=2000, le=2100),
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    display_currency: str = Query(default="USD"),
    currency_filter: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    target_year = year or date.today().year
    return compute_annual_budgets(
        db,
        year=target_year,
        selected_month=month,
        display_currency=display_currency.upper(),
        currency_filter=currency_filter,
    )


@router.put("")
def upsert_budget(
    payload: BudgetUpsert,
    display_currency: str = Query(default="USD"),
    db: Session = Depends(get_db),
) -> dict:
    existing = db.scalar(
        select(Budget).where(
            and_(Budget.category_id == payload.category_id, Budget.month == payload.month)
        )
    )
    if existing:
        existing.limit_amount = payload.limit_amount
        existing.currency = payload.currency.upper()
        existing.rollover_enabled = payload.rollover_enabled
    else:
        db.add(
            Budget(
                category_id=payload.category_id,
                month=payload.month,
                limit_amount=payload.limit_amount,
                currency=payload.currency.upper(),
                rollover_enabled=payload.rollover_enabled,
            )
        )
    db.commit()
    if len(payload.month) == 4:
        return compute_annual_budgets(
            db,
            year=int(payload.month),
            display_currency=display_currency.upper(),
        )
    return compute_budgets_for_month(db, month_str=payload.month, display_currency=display_currency.upper())


@router.delete("/{budget_id}")
def delete_budget(budget_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, bool]:
    b = db.get(Budget, budget_id)
    if not b:
        raise HTTPException(status_code=404, detail="Budget not found.")
    db.delete(b)
    db.commit()
    return {"deleted": True}
