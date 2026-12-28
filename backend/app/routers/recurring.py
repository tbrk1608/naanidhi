from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import asc, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, Category, RecurringSeries
from app.routers.auth import require_unlocked
from app.schemas import RecurringSeriesOut, RecurringUpdate
from app.services.fx import FxConverter
from app.services.recurring import detect_recurring_series

router = APIRouter(prefix="/api/recurring", tags=["recurring"], dependencies=[Depends(require_unlocked)])


@router.get("", response_model=list[RecurringSeriesOut])
def list_recurring(
    display_currency: str = Query(default="USD"),
    include_dismissed: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[RecurringSeriesOut]:
    fx = FxConverter(db)
    stmt = select(RecurringSeries).order_by(asc(RecurringSeries.next_expected_date))
    if not include_dismissed:
        stmt = stmt.where(RecurringSeries.status != "dismissed")
    rows = list(db.scalars(stmt).all())
    accts = {a.id: a.name for a in db.scalars(select(Account)).all()}
    cats = {c.id: c.name for c in db.scalars(select(Category)).all()}
    disp_curr = display_currency.upper()

    return [
        RecurringSeriesOut(
            id=r.id,
            account_id=r.account_id,
            account_name=accts.get(r.account_id) if r.account_id else None,
            category_id=r.category_id,
            category_name=cats.get(r.category_id) if r.category_id else None,
            merchant_name=r.merchant_name,
            merchant_pattern=r.merchant_pattern,
            cadence=r.cadence,
            expected_amount=r.expected_amount,
            previous_amount=r.previous_amount,
            display_amount=fx.convert(r.expected_amount, r.currency, disp_curr),
            currency=r.currency,
            display_currency=disp_curr,
            last_seen_date=r.last_seen_date,
            next_expected_date=r.next_expected_date,
            status=r.status,
            confidence=r.confidence,
            price_delta=(
                (r.expected_amount - r.previous_amount).quantize(Decimal("0.01"))
                if r.previous_amount is not None
                else None
            ),
        )
        for r in rows
    ]


@router.post("/detect")
def run_recurring_detection(db: Session = Depends(get_db)) -> dict[str, int]:
    detected, removed = detect_recurring_series(db, clear_existing=True)
    return {"detected_count": len(detected), "removed_count": removed}


@router.patch("/{series_id}", response_model=RecurringSeriesOut)
def update_recurring(
    series_id: uuid.UUID,
    payload: RecurringUpdate,
    display_currency: str = Query(default="USD"),
    db: Session = Depends(get_db),
) -> RecurringSeriesOut:
    r = db.get(RecurringSeries, series_id)
    if not r:
        raise HTTPException(status_code=404, detail="Recurring series not found.")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(r, k, v)
    db.commit()
    db.refresh(r)
    fx = FxConverter(db)
    disp_curr = display_currency.upper()
    acc = db.get(Account, r.account_id) if r.account_id else None
    cat = db.get(Category, r.category_id) if r.category_id else None
    return RecurringSeriesOut(
        id=r.id,
        account_id=r.account_id,
        account_name=acc.name if acc else None,
        category_id=r.category_id,
        category_name=cat.name if cat else None,
        merchant_name=r.merchant_name,
        merchant_pattern=r.merchant_pattern,
        cadence=r.cadence,
        expected_amount=r.expected_amount,
        previous_amount=r.previous_amount,
        display_amount=fx.convert(r.expected_amount, r.currency, disp_curr),
        currency=r.currency,
        display_currency=disp_curr,
        last_seen_date=r.last_seen_date,
        next_expected_date=r.next_expected_date,
        status=r.status,
        confidence=r.confidence,
        price_delta=(
            (r.expected_amount - r.previous_amount).quantize(Decimal("0.01"))
            if r.previous_amount is not None
            else None
        ),
    )
