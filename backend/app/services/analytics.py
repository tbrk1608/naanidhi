from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, desc, select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    Account,
    BalanceSnapshot,
    Budget,
    Category,
    Institution,
    RecurringSeries,
    Transaction,
)
from app.services.fx import FxConverter


def _month_bounds(month_str: str) -> tuple[date, date]:
    year, month = map(int, month_str.split("-"))
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def _prev_month_str(month_str: str) -> str:
    year, month = map(int, month_str.split("-"))
    month -= 1
    if month <= 0:
        month = 12
        year -= 1
    return f"{year:04d}-{month:02d}"


def _effective_tx_parts(
    tx: Transaction,
    fx: FxConverter,
    display_currency: str,
) -> list[tuple[Any, Decimal]]:
    """Return list of (category_id, signed_display_amount) respecting transaction splits."""
    if tx.splits:
        return [
            (
                sp.category_id or tx.category_id,
                fx.convert(sp.amount, tx.currency, display_currency, tx.posted_date),
            )
            for sp in tx.splits
        ]
    return [
        (
            tx.category_id,
            fx.convert(tx.amount, tx.currency, display_currency, tx.posted_date),
        )
    ]


def compute_net_worth(
    db: Session,
    display_currency: str = "USD",
    currency_filter: str | None = None,
    months: int = 6,
) -> dict[str, Any]:
    fx = FxConverter(db)
    accounts = list(
        db.scalars(
            select(Account)
            .where(Account.include_in_net_worth.is_(True), Account.is_hidden.is_(False))
            .options(selectinload(Account.institution))
        ).all()
    )
    if currency_filter and currency_filter.upper() != "ALL":
        accounts = [a for a in accounts if a.currency.upper() == currency_filter.upper()]

    total_assets = Decimal("0.00")
    total_liabilities = Decimal("0.00")
    breakdown = defaultdict(lambda: Decimal("0.00"))

    for acc in accounts:
        val = fx.convert(acc.current_balance, acc.currency, display_currency)
        if acc.is_liability:
            total_liabilities += abs(val)
            breakdown[acc.type] += abs(val)
        else:
            total_assets += val
            breakdown[acc.type] += val

    net_worth = (total_assets - total_liabilities).quantize(Decimal("0.01"))

    # Historical net worth series from BalanceSnapshot
    acct_ids = [a.id for a in accounts]
    acct_map = {a.id: a for a in accounts}
    cutoff = date.today() - timedelta(days=max(31, months * 31))
    snapshots = (
        list(
            db.scalars(
                select(BalanceSnapshot)
                .where(
                    and_(
                        BalanceSnapshot.account_id.in_(acct_ids),
                        BalanceSnapshot.snapshot_date >= cutoff,
                    )
                )
                .order_by(BalanceSnapshot.snapshot_date.asc())
            ).all()
        )
        if acct_ids
        else []
    )

    unique_dates = sorted({s.snapshot_date for s in snapshots})
    if not unique_dates or unique_dates[-1] < date.today():
        unique_dates.append(date.today())

    snaps_by_acct: dict[Any, list[BalanceSnapshot]] = defaultdict(list)
    for s in snapshots:
        snaps_by_acct[s.account_id].append(s)

    history: list[dict[str, Any]] = []
    for dt in unique_dates:
        assets_d = Decimal("0.00")
        liab_d = Decimal("0.00")
        for acc_id, acc in acct_map.items():
            # Latest snapshot on or before dt, else current_balance if dt == today
            chosen = None
            for s in snaps_by_acct.get(acc_id, []):
                if s.snapshot_date <= dt:
                    chosen = s.balance
                else:
                    break
            if chosen is None:
                if dt == date.today():
                    chosen = acc.current_balance
                else:
                    continue
            val = fx.convert(chosen, acc.currency, display_currency, dt)
            if acc.is_liability:
                liab_d += abs(val)
            else:
                assets_d += val
        history.append(
            {
                "date": dt.isoformat(),
                "assets": float(assets_d.quantize(Decimal("0.01"))),
                "liabilities": float(liab_d.quantize(Decimal("0.01"))),
                "net_worth": float((assets_d - liab_d).quantize(Decimal("0.01"))),
            }
        )

    change_amount = Decimal("0.00")
    change_pct = 0.0
    if len(history) >= 2:
        first_nw = Decimal(str(history[0]["net_worth"]))
        change_amount = (net_worth - first_nw).quantize(Decimal("0.01"))
        if first_nw != 0:
            change_pct = round(float(change_amount / abs(first_nw) * 100), 2)

    return {
        "display_currency": display_currency,
        "total_assets": float(total_assets.quantize(Decimal("0.01"))),
        "total_liabilities": float(total_liabilities.quantize(Decimal("0.01"))),
        "net_worth": float(net_worth),
        "change_amount": float(change_amount),
        "change_pct": change_pct,
        "by_type": {k: float(v.quantize(Decimal("0.01"))) for k, v in breakdown.items()},
        "history": history,
    }


def compute_cash_flow(
    db: Session,
    months: int = 6,
    display_currency: str = "USD",
    currency_filter: str | None = None,
    target_month: str | None = None,
) -> dict[str, Any]:
    fx = FxConverter(db)
    today = date.today()
    month_keys: list[str] = []
    for idx in range(months - 1, -1, -1):
        y = today.year
        m = today.month - idx
        while m <= 0:
            m += 12
            y -= 1
        month_keys.append(f"{y:04d}-{m:02d}")

    if target_month and target_month not in month_keys:
        month_keys.append(target_month)
        month_keys.sort()

    start_date, _ = _month_bounds(month_keys[0])
    _, end_date = _month_bounds(month_keys[-1])

    q = (
        select(Transaction)
        .where(
            Transaction.is_transfer.is_(False),
            Transaction.is_excluded.is_(False),
            Transaction.posted_date >= start_date,
            Transaction.posted_date <= end_date,
        )
        .options(selectinload(Transaction.splits))
    )
    txs = list(db.scalars(q).all())
    if currency_filter and currency_filter.upper() != "ALL":
        txs = [t for t in txs if t.currency.upper() == currency_filter.upper()]

    categories = {c.id: c for c in db.scalars(select(Category)).all()}
    monthly_totals: dict[str, dict[str, Decimal]] = {
        mk: {"income": Decimal("0.00"), "expenses": Decimal("0.00")} for mk in month_keys
    }

    active_month = target_month or month_keys[-1]
    cat_spending: dict[Any, Decimal] = defaultdict(lambda: Decimal("0.00"))
    merchant_spending: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"amount": Decimal("0.00"), "count": 0}
    )

    for tx in txs:
        mk = tx.posted_date.strftime("%Y-%m")
        if mk not in monthly_totals:
            continue
        for cat_id, amt in _effective_tx_parts(tx, fx, display_currency):
            cat = categories.get(cat_id)
            if cat and cat.group_name == "Transfer":
                continue
            if amt > 0:
                monthly_totals[mk]["income"] += amt
            elif amt < 0:
                monthly_totals[mk]["expenses"] += abs(amt)
                if mk == active_month:
                    cat_spending[cat_id] += abs(amt)
                    merchant_spending[tx.merchant_name]["amount"] += abs(amt)
                    merchant_spending[tx.merchant_name]["count"] += 1

    series = []
    for mk in month_keys:
        inc = monthly_totals[mk]["income"].quantize(Decimal("0.01"))
        exp = monthly_totals[mk]["expenses"].quantize(Decimal("0.01"))
        net = (inc - exp).quantize(Decimal("0.01"))
        savings_rate = round(float(net / inc * 100), 1) if inc > 0 else 0.0
        series.append(
            {
                "month": mk,
                "income": float(inc),
                "expenses": float(exp),
                "net_savings": float(net),
                "savings_rate": savings_rate,
            }
        )

    total_active_exp = sum(cat_spending.values(), Decimal("0.00"))
    by_category = []
    for cat_id, spent in sorted(cat_spending.items(), key=lambda x: x[1], reverse=True):
        cat = categories.get(cat_id)
        by_category.append(
            {
                "category_id": str(cat_id) if cat_id else None,
                "name": cat.name if cat else "Uncategorized",
                "group_name": cat.group_name if cat else "Flexible",
                "color": cat.color if cat else "#94A3B8",
                "amount": float(spent.quantize(Decimal("0.01"))),
                "share_pct": round(float(spent / total_active_exp * 100), 1) if total_active_exp > 0 else 0.0,
            }
        )

    top_merchants = [
        {
            "merchant_name": m_name,
            "amount": float(data["amount"].quantize(Decimal("0.01"))),
            "count": data["count"],
        }
        for m_name, data in sorted(
            merchant_spending.items(), key=lambda x: x[1]["amount"], reverse=True
        )[:12]
    ]

    active_row = next((r for r in series if r["month"] == active_month), series[-1])
    return {
        "display_currency": display_currency,
        "active_month": active_month,
        "summary": active_row,
        "monthly_series": series,
        "by_category": by_category,
        "top_merchants": top_merchants,
    }


def compute_budgets_for_month(
    db: Session,
    month_str: str,
    display_currency: str = "USD",
    currency_filter: str | None = None,
) -> dict[str, Any]:
    fx = FxConverter(db)
    start_date, end_date = _month_bounds(month_str)
    prev_month = _prev_month_str(month_str)
    prev_start, prev_end = _month_bounds(prev_month)

    today = date.today()
    days_in_month = (end_date - start_date).days + 1
    if today < start_date:
        pace_pct = 0.0
        day_of_month = 0
    elif today > end_date:
        pace_pct = 100.0
        day_of_month = days_in_month
    else:
        day_of_month = today.day
        pace_pct = round(day_of_month / days_in_month * 100, 1)

    budgets = list(db.scalars(select(Budget).where(Budget.month == month_str)).all())
    prev_budgets = {
        b.category_id: b
        for b in db.scalars(select(Budget).where(Budget.month == prev_month)).all()
    }
    categories = {c.id: c for c in db.scalars(select(Category)).all()}

    txs = list(
        db.scalars(
            select(Transaction)
            .where(
                Transaction.is_transfer.is_(False),
                Transaction.is_excluded.is_(False),
                Transaction.posted_date >= prev_start,
                Transaction.posted_date <= end_date,
            )
            .options(selectinload(Transaction.splits))
        ).all()
    )
    if currency_filter and currency_filter.upper() != "ALL":
        txs = [t for t in txs if t.currency.upper() == currency_filter.upper()]

    spent_curr: dict[Any, Decimal] = defaultdict(lambda: Decimal("0.00"))
    spent_prev: dict[Any, Decimal] = defaultdict(lambda: Decimal("0.00"))

    for tx in txs:
        for cat_id, amt in _effective_tx_parts(tx, fx, display_currency):
            if amt >= 0:
                continue
            if start_date <= tx.posted_date <= end_date:
                spent_curr[cat_id] += abs(amt)
            elif prev_start <= tx.posted_date <= prev_end:
                spent_prev[cat_id] += abs(amt)

    items: list[dict[str, Any]] = []
    total_budgeted = Decimal("0.00")
    total_spent = Decimal("0.00")

    for b in budgets:
        cat = categories.get(b.category_id)
        if not cat:
            continue
        limit_disp = fx.convert(b.limit_amount, b.currency, display_currency, start_date)
        rollover_carry = Decimal("0.00")
        if b.rollover_enabled and b.category_id in prev_budgets:
            pb = prev_budgets[b.category_id]
            prev_limit = fx.convert(pb.limit_amount, pb.currency, display_currency, prev_start)
            prev_rem = prev_limit - spent_prev.get(b.category_id, Decimal("0.00"))
            rollover_carry = prev_rem.quantize(Decimal("0.01"))

        eff_limit = max(Decimal("0.00"), (limit_disp + rollover_carry).quantize(Decimal("0.01")))
        spent = spent_curr.get(b.category_id, Decimal("0.00")).quantize(Decimal("0.01"))
        remaining = (eff_limit - spent).quantize(Decimal("0.01"))
        pct_used = round(float(spent / eff_limit * 100), 1) if eff_limit > 0 else (100.0 if spent > 0 else 0.0)

        if spent > eff_limit:
            pace_status = "over_budget"
        elif pct_used > pace_pct + 12:
            pace_status = "watch"
        else:
            pace_status = "on_track"

        total_budgeted += eff_limit
        total_spent += spent

        items.append(
            {
                "budget_id": str(b.id),
                "category_id": str(cat.id),
                "category_name": cat.name,
                "category_group": cat.group_name,
                "category_color": cat.color,
                "month": month_str,
                "limit_amount": float(limit_disp),
                "rollover_carry": float(rollover_carry),
                "effective_limit": float(eff_limit),
                "spent_amount": float(spent),
                "remaining_amount": float(remaining),
                "percent_used": pct_used,
                "pace_expected_pct": pace_pct,
                "pace_status": pace_status,
                "rollover_enabled": b.rollover_enabled,
                "currency": display_currency,
            }
        )

    items.sort(key=lambda x: x["percent_used"], reverse=True)
    return {
        "month": month_str,
        "display_currency": display_currency,
        "day_of_month": day_of_month,
        "days_in_month": days_in_month,
        "pace_expected_pct": pace_pct,
        "total_budgeted": float(total_budgeted.quantize(Decimal("0.01"))),
        "total_spent": float(total_spent.quantize(Decimal("0.01"))),
        "total_remaining": float((total_budgeted - total_spent).quantize(Decimal("0.01"))),
        "items": items,
    }


def compute_dashboard_overview(
    db: Session,
    display_currency: str = "USD",
    currency_filter: str | None = None,
) -> dict[str, Any]:
    today = date.today()
    month_str = today.strftime("%Y-%m")

    net_worth = compute_net_worth(
        db, display_currency=display_currency, currency_filter=currency_filter, months=6
    )
    cash_flow = compute_cash_flow(
        db, months=6, display_currency=display_currency, currency_filter=currency_filter, target_month=month_str
    )
    budgets = compute_budgets_for_month(
        db, month_str=month_str, display_currency=display_currency, currency_filter=currency_filter
    )

    fx = FxConverter(db)
    upcoming = list(
        db.scalars(
            select(RecurringSeries)
            .where(RecurringSeries.status.in_(["active", "price_changed"]))
            .order_by(RecurringSeries.next_expected_date.asc())
            .limit(8)
        ).all()
    )
    upcoming_out = [
        {
            "id": str(r.id),
            "merchant_name": r.merchant_name,
            "cadence": r.cadence,
            "expected_amount": float(r.expected_amount),
            "display_amount": float(fx.convert(r.expected_amount, r.currency, display_currency)),
            "currency": r.currency,
            "next_expected_date": r.next_expected_date.isoformat(),
            "status": r.status,
            "price_delta": float(r.expected_amount - r.previous_amount) if r.previous_amount else None,
        }
        for r in upcoming
    ]

    # Institution freshness reminders
    now = datetime.now(timezone.utc)
    insts = list(db.scalars(select(Institution).order_by(Institution.name.asc())).all())
    freshness = []
    for inst in insts:
        days = (
            (now - inst.last_imported_at.replace(tzinfo=timezone.utc) if inst.last_imported_at.tzinfo is None else now - inst.last_imported_at).days
            if inst.last_imported_at
            else None
        )
        freshness.append(
            {
                "id": str(inst.id),
                "name": inst.name,
                "currency": inst.default_currency,
                "logo_color": inst.logo_color,
                "days_since_import": days,
                "status": "never" if days is None else ("due" if days >= 21 else ("aging" if days >= 10 else "fresh")),
            }
        )

    # Recent transactions
    recent_q = (
        select(Transaction)
        .options(selectinload(Transaction.account), selectinload(Transaction.category))
        .order_by(desc(Transaction.posted_date), desc(Transaction.created_at))
        .limit(10)
    )
    recent_txs = list(db.scalars(recent_q).all())
    recent_out = [
        {
            "id": str(t.id),
            "posted_date": t.posted_date.isoformat(),
            "merchant_name": t.merchant_name,
            "account_name": t.account.name if t.account else "",
            "category_name": t.category.name if t.category else "Uncategorized",
            "category_color": t.category.color if t.category else "#94A3B8",
            "amount": float(t.amount),
            "display_amount": float(fx.convert(t.amount, t.currency, display_currency, t.posted_date)),
            "currency": t.currency,
            "is_transfer": t.is_transfer,
        }
        for t in recent_txs
    ]

    return {
        "display_currency": display_currency,
        "usd_to_inr_rate": float(fx.get_usd_to_inr()),
        "net_worth": net_worth,
        "cash_flow": cash_flow,
        "budgets": budgets,
        "upcoming_bills": upcoming_out,
        "institution_freshness": freshness,
        "recent_transactions": recent_out,
    }
