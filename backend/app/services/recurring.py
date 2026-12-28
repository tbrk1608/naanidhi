from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import RecurringSeries, Transaction


def _normalize_merchant_key(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]", "", (name or "").lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:100]


def _classify_cadence(median_gap: float) -> tuple[str, int] | None:
    if 5 <= median_gap <= 9:
        return ("weekly", 7)
    if 12 <= median_gap <= 17:
        return ("biweekly", 14)
    if 25 <= median_gap <= 36:
        return ("monthly", 30)
    if 80 <= median_gap <= 105:
        return ("quarterly", 91)
    if 345 <= median_gap <= 385:
        return ("annual", 365)
    return None


def detect_recurring_series(db: Session) -> list[RecurringSeries]:
    """Scan non-transfer outflows to detect subscriptions, rent, utilities, and price hikes."""
    txs = list(
        db.scalars(
            select(Transaction)
            .where(
                Transaction.is_transfer.is_(False),
                Transaction.is_excluded.is_(False),
                Transaction.amount < 0,
            )
            .order_by(Transaction.posted_date.asc())
        ).all()
    )

    groups: dict[tuple[str, str], list[Transaction]] = defaultdict(list)
    for tx in txs:
        key = _normalize_merchant_key(tx.merchant_name)
        if not key or len(key) < 3:
            continue
        groups[(key, tx.currency)].append(tx)

    existing_by_pattern = {
        r.merchant_pattern: r for r in db.scalars(select(RecurringSeries)).all()
    }

    # Clear previous links so stale transactions don't stay attached after deletions/rescan
    for tx in txs:
        tx.recurring_series_id = None

    updated: list[RecurringSeries] = []
    seen_patterns: set[str] = set()
    for (pattern, currency), items in groups.items():
        if len(items) < 2:
            continue

        # Sort ascending and deduplicate same-day occurrences
        items.sort(key=lambda t: t.posted_date)
        gaps = [
            (items[i].posted_date - items[i - 1].posted_date).days
            for i in range(1, len(items))
            if (items[i].posted_date - items[i - 1].posted_date).days > 0
        ]
        if not gaps:
            continue

        med_gap = median(gaps)
        cadence_info = _classify_cadence(med_gap)
        if not cadence_info:
            continue
        cadence, period_days = cadence_info

        # Require >=3 occurrences for weekly/biweekly, >=2 for monthly+
        if cadence in ("weekly", "biweekly") and len(items) < 3:
            continue

        # Check gap regularity & amount consistency
        amounts = [abs(Decimal(t.amount)) for t in items]
        med_amt = Decimal(str(median([float(a) for a in amounts]))).quantize(Decimal("0.01"))
        if med_amt <= 0:
            continue

        # Reject highly erratic non-recurring merchants (e.g. random Amazon or grocery trips)
        amount_ratios = [abs(a - med_amt) / med_amt for a in amounts]
        consistent_ratio = sum(1 for r in amount_ratios if r <= Decimal("0.35")) / len(amount_ratios)
        if consistent_ratio < 0.70:
            continue

        gap_deviations = [abs(g - period_days) for g in gaps]
        regular_gaps = sum(1 for d in gap_deviations if d <= max(5, period_days * 0.25)) / len(gap_deviations)
        if regular_gaps < 0.65:
            continue

        latest = items[-1]
        latest_amt = abs(Decimal(latest.amount))
        # Compare latest amount against earlier baseline to flag subscription price increases
        earlier_amts = [abs(Decimal(t.amount)) for t in items[:-1]]
        prev_baseline = Decimal(str(median([float(a) for a in earlier_amts]))).quantize(Decimal("0.01"))
        price_changed = (
            len(items) >= 3
            and prev_baseline > 0
            and abs(latest_amt - prev_baseline) / prev_baseline >= Decimal("0.05")
            and abs(latest_amt - prev_baseline) >= Decimal("1.00")
        )

        next_due = latest.posted_date + timedelta(days=period_days)
        while next_due < date.today() - timedelta(days=7):
            next_due += timedelta(days=period_days)

        confidence = round(min(0.99, 0.55 + 0.25 * consistent_ratio + 0.20 * regular_gaps), 2)
        unique_pattern = f"{pattern}:{currency}"
        seen_patterns.add(unique_pattern)
        series = existing_by_pattern.get(unique_pattern)

        if series:
            if series.status == "dismissed":
                continue
            series.merchant_name = latest.merchant_name
            series.account_id = latest.account_id
            series.category_id = latest.category_id or series.category_id
            series.cadence = cadence
            series.expected_amount = latest_amt
            series.previous_amount = prev_baseline if price_changed else series.previous_amount
            series.last_seen_date = latest.posted_date
            series.next_expected_date = next_due
            series.confidence = confidence
            if series.status != "paused":
                series.status = "price_changed" if price_changed else "active"
        else:
            series = RecurringSeries(
                account_id=latest.account_id,
                category_id=latest.category_id,
                merchant_name=latest.merchant_name,
                merchant_pattern=unique_pattern,
                cadence=cadence,
                expected_amount=latest_amt,
                previous_amount=prev_baseline if price_changed else None,
                currency=currency,
                last_seen_date=latest.posted_date,
                next_expected_date=next_due,
                status="price_changed" if price_changed else "active",
                confidence=confidence,
            )
            db.add(series)
            db.flush()

        for tx in items:
            tx.recurring_series_id = series.id
        updated.append(series)

    # Remove stale non-dismissed recurring series whose underlying transactions no longer qualify
    for pat, existing_series in existing_by_pattern.items():
        if pat in seen_patterns or existing_series.status == "dismissed":
            continue
        linked = list(
            db.scalars(
                select(Transaction).where(Transaction.recurring_series_id == existing_series.id)
            ).all()
        )
        for ltx in linked:
            ltx.recurring_series_id = None
        db.delete(existing_series)

    db.commit()
    return updated
