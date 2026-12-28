from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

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


def detect_recurring_series(
    db: Session,
    clear_existing: bool = False,
) -> tuple[list[RecurringSeries], int]:
    """Scan non-transfer outflows to detect subscriptions, rent, utilities, and price hikes.

    Returns (active_or_updated_series, removed_count).
    When clear_existing=True (manual Re-scan), rebuilds all non-dismissed recurring series from
    scratch so stale/edited/deleted/transfer-categorized items are cleanly removed.
    """
    # Always unlink ALL transactions first (including transfers/excluded/edited rows)
    db.query(Transaction).update({Transaction.recurring_series_id: None})

    existing_all = list(db.scalars(select(RecurringSeries)).all())
    existing_by_pattern = {r.merchant_pattern: r for r in existing_all}
    dismissed_patterns = {r.merchant_pattern for r in existing_all if r.status == "dismissed"}
    paused_patterns = {r.merchant_pattern for r in existing_all if r.status == "paused"}

    removed_count = 0
    if clear_existing:
        for existing in existing_all:
            if existing.status != "dismissed":
                db.delete(existing)
                removed_count += 1
        db.flush()
        existing_by_pattern = {
            r.merchant_pattern: r
            for r in db.scalars(select(RecurringSeries)).all()
        }

    txs = list(
        db.scalars(
            select(Transaction)
            .where(
                Transaction.is_transfer.is_(False),
                Transaction.is_excluded.is_(False),
                Transaction.amount < 0,
            )
            .options(selectinload(Transaction.category))
            .order_by(Transaction.posted_date.asc())
        ).all()
    )

    # Exclude transactions categorized under Transfer (e.g. unpaired credit card payments)
    txs = [t for t in txs if not (t.category and t.category.group_name == "Transfer")]

    groups: dict[tuple[str, str], list[Transaction]] = defaultdict(list)
    for tx in txs:
        key = _normalize_merchant_key(tx.merchant_name)
        if not key or len(key) < 3:
            continue
        groups[(key, tx.currency)].append(tx)

    today = date.today()
    updated: list[RecurringSeries] = []
    seen_patterns: set[str] = set()

    for (pattern, currency), items in groups.items():
        if len(items) < 2:
            continue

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

        if cadence in ("weekly", "biweekly") and len(items) < 3:
            continue

        amounts = [abs(Decimal(t.amount)) for t in items]
        med_amt = Decimal(str(median([float(a) for a in amounts]))).quantize(Decimal("0.01"))
        if med_amt <= 0:
            continue

        amount_ratios = [abs(a - med_amt) / med_amt for a in amounts]
        consistent_ratio = sum(1 for r in amount_ratios if r <= Decimal("0.35")) / len(amount_ratios)
        if consistent_ratio < 0.70:
            continue

        gap_deviations = [abs(g - period_days) for g in gaps]
        regular_gaps = sum(1 for d in gap_deviations if d <= max(5, period_days * 0.25)) / len(gap_deviations)
        if regular_gaps < 0.65:
            continue

        latest = items[-1]
        # Skip stale/cancelled series that have not appeared recently
        stale_days = 450 if cadence == "annual" else max(95, int(period_days * 2.5))
        if (today - latest.posted_date).days > stale_days:
            continue

        latest_amt = abs(Decimal(latest.amount))
        earlier_amts = [abs(Decimal(t.amount)) for t in items[:-1]]
        prev_baseline = Decimal(str(median([float(a) for a in earlier_amts]))).quantize(Decimal("0.01"))
        price_changed = (
            len(items) >= 3
            and prev_baseline > 0
            and abs(latest_amt - prev_baseline) / prev_baseline >= Decimal("0.05")
            and abs(latest_amt - prev_baseline) >= Decimal("1.00")
        )

        next_due = latest.posted_date + timedelta(days=period_days)
        while next_due < today - timedelta(days=7):
            next_due += timedelta(days=period_days)

        confidence = round(min(0.99, 0.55 + 0.25 * consistent_ratio + 0.20 * regular_gaps), 2)
        unique_pattern = f"{pattern}:{currency}"
        seen_patterns.add(unique_pattern)

        if unique_pattern in dismissed_patterns:
            continue

        series = existing_by_pattern.get(unique_pattern)
        desired_status = (
            "paused"
            if unique_pattern in paused_patterns
            else ("price_changed" if price_changed else "active")
        )

        if series:
            series.merchant_name = latest.merchant_name
            series.account_id = latest.account_id
            series.category_id = latest.category_id or series.category_id
            series.cadence = cadence
            series.expected_amount = latest_amt
            series.previous_amount = prev_baseline if price_changed else series.previous_amount
            series.last_seen_date = latest.posted_date
            series.next_expected_date = next_due
            series.confidence = confidence
            series.status = desired_status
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
                status=desired_status,
                confidence=confidence,
            )
            db.add(series)
            db.flush()

        for tx in items:
            tx.recurring_series_id = series.id
        updated.append(series)

    # Remove any remaining stale recurring series (including dismissed ones with 0 matching txns left)
    for pat, existing_series in list(existing_by_pattern.items()):
        if pat in seen_patterns:
            continue
        db.delete(existing_series)
        if existing_series.status != "dismissed":
            removed_count += 1

    db.commit()
    return updated, removed_count
