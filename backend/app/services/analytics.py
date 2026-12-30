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
    InvestmentHolding,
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
    start_date: date | None = None,
    end_date: date | None = None,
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
    today = date.today()
    acct_ids = [a.id for a in accounts]
    acct_map = {a.id: a for a in accounts}
    effective_start = start_date or (today - timedelta(days=max(31, months * 31)))
    effective_end = end_date or today
    if effective_start > effective_end:
        effective_start, effective_end = effective_end, effective_start

    # Load snapshots up to effective_end (including prior ones so earlier manual asset dates carry forward)
    snapshots = (
        list(
            db.scalars(
                select(BalanceSnapshot)
                .where(
                    and_(
                        BalanceSnapshot.account_id.in_(acct_ids),
                        BalanceSnapshot.snapshot_date <= effective_end,
                    )
                )
                .order_by(BalanceSnapshot.snapshot_date.asc())
            ).all()
        )
        if acct_ids
        else []
    )

    snaps_by_acct: dict[Any, list[BalanceSnapshot]] = defaultdict(list)
    for s in snapshots:
        snaps_by_acct[s.account_id].append(s)

    # Also track accounts that have any snapshots at all (so future-dated assets don't appear early)
    accts_with_any_snap: set[Any] = set()
    if acct_ids:
        accts_with_any_snap = set(
            db.scalars(select(BalanceSnapshot.account_id).where(BalanceSnapshot.account_id.in_(acct_ids)).distinct()).all()
        )

    # Recompute summary totals as of effective_end (today by default, or selected custom end_date)
    # respecting future-dated manual assets whose earliest snapshot is after the valuation date
    val_date = effective_end if (end_date is not None and end_date < today) else today
    total_assets = Decimal("0.00")
    total_liabilities = Decimal("0.00")
    breakdown = defaultdict(lambda: Decimal("0.00"))
    for acc in accounts:
        acct_snaps = snaps_by_acct.get(acc.id, [])
        chosen_bal: Decimal | None = None
        for s in acct_snaps:
            if s.snapshot_date <= val_date:
                chosen_bal = s.balance
            else:
                break
        if chosen_bal is None:
            if acc.id in accts_with_any_snap:
                continue
            chosen_bal = acc.current_balance
        elif val_date == today:
            chosen_bal = acc.current_balance
        val = fx.convert(chosen_bal, acc.currency, display_currency, val_date)
        if acc.is_liability:
            total_liabilities += abs(val)
            breakdown[acc.type] += abs(val)
        else:
            total_assets += val
            breakdown[acc.type] += val
    net_worth = (total_assets - total_liabilities).quantize(Decimal("0.01"))

    unique_dates = sorted({s.snapshot_date for s in snapshots if effective_start <= s.snapshot_date <= effective_end})
    if effective_start <= today <= effective_end and (not unique_dates or unique_dates[-1] < today):
        unique_dates.append(today)
    if effective_start <= effective_end and (not unique_dates or unique_dates[0] > effective_start):
        if any(s.snapshot_date < effective_start for s in snapshots):
            unique_dates.insert(0, effective_start)

    history: list[dict[str, Any]] = []
    for dt in unique_dates:
        assets_d = Decimal("0.00")
        liab_d = Decimal("0.00")
        for acc_id, acc in acct_map.items():
            # Latest snapshot on or before dt, else current_balance only if dt == today and account has no snapshots at all
            chosen = None
            for s in snaps_by_acct.get(acc_id, []):
                if s.snapshot_date <= dt:
                    chosen = s.balance
                else:
                    break
            if chosen is None:
                if dt == today and acc_id not in accts_with_any_snap:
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
        last_nw = Decimal(str(history[-1]["net_worth"]))
        change_amount = (last_nw - first_nw).quantize(Decimal("0.01"))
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
    start_date: date | None = None,
    end_date: date | None = None,
    account_ids: list[str] | None = None,
    category_ids: list[str] | None = None,
) -> dict[str, Any]:
    fx = FxConverter(db)
    today = date.today()
    month_keys: list[str] = []

    if start_date or end_date:
        eff_end = end_date or today
        eff_start = start_date or (eff_end - timedelta(days=max(31, months * 31)))
        if eff_start > eff_end:
            eff_start, eff_end = eff_end, eff_start
        y, m = eff_start.year, eff_start.month
        while (y < eff_end.year or (y == eff_end.year and m <= eff_end.month)) and len(month_keys) < 60:
            month_keys.append(f"{y:04d}-{m:02d}")
            m += 1
            if m > 12:
                m = 1
                y += 1
        if not month_keys:
            month_keys = [eff_end.strftime("%Y-%m")]
        query_start = eff_start
        query_end = eff_end
    else:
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
        query_start, _ = _month_bounds(month_keys[0])
        _, query_end = _month_bounds(month_keys[-1])

    q = (
        select(Transaction)
        .where(
            Transaction.is_excluded.is_(False),
            Transaction.posted_date >= query_start,
            Transaction.posted_date <= query_end,
        )
        .options(selectinload(Transaction.splits))
    )
    txs = list(db.scalars(q).all())
    if currency_filter and currency_filter.upper() != "ALL":
        txs = [t for t in txs if t.currency.upper() == currency_filter.upper()]

    acct_filter_set = {str(a).strip() for a in (account_ids or []) if str(a).strip()}
    if acct_filter_set:
        txs = [t for t in txs if str(t.account_id) in acct_filter_set]

    cat_filter_set = {str(c).strip() for c in (category_ids or []) if str(c).strip()}

    def _cat_allowed(cid: Any) -> bool:
        if not cat_filter_set:
            return True
        if cid is None:
            return "uncategorized" in cat_filter_set
        return str(cid) in cat_filter_set

    accounts_map = {a.id: a for a in db.scalars(select(Account)).all()}
    tx_by_id = {t.id: t for t in txs}
    categories = {c.id: c for c in db.scalars(select(Category)).all()}
    monthly_totals: dict[str, dict[str, Decimal]] = {
        mk: {"income": Decimal("0.00"), "expenses": Decimal("0.00"), "invested": Decimal("0.00")}
        for mk in month_keys
    }

    active_month = target_month if (target_month and target_month in monthly_totals) else None
    scope_mode = "month" if active_month else "range"
    cat_spending: dict[Any, Decimal] = defaultdict(lambda: Decimal("0.00"))
    cat_income: dict[Any, Decimal] = defaultdict(lambda: Decimal("0.00"))
    acct_cat_spending: dict[Any, dict[Any, Decimal]] = defaultdict(lambda: defaultdict(lambda: Decimal("0.00")))
    acct_cat_income: dict[Any, dict[Any, Decimal]] = defaultdict(lambda: defaultdict(lambda: Decimal("0.00")))
    merchant_spending: dict[tuple[str, str], dict[str, Any]] = defaultdict(
        lambda: {"amount": Decimal("0.00"), "native_amount": Decimal("0.00"), "count": 0}
    )

    for tx in txs:
        mk = tx.posted_date.strftime("%Y-%m")
        if mk not in monthly_totals:
            continue

        tx_acct = accounts_map.get(tx.account_id)
        # Manual asset accounts (gold, land, vehicles, etc.) track Net Worth & depreciation, never Cash Flow spending
        if tx_acct and tx_acct.type == "asset":
            continue

        if tx.is_transfer:
            if not _cat_allowed(tx.category_id):
                continue
            # Count cash <-> investment flows once on the non-investment leg so
            # we know how much of total income was invested without double-counting.
            if tx_acct and tx_acct.type == "investment":
                continue
            partner = tx_by_id.get(tx.transfer_pair_id) if tx.transfer_pair_id else None
            if partner is None and tx.transfer_pair_id:
                partner = db.get(Transaction, tx.transfer_pair_id)
            partner_acct = accounts_map.get(partner.account_id) if partner else None
            cat = categories.get(tx.category_id)
            is_inv_dest = bool(partner_acct and partner_acct.type == "investment")
            is_savings_cat = bool(cat and cat.group_name == "Savings")
            if is_inv_dest or (partner is None and is_savings_cat):
                disp_amt = fx.convert(tx.amount, tx.currency, display_currency, tx.posted_date)
                if disp_amt < 0:
                    monthly_totals[mk]["invested"] += abs(disp_amt)
                elif disp_amt > 0:
                    monthly_totals[mk]["invested"] -= disp_amt
            continue

        in_breakdown_scope = (active_month is None) or (mk == active_month)
        tx_curr = (tx.currency or "USD").upper()
        raw_parts = (
            [(sp.category_id or tx.category_id, sp.amount) for sp in tx.splits]
            if tx.splits
            else [(tx.category_id, tx.amount)]
        )
        for cat_id, raw_amt in raw_parts:
            if not _cat_allowed(cat_id):
                continue
            amt = fx.convert(raw_amt, tx_curr, display_currency, tx.posted_date)
            cat = categories.get(cat_id)
            if cat and cat.group_name == "Transfer":
                continue
            if cat and cat.group_name == "Savings":
                if amt < 0:
                    monthly_totals[mk]["invested"] += abs(amt)
                elif amt > 0:
                    monthly_totals[mk]["invested"] -= amt
                continue
            if amt > 0:
                monthly_totals[mk]["income"] += amt
                if in_breakdown_scope:
                    cat_income[cat_id] += amt
                    acct_cat_income[tx.account_id][cat_id] += amt
            elif amt < 0:
                monthly_totals[mk]["expenses"] += abs(amt)
                if in_breakdown_scope:
                    cat_spending[cat_id] += abs(amt)
                    acct_cat_spending[tx.account_id][cat_id] += abs(amt)
                    m_key = (tx.merchant_name, tx_curr)
                    merchant_spending[m_key]["amount"] += abs(amt)
                    merchant_spending[m_key]["native_amount"] += abs(raw_amt)
                    merchant_spending[m_key]["count"] += 1

    series = []
    for mk in month_keys:
        inc = monthly_totals[mk]["income"].quantize(Decimal("0.01"))
        exp = monthly_totals[mk]["expenses"].quantize(Decimal("0.01"))
        inv = monthly_totals[mk]["invested"].quantize(Decimal("0.01"))
        net = (inc - exp).quantize(Decimal("0.01"))
        cash_left = (inc - exp - inv).quantize(Decimal("0.01"))
        savings_rate = round(float(net / inc * 100), 1) if inc > 0 else 0.0
        spent_pct = round(float(exp / inc * 100), 1) if inc > 0 else 0.0
        invested_pct = round(float(inv / inc * 100), 1) if inc > 0 else 0.0
        cash_left_pct = round(float(cash_left / inc * 100), 1) if inc > 0 else 0.0
        series.append(
            {
                "month": mk,
                "income": float(inc),
                "expenses": float(exp),
                "invested": float(inv),
                "cash_left": float(cash_left),
                "net_savings": float(net),
                "savings_rate": savings_rate,
                "spent_pct": spent_pct,
                "invested_pct": invested_pct,
                "cash_left_pct": cash_left_pct,
            }
        )

    def _cat_display_name(cid: Any) -> str:
        c = categories.get(cid)
        if not c:
            return "Uncategorized"
        parent = categories.get(c.parent_id) if c.parent_id else None
        return f"{parent.name} › {c.name}" if parent else c.name

    def _serialize_cat_totals(totals_map: dict[Any, Decimal], default_group: str) -> list[dict[str, Any]]:
        grand = sum(totals_map.values(), Decimal("0.00"))
        out = []
        for cid, val in sorted(totals_map.items(), key=lambda x: x[1], reverse=True):
            c = categories.get(cid)
            out.append(
                {
                    "category_id": str(cid) if cid else None,
                    "name": _cat_display_name(cid),
                    "group_name": c.group_name if c else default_group,
                    "color": c.color if c else "#94A3B8",
                    "amount": float(val.quantize(Decimal("0.01"))),
                    "share_pct": round(float(val / grand * 100), 1) if grand > 0 else 0.0,
                }
            )
        return out

    def _serialize_by_account_category(
        nested: dict[Any, dict[Any, Decimal]],
        cat_totals: dict[Any, Decimal],
    ) -> dict[str, Any]:
        top_cat_ids = [cid for cid, _ in sorted(cat_totals.items(), key=lambda x: x[1], reverse=True)[:8]]
        top_cat_id_set = set(top_cat_ids)
        has_other = any(
            cid not in top_cat_id_set for cmap in nested.values() for cid in cmap.keys()
        )
        cat_legend = [
            {
                "key": _cat_display_name(cid),
                "color": categories[cid].color if cid in categories else "#94A3B8",
            }
            for cid in top_cat_ids
        ]
        if has_other:
            cat_legend.append({"key": "Other Categories", "color": "#94A3B8"})

        rows = []
        for aid, cmap in nested.items():
            acc = accounts_map.get(aid)
            total_a = sum(cmap.values(), Decimal("0.00"))
            row: dict[str, Any] = {
                "account_id": str(aid),
                "account_name": acc.name if acc else "Unknown Account",
                "total": float(total_a.quantize(Decimal("0.01"))),
            }
            other_sum = Decimal("0.00")
            for cid, val in cmap.items():
                if cid in top_cat_id_set:
                    row[_cat_display_name(cid)] = float(val.quantize(Decimal("0.01")))
                else:
                    other_sum += val
            if other_sum > 0:
                row["Other Categories"] = float(other_sum.quantize(Decimal("0.01")))
            rows.append(row)
        rows.sort(key=lambda r: r["total"], reverse=True)
        return {"accounts": rows, "categories": cat_legend}

    by_category = _serialize_cat_totals(cat_spending, "Flexible")
    income_by_category = _serialize_cat_totals(cat_income, "Income")
    spending_by_account_category = _serialize_by_account_category(acct_cat_spending, cat_spending)
    income_by_account_category = _serialize_by_account_category(acct_cat_income, cat_income)

    top_merchants = [
        {
            "merchant_name": m_name,
            "currency": m_curr,
            "native_amount": float(data["native_amount"].quantize(Decimal("0.01"))),
            "amount": float(data["amount"].quantize(Decimal("0.01"))),
            "count": data["count"],
        }
        for (m_name, m_curr), data in sorted(
            merchant_spending.items(), key=lambda x: x[1]["amount"], reverse=True
        )[:12]
    ]

    if active_month:
        summary_row = next((r for r in series if r["month"] == active_month), series[-1])
    else:
        tot_inc = sum((monthly_totals[mk]["income"] for mk in month_keys), Decimal("0.00")).quantize(Decimal("0.01"))
        tot_exp = sum((monthly_totals[mk]["expenses"] for mk in month_keys), Decimal("0.00")).quantize(Decimal("0.01"))
        tot_inv = sum((monthly_totals[mk]["invested"] for mk in month_keys), Decimal("0.00")).quantize(Decimal("0.01"))
        tot_net = (tot_inc - tot_exp).quantize(Decimal("0.01"))
        tot_cash_left = (tot_inc - tot_exp - tot_inv).quantize(Decimal("0.01"))
        summary_row = {
            "month": None,
            "income": float(tot_inc),
            "expenses": float(tot_exp),
            "invested": float(tot_inv),
            "cash_left": float(tot_cash_left),
            "net_savings": float(tot_net),
            "savings_rate": round(float(tot_net / tot_inc * 100), 1) if tot_inc > 0 else 0.0,
            "spent_pct": round(float(tot_exp / tot_inc * 100), 1) if tot_inc > 0 else 0.0,
            "invested_pct": round(float(tot_inv / tot_inc * 100), 1) if tot_inc > 0 else 0.0,
            "cash_left_pct": round(float(tot_cash_left / tot_inc * 100), 1) if tot_inc > 0 else 0.0,
        }

    return {
        "display_currency": display_currency,
        "scope_mode": scope_mode,
        "active_month": active_month,
        "start_date": query_start.isoformat(),
        "end_date": query_end.isoformat(),
        "summary": summary_row,
        "monthly_series": series,
        "by_category": by_category,
        "income_by_category": income_by_category,
        "spending_by_account_category": spending_by_account_category,
        "income_by_account_category": income_by_account_category,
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
    year_str = month_str[:4]
    prev_year_str = prev_month[:4]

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

    monthly_budgets = list(db.scalars(select(Budget).where(Budget.month == month_str)).all())
    monthly_by_cat = {b.category_id: b for b in monthly_budgets}
    annual_budgets = {
        b.category_id: b
        for b in db.scalars(select(Budget).where(Budget.month == year_str)).all()
    }
    prev_budgets = {
        b.category_id: b
        for b in db.scalars(select(Budget).where(Budget.month == prev_month)).all()
    }
    prev_annual_budgets = {
        b.category_id: b
        for b in db.scalars(select(Budget).where(Budget.month == prev_year_str)).all()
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
            .options(selectinload(Transaction.splits), selectinload(Transaction.account))
        ).all()
    )
    if currency_filter and currency_filter.upper() != "ALL":
        txs = [t for t in txs if t.currency.upper() == currency_filter.upper()]

    spent_curr: dict[Any, Decimal] = defaultdict(lambda: Decimal("0.00"))
    spent_prev: dict[Any, Decimal] = defaultdict(lambda: Decimal("0.00"))

    for tx in txs:
        if tx.account and tx.account.type == "asset":
            continue
        for cat_id, amt in _effective_tx_parts(tx, fx, display_currency):
            if amt >= 0:
                continue
            if start_date <= tx.posted_date <= end_date:
                spent_curr[cat_id] += abs(amt)
            elif prev_start <= tx.posted_date <= prev_end:
                spent_prev[cat_id] += abs(amt)

    all_cat_ids = list(dict.fromkeys([*monthly_by_cat.keys(), *annual_budgets.keys()]))
    items: list[dict[str, Any]] = []
    total_budgeted = Decimal("0.00")
    total_spent = Decimal("0.00")

    for cid in all_cat_ids:
        cat = categories.get(cid)
        if not cat:
            continue
        mb = monthly_by_cat.get(cid)
        ab = annual_budgets.get(cid)
        annual_limit_disp: Decimal | None = None
        if ab is not None:
            annual_limit_disp = fx.convert(
                ab.limit_amount, ab.currency, display_currency, date(int(year_str), 1, 1)
            ).quantize(Decimal("0.01"))

        if mb is not None:
            source = "monthly"
            budget_id = str(mb.id)
            limit_disp = fx.convert(mb.limit_amount, mb.currency, display_currency, start_date).quantize(Decimal("0.01"))
            rollover_enabled = mb.rollover_enabled
        elif ab is not None and annual_limit_disp is not None:
            source = "annual"
            budget_id = str(ab.id)
            limit_disp = (annual_limit_disp / Decimal("12")).quantize(Decimal("0.01"))
            rollover_enabled = False
        else:
            continue

        rollover_carry = Decimal("0.00")
        if rollover_enabled:
            pb = prev_budgets.get(cid)
            if pb is not None:
                prev_limit = fx.convert(pb.limit_amount, pb.currency, display_currency, prev_start)
                prev_rem = prev_limit - spent_prev.get(cid, Decimal("0.00"))
                rollover_carry = prev_rem.quantize(Decimal("0.01"))
            elif cid in prev_annual_budgets:
                pab = prev_annual_budgets[cid]
                prev_limit = (
                    fx.convert(pab.limit_amount, pab.currency, display_currency, prev_start) / Decimal("12")
                ).quantize(Decimal("0.01"))
                prev_rem = prev_limit - spent_prev.get(cid, Decimal("0.00"))
                rollover_carry = prev_rem.quantize(Decimal("0.01"))

        eff_limit = max(Decimal("0.00"), (limit_disp + rollover_carry).quantize(Decimal("0.01")))
        spent = spent_curr.get(cid, Decimal("0.00")).quantize(Decimal("0.01"))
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
                "budget_id": budget_id,
                "category_id": str(cat.id),
                "category_name": cat.name,
                "category_group": cat.group_name,
                "category_color": cat.color,
                "month": month_str,
                "source": source,
                "annual_limit": float(annual_limit_disp) if annual_limit_disp is not None else None,
                "limit_amount": float(limit_disp),
                "rollover_carry": float(rollover_carry),
                "effective_limit": float(eff_limit),
                "spent_amount": float(spent),
                "remaining_amount": float(remaining),
                "percent_used": pct_used,
                "pace_expected_pct": pace_pct,
                "pace_status": pace_status,
                "rollover_enabled": rollover_enabled,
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


def compute_annual_budgets(
    db: Session,
    year: int | None = None,
    selected_month: str | None = None,
    display_currency: str = "USD",
    currency_filter: str | None = None,
) -> dict[str, Any]:
    fx = FxConverter(db)
    today = date.today()
    target_year = year or today.year
    year_str = f"{target_year:04d}"
    year_start = date(target_year, 1, 1)
    year_end = date(target_year, 12, 31)
    days_in_year = (year_end - year_start).days + 1

    if today < year_start:
        day_of_year = 0
        year_pace_pct = 0.0
    elif today > year_end:
        day_of_year = days_in_year
        year_pace_pct = 100.0
    else:
        day_of_year = (today - year_start).days + 1
        year_pace_pct = round(day_of_year / days_in_year * 100, 1)

    if selected_month and selected_month.startswith(f"{year_str}-") and len(selected_month) == 7:
        active_month = selected_month
    elif target_year == today.year:
        active_month = today.strftime("%Y-%m")
    elif target_year < today.year:
        active_month = f"{year_str}-12"
    else:
        active_month = f"{year_str}-01"

    m_start, m_end = _month_bounds(active_month)
    m_days = (m_end - m_start).days + 1
    if today < m_start:
        month_pace_pct = 0.0
    elif today > m_end:
        month_pace_pct = 100.0
    else:
        month_pace_pct = round(today.day / m_days * 100, 1)

    annual_rows = list(db.scalars(select(Budget).where(Budget.month == year_str)).all())
    annual_by_cat = {b.category_id: b for b in annual_rows}

    monthly_rows = list(
        db.scalars(select(Budget).where(Budget.month.like(f"{year_str}-%"))).all()
    )
    monthly_by_cat_month: dict[Any, dict[str, Budget]] = defaultdict(dict)
    for mb in monthly_rows:
        monthly_by_cat_month[mb.category_id][mb.month] = mb

    categories = {c.id: c for c in db.scalars(select(Category)).all()}
    all_cat_ids = list(dict.fromkeys([*annual_by_cat.keys(), *monthly_by_cat_month.keys()]))

    txs = list(
        db.scalars(
            select(Transaction)
            .where(
                Transaction.is_transfer.is_(False),
                Transaction.is_excluded.is_(False),
                Transaction.posted_date >= year_start,
                Transaction.posted_date <= year_end,
            )
            .options(selectinload(Transaction.splits), selectinload(Transaction.account))
        ).all()
    )
    if currency_filter and currency_filter.upper() != "ALL":
        txs = [t for t in txs if t.currency.upper() == currency_filter.upper()]

    month_keys = [f"{year_str}-{m:02d}" for m in range(1, 13)]
    month_labels = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

    spent_by_cat_month: dict[Any, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: Decimal("0.00")))
    for tx in txs:
        if tx.account and tx.account.type == "asset":
            continue
        mk = tx.posted_date.strftime("%Y-%m")
        for cat_id, amt in _effective_tx_parts(tx, fx, display_currency):
            if amt >= 0:
                continue
            spent_by_cat_month[cat_id][mk] += abs(amt)

    agg_monthly_budget: dict[str, Decimal] = {mk: Decimal("0.00") for mk in month_keys}
    agg_monthly_spent: dict[str, Decimal] = {mk: Decimal("0.00") for mk in month_keys}

    items: list[dict[str, Any]] = []
    total_annual_budget = Decimal("0.00")
    total_ytd_spent = Decimal("0.00")
    total_monthly_target = Decimal("0.00")
    total_month_spent = Decimal("0.00")

    for cid in all_cat_ids:
        cat = categories.get(cid)
        if not cat:
            continue
        ab = annual_by_cat.get(cid)
        m_overrides = monthly_by_cat_month.get(cid, {})

        if ab is not None:
            annual_limit = fx.convert(ab.limit_amount, ab.currency, display_currency, year_start).quantize(Decimal("0.01"))
            base_monthly = (annual_limit / Decimal("12")).quantize(Decimal("0.01"))
            source = "annual"
            budget_id = str(ab.id)
        else:
            source = "monthly_sum"
            budget_id = None
            annual_limit = Decimal("0.00")
            for mk, mb in m_overrides.items():
                ms, _ = _month_bounds(mk)
                annual_limit += fx.convert(mb.limit_amount, mb.currency, display_currency, ms).quantize(Decimal("0.01"))
            annual_limit = annual_limit.quantize(Decimal("0.01"))
            base_monthly = (annual_limit / Decimal("12")).quantize(Decimal("0.01"))

        breakdown: list[dict[str, Any]] = []
        cat_ytd_spent = Decimal("0.00")
        active_month_target = base_monthly
        active_month_spent = Decimal("0.00")

        for idx, mk in enumerate(month_keys):
            if mk in m_overrides:
                ms, _ = _month_bounds(mk)
                mb = m_overrides[mk]
                m_target = fx.convert(mb.limit_amount, mb.currency, display_currency, ms).quantize(Decimal("0.01"))
                has_override = True
            elif ab is not None:
                m_target = base_monthly
                has_override = False
            else:
                m_target = Decimal("0.00")
                has_override = False

            m_spent = spent_by_cat_month[cid].get(mk, Decimal("0.00")).quantize(Decimal("0.01"))
            m_rem = (m_target - m_spent).quantize(Decimal("0.01"))
            m_pct = round(float(m_spent / m_target * 100), 1) if m_target > 0 else (100.0 if m_spent > 0 else 0.0)

            cat_ytd_spent += m_spent
            agg_monthly_budget[mk] += m_target
            agg_monthly_spent[mk] += m_spent

            if mk == active_month:
                active_month_target = m_target
                active_month_spent = m_spent

            breakdown.append(
                {
                    "month": mk,
                    "label": month_labels[idx],
                    "target": float(m_target),
                    "spent": float(m_spent),
                    "remaining": float(m_rem),
                    "percent_used": m_pct,
                    "is_override": has_override,
                }
            )

        cat_ytd_spent = cat_ytd_spent.quantize(Decimal("0.01"))
        annual_rem = (annual_limit - cat_ytd_spent).quantize(Decimal("0.01"))
        annual_pct = round(float(cat_ytd_spent / annual_limit * 100), 1) if annual_limit > 0 else (100.0 if cat_ytd_spent > 0 else 0.0)

        if cat_ytd_spent > annual_limit:
            annual_pace_status = "over_budget"
        elif annual_pct > year_pace_pct + 10:
            annual_pace_status = "watch"
        else:
            annual_pace_status = "on_track"

        active_month_rem = (active_month_target - active_month_spent).quantize(Decimal("0.01"))
        active_month_pct = (
            round(float(active_month_spent / active_month_target * 100), 1)
            if active_month_target > 0
            else (100.0 if active_month_spent > 0 else 0.0)
        )
        if active_month_spent > active_month_target:
            month_pace_status = "over_budget"
        elif active_month_pct > month_pace_pct + 12:
            month_pace_status = "watch"
        else:
            month_pace_status = "on_track"

        total_annual_budget += annual_limit
        total_ytd_spent += cat_ytd_spent
        total_monthly_target += active_month_target
        total_month_spent += active_month_spent

        items.append(
            {
                "budget_id": budget_id,
                "category_id": str(cat.id),
                "category_name": cat.name,
                "category_group": cat.group_name,
                "category_color": cat.color,
                "source": source,
                "annual_limit": float(annual_limit),
                "monthly_target": float(active_month_target),
                "base_monthly_target": float(base_monthly),
                "ytd_spent": float(cat_ytd_spent),
                "annual_remaining": float(annual_rem),
                "annual_pct_used": annual_pct,
                "annual_pace_status": annual_pace_status,
                "selected_month": active_month,
                "month_spent": float(active_month_spent),
                "month_remaining": float(active_month_rem),
                "month_pct_used": active_month_pct,
                "month_pace_status": month_pace_status,
                "monthly_breakdown": breakdown,
                "currency": display_currency,
            }
        )

    items.sort(key=lambda x: x["annual_pct_used"], reverse=True)
    monthly_series = [
        {
            "month": mk,
            "label": month_labels[idx],
            "budgeted": float(agg_monthly_budget[mk].quantize(Decimal("0.01"))),
            "spent": float(agg_monthly_spent[mk].quantize(Decimal("0.01"))),
            "remaining": float((agg_monthly_budget[mk] - agg_monthly_spent[mk]).quantize(Decimal("0.01"))),
        }
        for idx, mk in enumerate(month_keys)
    ]

    total_annual_pct = (
        round(float(total_ytd_spent / total_annual_budget * 100), 1)
        if total_annual_budget > 0
        else 0.0
    )

    return {
        "year": target_year,
        "selected_month": active_month,
        "display_currency": display_currency,
        "day_of_year": day_of_year,
        "days_in_year": days_in_year,
        "year_pace_pct": year_pace_pct,
        "month_pace_pct": month_pace_pct,
        "total_annual_budget": float(total_annual_budget.quantize(Decimal("0.01"))),
        "total_ytd_spent": float(total_ytd_spent.quantize(Decimal("0.01"))),
        "total_annual_remaining": float((total_annual_budget - total_ytd_spent).quantize(Decimal("0.01"))),
        "total_annual_pct_used": total_annual_pct,
        "total_monthly_target": float(total_monthly_target.quantize(Decimal("0.01"))),
        "total_month_spent": float(total_month_spent.quantize(Decimal("0.01"))),
        "total_month_remaining": float((total_monthly_target - total_month_spent).quantize(Decimal("0.01"))),
        "monthly_series": monthly_series,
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

    # Determine latest "as of" date across transactions, balance snapshots, and holdings
    latest_tx_date = db.scalars(
        select(Transaction.posted_date).order_by(desc(Transaction.posted_date)).limit(1)
    ).first()
    latest_snap_date = db.scalars(
        select(BalanceSnapshot.snapshot_date).order_by(desc(BalanceSnapshot.snapshot_date)).limit(1)
    ).first()
    latest_holding_date = db.scalars(
        select(InvestmentHolding.snapshot_date).order_by(desc(InvestmentHolding.snapshot_date)).limit(1)
    ).first()
    as_of_candidates = [d for d in (latest_tx_date, latest_snap_date, latest_holding_date) if d is not None]
    as_of_date = max(as_of_candidates) if as_of_candidates else today

    return {
        "display_currency": display_currency,
        "usd_to_inr_rate": float(fx.get_usd_to_inr()),
        "as_of_date": as_of_date.isoformat(),
        "net_worth": net_worth,
        "cash_flow": cash_flow,
        "budgets": budgets,
        "upcoming_bills": upcoming_out,
        "institution_freshness": freshness,
        "recent_transactions": recent_out,
    }


def compute_investments_overview(
    db: Session,
    display_currency: str = "USD",
    currency_filter: str | None = None,
    months: int = 6,
    account_id: Any | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any]:
    fx = FxConverter(db)
    q = (
        select(Account)
        .where(Account.type.in_(["investment", "asset"]), Account.is_hidden.is_(False))
        .options(selectinload(Account.institution))
        .order_by(Account.type.asc(), Account.name.asc())
    )
    all_portfolio_accounts = list(db.scalars(q).all())
    if currency_filter and currency_filter.upper() != "ALL":
        all_portfolio_accounts = [
            a for a in all_portfolio_accounts if a.currency.upper() == currency_filter.upper()
        ]

    all_inv_accounts = [a for a in all_portfolio_accounts if a.type == "investment"]
    manual_asset_accounts = [a for a in all_portfolio_accounts if a.type == "asset"]

    selected_accounts = (
        [a for a in all_inv_accounts if str(a.id) == str(account_id)]
        if account_id
        else all_inv_accounts
    )
    acct_ids = [a.id for a in selected_accounts]
    acct_map = {a.id: a for a in selected_accounts}

    manual_asset_ids = [a.id for a in manual_asset_accounts]
    manual_first_date: dict[Any, date] = {}
    manual_latest_date: dict[Any, date] = {}
    manual_first_val: dict[Any, Decimal] = {}
    manual_snap_count: dict[Any, int] = defaultdict(int)
    if manual_asset_ids:
        for s in db.scalars(
            select(BalanceSnapshot)
            .where(BalanceSnapshot.account_id.in_(manual_asset_ids))
            .order_by(BalanceSnapshot.snapshot_date.asc())
        ).all():
            if s.account_id not in manual_first_date:
                manual_first_date[s.account_id] = s.snapshot_date
                manual_first_val[s.account_id] = s.balance
            manual_latest_date[s.account_id] = s.snapshot_date
            manual_snap_count[s.account_id] += 1

    manual_assets_total = sum(
        (fx.convert(a.current_balance, a.currency, display_currency) for a in manual_asset_accounts),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))
    manual_assets_out = []
    for a in manual_asset_accounts:
        init_val = manual_first_val.get(a.id, a.current_balance)
        chg_native = (a.current_balance - init_val).quantize(Decimal("0.01"))
        chg_pct = round(float(chg_native / init_val * 100), 2) if init_val and init_val > 0 else 0.0
        manual_assets_out.append(
            {
                "id": str(a.id),
                "name": a.name,
                "institution_name": a.institution.name if a.institution else "Manual Asset",
                "logo_color": a.institution.logo_color if a.institution else "#B45309",
                "current_balance": float(a.current_balance),
                "initial_value": float(init_val),
                "change_amount": float(chg_native),
                "change_pct": chg_pct,
                "snapshot_count": manual_snap_count.get(a.id, 0),
                "display_value": float(fx.convert(a.current_balance, a.currency, display_currency).quantize(Decimal("0.01"))),
                "currency": a.currency,
                "include_in_net_worth": a.include_in_net_worth,
                "effective_date": manual_first_date[a.id].isoformat() if a.id in manual_first_date else None,
                "latest_snapshot_date": manual_latest_date[a.id].isoformat() if a.id in manual_latest_date else None,
            }
        )

    total_value = sum(
        (fx.convert(a.current_balance, a.currency, display_currency) for a in selected_accounts),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))

    # Historical balance snapshots
    today = date.today()
    effective_start = start_date or (date(2000, 1, 1) if months <= 0 else (today - timedelta(days=max(31, months * 31))))
    effective_end = end_date or today
    if effective_start > effective_end:
        effective_start, effective_end = effective_end, effective_start
    snapshots = (
        list(
            db.scalars(
                select(BalanceSnapshot)
                .where(
                    and_(
                        BalanceSnapshot.account_id.in_(acct_ids),
                        BalanceSnapshot.snapshot_date >= effective_start,
                        BalanceSnapshot.snapshot_date <= effective_end,
                    )
                )
                .order_by(BalanceSnapshot.snapshot_date.asc())
            ).all()
        )
        if acct_ids
        else []
    )
    # Pre-fetch latest cash/money-market holding total per account so we can ignore
    # stale cash-only BalanceSnapshots created by older Fidelity Activity CSV imports.
    cash_holding_by_acct: dict[Any, Decimal] = defaultdict(lambda: Decimal("0.00"))
    if acct_ids:
        _all_h = list(
            db.scalars(select(InvestmentHolding).where(InvestmentHolding.account_id.in_(acct_ids))).all()
        )
        _latest_h_date: dict[Any, date] = {}
        for h in _all_h:
            prev_d = _latest_h_date.get(h.account_id)
            if prev_d is None or h.snapshot_date > prev_d:
                _latest_h_date[h.account_id] = h.snapshot_date
        for h in _all_h:
            if h.snapshot_date == _latest_h_date.get(h.account_id):
                ac = (h.asset_class or "").lower()
                if "cash" in ac or "money market" in ac:
                    cash_holding_by_acct[h.account_id] += h.current_value

    snaps_by_acct: dict[Any, list[BalanceSnapshot]] = defaultdict(list)
    filtered_dates: set[date] = set()
    for s in snapshots:
        acc = acct_map.get(s.account_id)
        cash_val = cash_holding_by_acct.get(s.account_id, Decimal("0.00"))
        if (
            acc
            and cash_val > 0
            and acc.current_balance > cash_val * Decimal("4")
            and abs(s.balance - cash_val) <= Decimal("1.00")
        ):
            # Ignore cash-only snapshot (e.g. SPAXX** balance from Activity CSV)
            continue
        snaps_by_acct[s.account_id].append(s)
        filtered_dates.add(s.snapshot_date)

    unique_dates = sorted(filtered_dates)
    if selected_accounts and effective_start <= today <= effective_end and (not unique_dates or unique_dates[-1] < today):
        unique_dates.append(today)

    history: list[dict[str, Any]] = []
    for dt in unique_dates:
        total_d = Decimal("0.00")
        by_account: dict[str, float] = {}
        for aid, acc in acct_map.items():
            chosen = None
            for s in snaps_by_acct.get(aid, []):
                if s.snapshot_date <= dt:
                    chosen = s.balance
                else:
                    break
            if chosen is None:
                if dt == today:
                    chosen = acc.current_balance
                else:
                    continue
            val = fx.convert(chosen, acc.currency, display_currency, dt).quantize(Decimal("0.01"))
            total_d += val
            by_account[str(aid)] = float(val)
        history.append(
            {
                "date": dt.isoformat(),
                "total_value": float(total_d.quantize(Decimal("0.01"))),
                "by_account": by_account,
            }
        )

    period_change = Decimal("0.00")
    period_change_pct = 0.0
    if len(history) >= 2:
        first_val = Decimal(str(history[0]["total_value"]))
        last_val = Decimal(str(history[-1]["total_value"]))
        period_change = (last_val - first_val).quantize(Decimal("0.01"))
        if first_val > 0:
            period_change_pct = round(float(period_change / first_val * 100), 2)

    # Contributions & dividends in selected window
    net_contributions = Decimal("0.00")
    dividends_interest = Decimal("0.00")
    inv_txs: list[Transaction] = []
    if acct_ids:
        tx_q = (
            select(Transaction)
            .where(
                and_(
                    Transaction.account_id.in_(acct_ids),
                    Transaction.is_excluded.is_(False),
                    Transaction.posted_date >= effective_start,
                    Transaction.posted_date <= effective_end,
                )
            )
            .options(selectinload(Transaction.category), selectinload(Transaction.account))
            .order_by(desc(Transaction.posted_date), desc(Transaction.created_at))
        )
        inv_txs = list(db.scalars(tx_q).all())
        _internal_trade_tokens = (
            "you bought",
            "you sold",
            "reinvestment",
            "purchase into core",
            "redemption from core",
            "exchange in",
            "exchange out",
        )
        for t in inv_txs:
            disp_amt = fx.convert(t.amount, t.currency, display_currency, t.posted_date)
            cat_name = t.category.name.lower() if t.category else ""
            cat_group = t.category.group_name if t.category else ""
            desc_low = (t.raw_description or "").lower()
            is_internal_trade = any(tok in desc_low for tok in _internal_trade_tokens)
            if disp_amt > 0 and ("dividend" in cat_name or "interest" in cat_name or "dividend" in desc_low or "interest earned" in desc_low):
                dividends_interest += disp_amt
            elif not is_internal_trade and (
                t.is_transfer
                or cat_group == "Savings"
                or "contribution" in cat_name
                or any(k in desc_low for k in ("electronic funds transfer", "direct deposit", "contribution", "funds received"))
            ):
                net_contributions += disp_amt

    net_contributions = net_contributions.quantize(Decimal("0.01"))
    dividends_interest = dividends_interest.quantize(Decimal("0.01"))
    has_growth_history = len(history) >= 2
    market_growth = (
        (period_change - net_contributions).quantize(Decimal("0.01"))
        if has_growth_history
        else Decimal("0.00")
    )

    # Per-account period change & holdings count
    all_holdings_rows = (
        list(
            db.scalars(
                select(InvestmentHolding)
                .where(InvestmentHolding.account_id.in_(acct_ids))
                .order_by(InvestmentHolding.snapshot_date.desc(), InvestmentHolding.current_value.desc())
            ).all()
        )
        if acct_ids
        else []
    )
    latest_date_by_acct: dict[Any, date] = {}
    latest_holdings: list[InvestmentHolding] = []
    for h in all_holdings_rows:
        if h.account_id not in latest_date_by_acct:
            latest_date_by_acct[h.account_id] = h.snapshot_date
        if h.snapshot_date == latest_date_by_acct[h.account_id]:
            latest_holdings.append(h)

    holdings_count_by_acct: dict[str, int] = defaultdict(int)
    for h in latest_holdings:
        holdings_count_by_acct[str(h.account_id)] += 1

    # Enrich accounts list with period change & holdings count
    enriched_accounts = []
    for acc in all_inv_accounts:
        aid = str(acc.id)
        curr_v = fx.convert(acc.current_balance, acc.currency, display_currency).quantize(Decimal("0.01"))
        snaps = snaps_by_acct.get(acc.id, [])
        if len(snaps) >= 2:
            start_v = fx.convert(snaps[0].balance, acc.currency, display_currency, snaps[0].snapshot_date)
            chg = (curr_v - start_v).quantize(Decimal("0.01"))
            chg_pct = round(float(chg / start_v * 100), 2) if start_v > 0 else 0.0
        else:
            chg = Decimal("0.00")
            chg_pct = 0.0
        enriched_accounts.append(
            {
                "id": aid,
                "name": acc.name,
                "institution_name": acc.institution.name if acc.institution else "",
                "logo_color": acc.institution.logo_color if acc.institution else "#0F766E",
                "mask_last4": acc.mask_last4,
                "currency": acc.currency,
                "current_value": float(curr_v),
                "period_change": float(chg),
                "period_change_pct": chg_pct,
                "last_imported_at": acc.last_imported_at.isoformat() if acc.last_imported_at else None,
                "latest_holdings_date": latest_date_by_acct[acc.id].isoformat() if acc.id in latest_date_by_acct else None,
                "holdings_count": holdings_count_by_acct.get(aid, 0),
            }
        )

    # Holdings output + cost basis totals + asset class allocation
    total_holdings_val = Decimal("0.00")
    total_cost_basis = Decimal("0.00")
    total_gain_loss = Decimal("0.00")
    has_cost_basis = False
    alloc_map: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    holdings_out = []

    for h in latest_holdings:
        disp_val = fx.convert(h.current_value, h.currency, display_currency, h.snapshot_date).quantize(Decimal("0.01"))
        disp_basis = (
            fx.convert(h.cost_basis, h.currency, display_currency, h.snapshot_date).quantize(Decimal("0.01"))
            if h.cost_basis is not None
            else None
        )
        disp_gl = (
            fx.convert(h.total_gain_loss, h.currency, display_currency, h.snapshot_date).quantize(Decimal("0.01"))
            if h.total_gain_loss is not None
            else ((disp_val - disp_basis).quantize(Decimal("0.01")) if disp_basis is not None else None)
        )
        gl_pct = (
            float(h.total_gain_loss_pct)
            if h.total_gain_loss_pct is not None
            else (round(float(disp_gl / disp_basis * 100), 2) if (disp_basis and disp_basis > 0 and disp_gl is not None) else None)
        )

        total_holdings_val += disp_val
        alloc_map[h.asset_class] += disp_val
        if disp_basis is not None:
            has_cost_basis = True
            total_cost_basis += disp_basis
            total_gain_loss += disp_gl if disp_gl is not None else (disp_val - disp_basis)

        acc = acct_map.get(h.account_id)
        holdings_out.append(
            {
                "id": str(h.id),
                "account_id": str(h.account_id),
                "account_name": acc.name if acc else "",
                "symbol": h.symbol,
                "description": h.description,
                "asset_class": h.asset_class,
                "snapshot_date": h.snapshot_date.isoformat(),
                "quantity": float(h.quantity) if h.quantity is not None else None,
                "last_price": float(h.last_price) if h.last_price is not None else None,
                "current_value": float(disp_val),
                "cost_basis": float(disp_basis) if disp_basis is not None else None,
                "total_gain_loss": float(disp_gl) if disp_gl is not None else None,
                "total_gain_loss_pct": gl_pct,
                "currency": h.currency,
                "weight_pct": 0.0,
            }
        )

    holdings_out.sort(key=lambda x: x["current_value"], reverse=True)
    for item in holdings_out:
        if total_holdings_val > 0:
            item["weight_pct"] = round(item["current_value"] / float(total_holdings_val) * 100, 1)

    alloc_colors = {
        "US Equity / Index": "#0F766E",
        "Equity / ETF": "#1D4ED8",
        "International Equity": "#0284C7",
        "Target Date Fund": "#059669",
        "Bonds / Fixed Income": "#B45309",
        "Cash / Money Market": "#64748B",
        "Manual & Liquid Assets": "#D97706",
    }
    alloc_totals = dict(alloc_map)
    alloc_denom = total_holdings_val
    if not account_id and manual_assets_total > 0:
        alloc_totals["Manual & Liquid Assets"] = alloc_totals.get("Manual & Liquid Assets", Decimal("0.00")) + manual_assets_total
        alloc_denom += manual_assets_total

    allocation = [
        {
            "asset_class": k,
            "amount": float(v.quantize(Decimal("0.01"))),
            "weight_pct": round(float(v / alloc_denom * 100), 1) if alloc_denom > 0 else 0.0,
            "color": alloc_colors.get(k, "#475569"),
        }
        for k, v in sorted(alloc_totals.items(), key=lambda x: x[1], reverse=True)
    ]

    recent_activity = [
        {
            "id": str(t.id),
            "posted_date": t.posted_date.isoformat(),
            "account_name": t.account.name if t.account else "",
            "merchant_name": t.merchant_name,
            "raw_description": t.raw_description,
            "category_name": t.category.name if t.category else "Investment Activity",
            "amount": float(t.amount),
            "display_amount": float(fx.convert(t.amount, t.currency, display_currency, t.posted_date)),
            "currency": t.currency,
            "is_transfer": t.is_transfer,
        }
        for t in inv_txs[:25]
    ]

    unrealized_pct = (
        round(float(total_gain_loss / total_cost_basis * 100), 2)
        if has_cost_basis and total_cost_basis > 0
        else None
    )

    return {
        "display_currency": display_currency,
        "months": months,
        "selected_account_id": str(account_id) if account_id else None,
        "total_value": float(total_value),
        "manual_assets_total": float(manual_assets_total),
        "combined_total": float((total_value + manual_assets_total).quantize(Decimal("0.01"))),
        "period_change": float(period_change),
        "period_change_pct": period_change_pct,
        "net_contributions": float(net_contributions),
        "market_growth": float(market_growth),
        "has_growth_history": has_growth_history,
        "dividends_interest": float(dividends_interest),
        "has_cost_basis": has_cost_basis,
        "total_cost_basis": float(total_cost_basis.quantize(Decimal("0.01"))) if has_cost_basis else None,
        "total_unrealized_gain_loss": float(total_gain_loss.quantize(Decimal("0.01"))) if has_cost_basis else None,
        "total_unrealized_gain_loss_pct": unrealized_pct,
        "history": history,
        "accounts": enriched_accounts,
        "manual_assets": manual_assets_out,
        "holdings": holdings_out,
        "allocation": allocation,
        "recent_activity": recent_activity,
    }


def compute_year_over_year(
    db: Session,
    display_currency: str = "USD",
    currency_filter: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any]:
    """Compute annual opening balance, earnings, expenses, investments, closing balance, and insights."""
    fx = FxConverter(db)
    today = date.today()
    curr_filt = currency_filter.upper() if currency_filter and currency_filter.upper() != "ALL" else None
    if start_date and end_date and start_date > end_date:
        start_date, end_date = end_date, start_date

    accounts = list(
        db.scalars(
            select(Account).where(
                and_(Account.is_hidden.is_(False), Account.include_in_net_worth.is_(True))
            )
        ).all()
    )
    if curr_filt:
        accounts = [a for a in accounts if (a.currency or "USD").upper() == curr_filt]
    accounts_map = {a.id: a for a in accounts}
    all_accounts_map = {a.id: a for a in db.scalars(select(Account)).all()}
    acct_ids = list(accounts_map.keys())

    snapshots = (
        list(
            db.scalars(
                select(BalanceSnapshot)
                .where(BalanceSnapshot.account_id.in_(acct_ids))
                .order_by(BalanceSnapshot.snapshot_date.asc())
            ).all()
        )
        if acct_ids
        else []
    )
    snaps_by_acct: dict[Any, list[BalanceSnapshot]] = defaultdict(list)
    for s in snapshots:
        snaps_by_acct[s.account_id].append(s)

    tx_conds = [Transaction.is_excluded.is_(False)]
    if start_date:
        tx_conds.append(Transaction.posted_date >= start_date)
    if end_date:
        tx_conds.append(Transaction.posted_date <= end_date)
    txs = list(
        db.scalars(
            select(Transaction)
            .where(and_(*tx_conds))
            .options(selectinload(Transaction.splits))
        ).all()
    )
    if curr_filt:
        txs = [t for t in txs if (t.currency or "USD").upper() == curr_filt]
    tx_by_id = {t.id: t for t in txs}
    categories = {c.id: c for c in db.scalars(select(Category)).all()}

    year_set: set[int] = set()
    for t in txs:
        year_set.add(t.posted_date.year)
    for s in snapshots:
        if start_date and s.snapshot_date < start_date:
            continue
        if end_date and s.snapshot_date > end_date:
            continue
        year_set.add(s.snapshot_date.year)

    if not year_set:
        return {
            "display_currency": display_currency,
            "years": [],
            "totals": {
                "earnings": 0.0,
                "expenses": 0.0,
                "investments": 0.0,
                "net_cash_flow": 0.0,
                "net_savings": 0.0,
                "savings_rate": 0.0,
                "overall_balance_change": 0.0,
            },
            "insights": [],
        }

    years_sorted = sorted(year_set)
    yearly_flow: dict[int, dict[str, Decimal]] = {
        y: {
            "earnings": Decimal("0.00"),
            "expenses": Decimal("0.00"),
            "investments": Decimal("0.00"),
        }
        for y in years_sorted
    }

    for tx in txs:
        yr = tx.posted_date.year
        if yr not in yearly_flow:
            continue

        tx_acct = all_accounts_map.get(tx.account_id)
        if tx_acct and tx_acct.type == "asset":
            continue
        if tx.is_transfer:
            if tx_acct and tx_acct.type == "investment":
                continue
            partner = tx_by_id.get(tx.transfer_pair_id) if tx.transfer_pair_id else None
            if partner is None and tx.transfer_pair_id:
                partner = db.get(Transaction, tx.transfer_pair_id)
            partner_acct = all_accounts_map.get(partner.account_id) if partner else None
            cat = categories.get(tx.category_id)
            is_inv_dest = bool(partner_acct and partner_acct.type == "investment")
            is_savings_cat = bool(cat and cat.group_name == "Savings")
            if is_inv_dest or (partner is None and is_savings_cat):
                disp_amt = fx.convert(tx.amount, tx.currency, display_currency, tx.posted_date)
                if disp_amt < 0:
                    yearly_flow[yr]["investments"] += abs(disp_amt)
                elif disp_amt > 0:
                    yearly_flow[yr]["investments"] -= disp_amt
            continue

        tx_curr = (tx.currency or "USD").upper()
        raw_parts = (
            [(sp.category_id or tx.category_id, sp.amount) for sp in tx.splits]
            if tx.splits
            else [(tx.category_id, tx.amount)]
        )
        for cat_id, raw_amt in raw_parts:
            amt = fx.convert(raw_amt, tx_curr, display_currency, tx.posted_date)
            cat = categories.get(cat_id)
            if cat and cat.group_name == "Transfer":
                continue
            if cat and cat.group_name == "Savings":
                if amt < 0:
                    yearly_flow[yr]["investments"] += abs(amt)
                elif amt > 0:
                    yearly_flow[yr]["investments"] -= amt
                continue
            if amt > 0:
                yearly_flow[yr]["earnings"] += amt
            elif amt < 0:
                yearly_flow[yr]["expenses"] += abs(amt)

    def _net_worth_for_year_bound(year: int, is_opening: bool) -> tuple[Decimal, str]:
        total = Decimal("0.00")
        used_fallback = False
        used_prior = False
        bound_date = date(year - 1, 12, 31) if is_opening else min(date(year, 12, 31), today)
        fx_date = date(year, 1, 1) if is_opening else bound_date

        for acc in accounts:
            acc_snaps = snaps_by_acct.get(acc.id, [])
            chosen: Decimal | None = None
            if is_opening:
                # Prefer latest snapshot on or before Dec 31 of prior year
                for s in acc_snaps:
                    if s.snapshot_date <= bound_date:
                        chosen = s.balance
                    else:
                        break
                if chosen is not None:
                    used_prior = True
                else:
                    # Fallback to earliest snapshot inside this year
                    for s in acc_snaps:
                        if s.snapshot_date.year == year:
                            chosen = s.balance
                            used_fallback = True
                            break
            else:
                for s in acc_snaps:
                    if s.snapshot_date <= bound_date:
                        chosen = s.balance
                    else:
                        break
                if chosen is None and year == today.year:
                    chosen = acc.current_balance

            if chosen is None:
                continue
            val = fx.convert(chosen, acc.currency, display_currency, fx_date)
            if acc.is_liability:
                total -= abs(val)
            else:
                total += val

        source = "prior_year_end" if used_prior and not used_fallback else ("mixed" if used_prior and used_fallback else "earliest_snapshot")
        return total.quantize(Decimal("0.01")), source

    def _pct_change(curr: Decimal, prev: Decimal) -> float | None:
        if prev == 0:
            return None
        return round(float((curr - prev) / abs(prev) * 100), 1)

    year_rows: list[dict[str, Any]] = []
    prev_row_dec: dict[str, Decimal] | None = None

    for y in years_sorted:
        opening_bal, opening_source = _net_worth_for_year_bound(y, is_opening=True)
        closing_bal, _ = _net_worth_for_year_bound(y, is_opening=False)
        earn = yearly_flow[y]["earnings"].quantize(Decimal("0.01"))
        exp = yearly_flow[y]["expenses"].quantize(Decimal("0.01"))
        inv = yearly_flow[y]["investments"].quantize(Decimal("0.01"))
        net_savings = (earn - exp).quantize(Decimal("0.01"))
        cash_left = (earn - exp - inv).quantize(Decimal("0.01"))
        bal_change = (closing_bal - opening_bal).quantize(Decimal("0.01"))
        savings_rate = round(float(net_savings / earn * 100), 1) if earn > 0 else 0.0
        invest_rate = round(float(inv / earn * 100), 1) if earn > 0 else 0.0

        row = {
            "year": y,
            "is_ytd": y == today.year,
            "opening_balance": float(opening_bal),
            "opening_source": opening_source,
            "earnings": float(earn),
            "expenses": float(exp),
            "investments": float(inv),
            "cash_left": float(cash_left),
            "net_savings": float(net_savings),
            "closing_balance": float(closing_bal),
            "balance_change": float(bal_change),
            "savings_rate": savings_rate,
            "investment_rate": invest_rate,
            "earnings_yoy_pct": _pct_change(earn, prev_row_dec["earnings"]) if prev_row_dec else None,
            "expenses_yoy_pct": _pct_change(exp, prev_row_dec["expenses"]) if prev_row_dec else None,
            "investments_yoy_pct": _pct_change(inv, prev_row_dec["investments"]) if prev_row_dec else None,
            "closing_yoy_pct": _pct_change(closing_bal, prev_row_dec["closing_balance"]) if prev_row_dec else None,
        }
        year_rows.append(row)
        prev_row_dec = {
            "earnings": earn,
            "expenses": exp,
            "investments": inv,
            "closing_balance": closing_bal,
        }

    tot_earn = sum((yearly_flow[y]["earnings"] for y in years_sorted), Decimal("0.00")).quantize(Decimal("0.01"))
    tot_exp = sum((yearly_flow[y]["expenses"] for y in years_sorted), Decimal("0.00")).quantize(Decimal("0.01"))
    tot_inv = sum((yearly_flow[y]["investments"] for y in years_sorted), Decimal("0.00")).quantize(Decimal("0.01"))
    tot_net_savings = (tot_earn - tot_exp).quantize(Decimal("0.01"))
    tot_cash_left = (tot_earn - tot_exp - tot_inv).quantize(Decimal("0.01"))
    tot_savings_rate = round(float(tot_net_savings / tot_earn * 100), 1) if tot_earn > 0 else 0.0
    overall_bal_change = (
        round(year_rows[-1]["closing_balance"] - year_rows[0]["opening_balance"], 2)
        if year_rows
        else 0.0
    )

    # Plain-English deterministic insights
    insights: list[dict[str, str]] = []
    if year_rows:
        latest = year_rows[-1]
        best_savings = max(year_rows, key=lambda r: r["net_savings"])
        if best_savings["net_savings"] > 0:
            insights.append(
                {
                    "title": f"Strongest savings year: {best_savings['year']}",
                    "detail": f"Kept {best_savings['savings_rate']}% of earnings ({display_currency} {best_savings['net_savings']:,.2f} saved before investments).",
                    "tone": "positive",
                }
            )
        if len(year_rows) >= 2:
            prev = year_rows[-2]
            if latest["earnings_yoy_pct"] is not None:
                direction = "up" if latest["earnings_yoy_pct"] >= 0 else "down"
                insights.append(
                    {
                        "title": f"Earnings are {direction} {abs(latest['earnings_yoy_pct'])}% vs {prev['year']}",
                        "detail": f"{latest['year']}{' (YTD)' if latest['is_ytd'] else ''} earnings stand at {display_currency} {latest['earnings']:,.2f} compared to {display_currency} {prev['earnings']:,.2f} in {prev['year']}.",
                        "tone": "positive" if latest["earnings_yoy_pct"] >= 0 else "warning",
                    }
                )
            if latest["expenses_yoy_pct"] is not None:
                direction = "higher" if latest["expenses_yoy_pct"] > 0 else "lower"
                insights.append(
                    {
                        "title": f"Spending is {abs(latest['expenses_yoy_pct'])}% {direction} than {prev['year']}",
                        "detail": f"{latest['year']}{' (YTD)' if latest['is_ytd'] else ''} expenses total {display_currency} {latest['expenses']:,.2f} vs {display_currency} {prev['expenses']:,.2f} in {prev['year']}.",
                        "tone": "warning" if latest["expenses_yoy_pct"] > 5 else "positive",
                    }
                )
            if overall_bal_change != 0:
                word = "grew" if overall_bal_change > 0 else "dropped"
                insights.append(
                    {
                        "title": f"Net worth {word} across {len(year_rows)} years",
                        "detail": f"Moved from {display_currency} {year_rows[0]['opening_balance']:,.2f} to {display_currency} {latest['closing_balance']:,.2f} ({'+' if overall_bal_change > 0 else ''}{display_currency} {overall_bal_change:,.2f}).",
                        "tone": "positive" if overall_bal_change > 0 else "warning",
                    }
                )
        else:
            insights.append(
                {
                    "title": f"{latest['year']} snapshot ready",
                    "detail": f"You invested {latest['investment_rate']}% of earnings ({display_currency} {latest['investments']:,.2f}). Import earlier years' statements to unlock year-over-year comparisons.",
                    "tone": "neutral",
                }
            )

    return {
        "display_currency": display_currency,
        "years": year_rows,
        "totals": {
            "earnings": float(tot_earn),
            "expenses": float(tot_exp),
            "investments": float(tot_inv),
            "cash_left": float(tot_cash_left),
            "net_savings": float(tot_net_savings),
            "savings_rate": tot_savings_rate,
            "overall_balance_change": overall_bal_change,
        },
        "insights": insights,
    }

