from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import FxRate


class FxConverter:
    """Offline currency converter backed by the local `fx_rates` table."""

    def __init__(self, db: Session):
        self.db = db
        self._rates: list[FxRate] = list(
            db.scalars(
                select(FxRate).order_by(desc(FxRate.rate_date))
            ).all()
        )

    def get_usd_to_inr(self, on_date: date | None = None) -> Decimal:
        target = on_date or date.today()
        # Find most recent rate on or before target date
        for row in self._rates:
            if row.base_currency == "USD" and row.quote_currency == "INR" and row.rate_date <= target:
                return Decimal(row.rate)
        # Otherwise use oldest available or configured default
        usd_inr = [r for r in self._rates if r.base_currency == "USD" and r.quote_currency == "INR"]
        if usd_inr:
            return Decimal(usd_inr[-1].rate)
        return Decimal(settings.default_usd_to_inr_rate)

    def convert(
        self,
        amount: Decimal | float | int,
        from_currency: str,
        to_currency: str,
        on_date: date | None = None,
    ) -> Decimal:
        amt = Decimal(str(amount))
        src = (from_currency or "USD").upper()
        dst = (to_currency or "USD").upper()
        if src == dst:
            return amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        rate = self.get_usd_to_inr(on_date)
        if src == "USD" and dst == "INR":
            return (amt * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if src == "INR" and dst == "USD":
            return (amt / rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # Fallback: check direct pair in local table
        target = on_date or date.today()
        for row in self._rates:
            if row.base_currency == src and row.quote_currency == dst and row.rate_date <= target:
                return (amt * Decimal(row.rate)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
