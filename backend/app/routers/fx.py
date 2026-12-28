from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, desc, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import FxRate
from app.routers.auth import require_unlocked
from app.schemas import FxRateOut, FxRateUpsert

router = APIRouter(prefix="/api/fx", tags=["fx"], dependencies=[Depends(require_unlocked)])


@router.get("", response_model=list[FxRateOut])
def list_fx_rates(db: Session = Depends(get_db)) -> list[FxRateOut]:
    rows = list(db.scalars(select(FxRate).order_by(desc(FxRate.rate_date))).all())
    return [FxRateOut.model_validate(r) for r in rows]


@router.put("", response_model=FxRateOut)
def upsert_fx_rate(payload: FxRateUpsert, db: Session = Depends(get_db)) -> FxRateOut:
    base = payload.base_currency.upper()
    quote = payload.quote_currency.upper()
    existing = db.scalar(
        select(FxRate).where(
            and_(
                FxRate.rate_date == payload.rate_date,
                FxRate.base_currency == base,
                FxRate.quote_currency == quote,
            )
        )
    )
    if existing:
        existing.rate = payload.rate
        existing.source = payload.source
        row = existing
    else:
        row = FxRate(
            rate_date=payload.rate_date,
            base_currency=base,
            quote_currency=quote,
            rate=payload.rate,
            source=payload.source,
        )
        db.add(row)
    db.commit()
    db.refresh(row)
    return FxRateOut.model_validate(row)


@router.delete("/{rate_id}")
def delete_fx_rate(rate_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, bool]:
    row = db.get(FxRate, rate_id)
    if not row:
        raise HTTPException(status_code=404, detail="FX rate not found.")
    db.delete(row)
    db.commit()
    return {"deleted": True}
