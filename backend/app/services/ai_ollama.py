from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from statistics import mean, stdev
from typing import Any

import httpx
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.models import (
    AiConversationMessage,
    AppSetting,
    Category,
    RecurringSeries,
    Transaction,
)
from app.services.analytics import (
    compute_budgets_for_month,
    compute_cash_flow,
    compute_net_worth,
)
from app.services.fx import FxConverter


def get_ollama_config(db: Session) -> tuple[str, str]:
    cfg = db.get(AppSetting, "app_config")
    val = cfg.value if cfg else {}
    return (
        val.get("ollama_base_url") or settings.ollama_base_url,
        val.get("ollama_model") or settings.ollama_model,
    )


async def check_ollama_status(db: Session) -> dict[str, Any]:
    base_url, model = get_ollama_config(db)
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{base_url.rstrip('/')}/api/tags")
            resp.raise_for_status()
            data = resp.json()
            models = [m.get("name") for m in data.get("models", []) if m.get("name")]
            return {
                "reachable": True,
                "base_url": base_url,
                "configured_model": model,
                "model_available": any(model == m or m.startswith(f"{model}:") for m in models),
                "available_models": models,
            }
    except Exception as exc:
        return {
            "reachable": False,
            "base_url": base_url,
            "configured_model": model,
            "model_available": False,
            "available_models": [],
            "error": str(exc),
        }


# --- Deterministic Read-Only Financial Tools (AI never guesses math) ---

def tool_get_net_worth(db: Session, display_currency: str = "USD", months: int = 6) -> dict[str, Any]:
    data = compute_net_worth(db, display_currency=display_currency, months=months)
    return {
        "display_currency": data["display_currency"],
        "net_worth": data["net_worth"],
        "total_assets": data["total_assets"],
        "total_liabilities": data["total_liabilities"],
        "change_over_period": data["change_amount"],
        "change_pct": data["change_pct"],
        "by_account_type": data["by_type"],
    }


def tool_get_cash_flow(
    db: Session,
    display_currency: str = "USD",
    months: int = 6,
    target_month: str | None = None,
) -> dict[str, Any]:
    return compute_cash_flow(
        db,
        months=months,
        display_currency=display_currency,
        target_month=target_month,
    )


def tool_get_budget_status(
    db: Session,
    display_currency: str = "USD",
    month: str | None = None,
) -> dict[str, Any]:
    m = month or date.today().strftime("%Y-%m")
    return compute_budgets_for_month(db, month_str=m, display_currency=display_currency)


def tool_get_recurring_bills(db: Session, display_currency: str = "USD") -> dict[str, Any]:
    fx = FxConverter(db)
    rows = list(
        db.scalars(
            select(RecurringSeries)
            .where(RecurringSeries.status.in_(["active", "price_changed"]))
            .order_by(RecurringSeries.expected_amount.desc())
        ).all()
    )
    items = []
    monthly_total = Decimal("0.00")
    mult = {"weekly": Decimal("4.33"), "biweekly": Decimal("2.17"), "monthly": Decimal("1"), "quarterly": Decimal("0.333"), "annual": Decimal("0.0833")}
    for r in rows:
        disp = fx.convert(r.expected_amount, r.currency, display_currency)
        monthly_total += disp * mult.get(r.cadence, Decimal("1"))
        items.append(
            {
                "merchant": r.merchant_name,
                "cadence": r.cadence,
                "amount": float(r.expected_amount),
                "currency": r.currency,
                "display_amount": float(disp),
                "status": r.status,
                "previous_amount": float(r.previous_amount) if r.previous_amount else None,
                "next_expected_date": r.next_expected_date.isoformat(),
            }
        )
    return {
        "display_currency": display_currency,
        "estimated_monthly_recurring": float(monthly_total.quantize(Decimal("0.01"))),
        "price_hikes": [i for i in items if i["status"] == "price_changed"],
        "bills": items,
    }


def tool_search_transactions(
    db: Session,
    query: str = "",
    category_name: str | None = None,
    days: int = 90,
    display_currency: str = "USD",
) -> dict[str, Any]:
    fx = FxConverter(db)
    cutoff = date.today() - timedelta(days=days)
    stmt = (
        select(Transaction)
        .where(
            Transaction.posted_date >= cutoff,
            Transaction.is_transfer.is_(False),
            Transaction.is_excluded.is_(False),
        )
        .options(selectinload(Transaction.account), selectinload(Transaction.category))
        .order_by(desc(Transaction.posted_date))
    )
    txs = list(db.scalars(stmt).all())
    q_low = (query or "").strip().lower()
    cat_low = (category_name or "").strip().lower()

    matched = []
    total_spent = Decimal("0.00")
    total_inflow = Decimal("0.00")

    for t in txs:
        if q_low and q_low not in f"{t.merchant_name} {t.raw_description} {t.account.name if t.account else ''}".lower():
            continue
        if cat_low and (not t.category or cat_low not in t.category.name.lower()):
            continue
        disp = fx.convert(t.amount, t.currency, display_currency, t.posted_date)
        if disp < 0:
            total_spent += abs(disp)
        else:
            total_inflow += disp
        matched.append(
            {
                "date": t.posted_date.isoformat(),
                "merchant": t.merchant_name,
                "account": t.account.name if t.account else "",
                "category": t.category.name if t.category else "Uncategorized",
                "amount": float(t.amount),
                "currency": t.currency,
                "display_amount": float(disp),
            }
        )

    return {
        "query": query,
        "category_filter": category_name,
        "days": days,
        "display_currency": display_currency,
        "match_count": len(matched),
        "total_spent": float(total_spent.quantize(Decimal("0.01"))),
        "total_inflow": float(total_inflow.quantize(Decimal("0.01"))),
        "transactions": matched[:25],
    }


def detect_spending_anomalies(
    db: Session, display_currency: str = "USD"
) -> dict[str, Any]:
    """Compare current month category spending against prior 5-month baseline (100% deterministic)."""
    fx = FxConverter(db)
    today = date.today()
    curr_month = today.strftime("%Y-%m")
    cutoff = today - timedelta(days=185)

    txs = list(
        db.scalars(
            select(Transaction)
            .where(
                Transaction.is_transfer.is_(False),
                Transaction.is_excluded.is_(False),
                Transaction.amount < 0,
                Transaction.posted_date >= cutoff,
            )
            .options(selectinload(Transaction.category))
        ).all()
    )

    by_cat_month: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for t in txs:
        cat_name = t.category.name if t.category else "Uncategorized"
        mk = t.posted_date.strftime("%Y-%m")
        disp = float(abs(fx.convert(t.amount, t.currency, display_currency, t.posted_date)))
        by_cat_month[cat_name][mk] += disp

    anomalies = []
    for cat_name, month_map in by_cat_month.items():
        curr_val = month_map.get(curr_month, 0.0)
        hist_vals = [v for mk, v in month_map.items() if mk != curr_month]
        if len(hist_vals) < 2 or curr_val < 25:
            continue
        avg_val = mean(hist_vals)
        sd = stdev(hist_vals) if len(hist_vals) >= 2 else 0.0
        pct_above = ((curr_val - avg_val) / avg_val * 100) if avg_val > 0 else 0.0
        if pct_above >= 25.0 and (sd == 0 or (curr_val - avg_val) >= max(35.0, 1.2 * sd)):
            anomalies.append(
                {
                    "category": cat_name,
                    "current_month_spent": round(curr_val, 2),
                    "historical_avg": round(avg_val, 2),
                    "percent_above_avg": round(pct_above, 1),
                    "severity": "high" if pct_above >= 50 else "medium",
                    "currency": display_currency,
                }
            )

    anomalies.sort(key=lambda x: x["percent_above_avg"], reverse=True)

    # Also surface recurring price hikes
    price_hikes = [
        {
            "merchant": r.merchant_name,
            "previous_amount": float(r.previous_amount),
            "new_amount": float(r.expected_amount),
            "delta": float((r.expected_amount - r.previous_amount).quantize(Decimal("0.01"))),
            "currency": r.currency,
        }
        for r in db.scalars(
            select(RecurringSeries).where(
                RecurringSeries.status == "price_changed",
                RecurringSeries.previous_amount.is_not(None),
            )
        ).all()
    ]

    return {
        "month": curr_month,
        "display_currency": display_currency,
        "anomalies": anomalies,
        "price_hikes": price_hikes,
    }


def suggest_categories_for_uncategorized(db: Session, limit: int = 15) -> list[dict[str, Any]]:
    """Suggest categories for uncategorized merchants using learned history + heuristics."""
    categories = list(db.scalars(select(Category)).all())
    cat_by_name = {c.name.lower(): c for c in categories}

    # Build merchant -> category frequency map from categorized transactions
    known_map: dict[str, dict[Any, int]] = defaultdict(lambda: defaultdict(int))
    for tx in db.scalars(select(Transaction).where(Transaction.category_id.is_not(None))).all():
        key = tx.merchant_name.strip().lower()
        known_map[key][tx.category_id] += 1

    uncat = list(
        db.scalars(
            select(Transaction)
            .where(Transaction.category_id.is_(None), Transaction.is_transfer.is_(False))
            .order_by(desc(Transaction.posted_date))
            .limit(100)
        ).all()
    )

    seen_merchants: set[str] = set()
    suggestions = []
    for tx in uncat:
        m_key = tx.merchant_name.strip().lower()
        if m_key in seen_merchants:
            continue
        seen_merchants.add(m_key)

        suggested_cat = None
        reason = "Heuristic match"

        if m_key in known_map:
            top_cat_id = max(known_map[m_key].items(), key=lambda x: x[1])[0]
            suggested_cat = next((c for c in categories if c.id == top_cat_id), None)
            reason = "Previously categorized merchant"
        else:
            text = f"{tx.merchant_name} {tx.raw_description}".lower()
            heuristics = [
                (("market", "grocery", "foods", "mart"), "Groceries"),
                (("cafe", "coffee", "grill", "bistro", "kitchen", "bakery"), "Dining & Coffee"),
                (("air", "hotel", "resort", "flight"), "Travel & Flights"),
                (("uber", "lyft", "shell", "exxon", "parking"), "Transport & Rideshare"),
                (("pharmacy", "clinic", "hospital", "gym"), "Health & Fitness"),
                (("swiggy", "zomato", "upi", "india"), "India Local & Family"),
                (("amazon", "store", "shop"), "Shopping"),
            ]
            for words, cname in heuristics:
                if any(w in text for w in words):
                    suggested_cat = cat_by_name.get(cname.lower())
                    break

        if suggested_cat:
            suggestions.append(
                {
                    "transaction_id": str(tx.id),
                    "merchant_name": tx.merchant_name,
                    "sample_amount": float(tx.amount),
                    "currency": tx.currency,
                    "suggested_category_id": str(suggested_cat.id),
                    "suggested_category_name": suggested_cat.name,
                    "reason": reason,
                }
            )
        if len(suggestions) >= limit:
            break

    return suggestions


OLLAMA_TOOLS_SPEC = [
    {
        "type": "function",
        "function": {
            "name": "get_net_worth",
            "description": "Get exact current net worth, total assets, total liabilities, and breakdown by account type.",
            "parameters": {
                "type": "object",
                "properties": {
                    "months": {"type": "integer", "description": "Lookback months (default 6)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_cash_flow",
            "description": "Get exact monthly income, expenses, savings rate, category spending breakdown, and top merchants.",
            "parameters": {
                "type": "object",
                "properties": {
                    "months": {"type": "integer", "description": "Number of months to include (default 6)"},
                    "target_month": {"type": "string", "description": "Optional YYYY-MM month for detailed category breakdown"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_budget_status",
            "description": "Get exact monthly budget targets, spent amounts, remaining amounts, and pace status.",
            "parameters": {
                "type": "object",
                "properties": {
                    "month": {"type": "string", "description": "Month in YYYY-MM format"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_recurring_bills",
            "description": "Get detected recurring bills, subscriptions, and any subscription price hikes.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_transactions",
            "description": "Search transactions by merchant/account keyword or category name over recent days and return exact totals.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Merchant, description, or account keyword (e.g. 'Amex', 'Uber', 'IDFC')"},
                    "category_name": {"type": "string", "description": "Optional category name filter (e.g. 'Dining', 'Groceries')"},
                    "days": {"type": "integer", "description": "Lookback window in days (default 90)"},
                },
            },
        },
    },
]


def _execute_tool(db: Session, name: str, args: dict[str, Any], display_currency: str) -> dict[str, Any]:
    if name == "get_net_worth":
        return tool_get_net_worth(db, display_currency=display_currency, months=int(args.get("months", 6)))
    if name == "get_cash_flow":
        return tool_get_cash_flow(
            db,
            display_currency=display_currency,
            months=int(args.get("months", 6)),
            target_month=args.get("target_month"),
        )
    if name == "get_budget_status":
        return tool_get_budget_status(db, display_currency=display_currency, month=args.get("month"))
    if name == "get_recurring_bills":
        return tool_get_recurring_bills(db, display_currency=display_currency)
    if name == "search_transactions":
        return tool_search_transactions(
            db,
            query=str(args.get("query", "")),
            category_name=args.get("category_name"),
            days=int(args.get("days", 90)),
            display_currency=display_currency,
        )
    return {"error": f"Unknown tool {name}"}


def _deterministic_offline_answer(
    db: Session, user_message: str, display_currency: str
) -> tuple[str, list[dict[str, Any]]]:
    """Fallback when Ollama isn't running: still runs exact backend tools and gives a clear summary."""
    sym = "₹" if display_currency == "INR" else "$"
    low = user_message.lower()
    used_tools: list[dict[str, Any]] = []

    if any(k in low for k in ("net worth", "asset", "liabilit", "wealth")):
        res = tool_get_net_worth(db, display_currency=display_currency)
        used_tools.append({"tool": "get_net_worth", "result": res})
        reply = (
            f"Your current net worth is **{sym}{res['net_worth']:,.2f}** "
            f"(Assets: {sym}{res['total_assets']:,.2f}, Liabilities: {sym}{res['total_liabilities']:,.2f}). "
            f"Over the last 6 months it changed by **{sym}{res['change_over_period']:+,.2f}** ({res['change_pct']:+.1f}%)."
        )
    elif any(k in low for k in ("subscription", "recurring", "bill", "price hike", "increased")):
        res = tool_get_recurring_bills(db, display_currency=display_currency)
        used_tools.append({"tool": "get_recurring_bills", "result": res})
        hikes = res["price_hikes"]
        hike_txt = (
            " Price increases detected: "
            + ", ".join(
                f"{h['merchant']} ({h['currency']} {h['previous_amount']:.2f} → {h['amount']:.2f})"
                for h in hikes
            )
            + "."
            if hikes
            else " No subscription price hikes detected."
        )
        reply = (
            f"You have **{len(res['bills'])} active recurring bills** totaling roughly "
            f"**{sym}{res['estimated_monthly_recurring']:,.2f}/month**.{hike_txt}"
        )
    elif any(k in low for k in ("budget", "over", "pace", "limit")):
        res = tool_get_budget_status(db, display_currency=display_currency)
        used_tools.append({"tool": "get_budget_status", "result": res})
        over = [i["category_name"] for i in res["items"] if i["pace_status"] == "over_budget"]
        over_txt = f" Categories over budget: {', '.join(over)}." if over else " All budgeted categories are within limit."
        reply = (
            f"For **{res['month']}** (day {res['day_of_month']} of {res['days_in_month']}), you have spent "
            f"**{sym}{res['total_spent']:,.2f}** of your **{sym}{res['total_budgeted']:,.2f}** total budget "
            f"(remaining: {sym}{res['total_remaining']:,.2f}).{over_txt}"
        )
    else:
        cf = tool_get_cash_flow(db, display_currency=display_currency)
        used_tools.append({"tool": "get_cash_flow", "result": cf})
        s = cf["summary"]
        top_cats = ", ".join(f"{c['name']} ({sym}{c['amount']:,.2f})" for c in cf["by_category"][:4])
        reply = (
            f"In **{s['month']}**, income is **{sym}{s['income']:,.2f}**, expenses are **{sym}{s['expenses']:,.2f}**, "
            f"net savings are **{sym}{s['net_savings']:,.2f}** ({s['savings_rate']}% savings rate). "
            f"Top spending categories: {top_cats or 'none yet'}."
        )

    reply += (
        "\n\n*(Answered using VaultFlow's exact local analytics engine. Start Ollama on your computer "
        "for full conversational LLM analysis over these same deterministic numbers.)*"
    )
    return reply, used_tools


async def ask_local_ai(
    db: Session,
    user_message: str,
    display_currency: str = "USD",
    model_override: str | None = None,
) -> dict[str, Any]:
    base_url, default_model = get_ollama_config(db)
    model = model_override or default_model

    # Persist user message
    user_row = AiConversationMessage(role="user", content=user_message)
    db.add(user_row)
    db.commit()

    system_prompt = (
        "You are VaultFlow, a private, 100% local personal finance assistant. "
        f"The user's active display currency is {display_currency}. "
        "ALWAYS call the provided financial tools to get exact figures — NEVER invent or guess dollar or rupee amounts. "
        "Keep answers concise, clear, and actionable, citing exact numbers returned by the tools."
    )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_message},
    ]
    recorded_tools: list[dict[str, Any]] = []
    used_ollama = False

    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            for _ in range(3):
                resp = await client.post(
                    f"{base_url.rstrip('/')}/api/chat",
                    json={
                        "model": model,
                        "messages": messages,
                        "tools": OLLAMA_TOOLS_SPEC,
                        "stream": False,
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                used_ollama = True
                msg = data.get("message", {})
                tool_calls = msg.get("tool_calls") or []

                if not tool_calls:
                    answer_text = msg.get("content") or "No response returned by Ollama."
                    break

                messages.append(msg)
                for tc in tool_calls:
                    fn = tc.get("function", {})
                    fn_name = fn.get("name", "")
                    fn_args = fn.get("arguments") or {}
                    if isinstance(fn_args, str):
                        try:
                            fn_args = json.loads(fn_args)
                        except Exception:
                            fn_args = {}
                    result = _execute_tool(db, fn_name, fn_args, display_currency)
                    recorded_tools.append({"tool": fn_name, "args": fn_args, "result": result})
                    messages.append(
                        {
                            "role": "tool",
                            "content": json.dumps(result),
                        }
                    )
            else:
                answer_text = "I gathered the financial data above—let me know if you'd like a deeper breakdown."
    except Exception:
        answer_text, recorded_tools = _deterministic_offline_answer(db, user_message, display_currency)

    assistant_row = AiConversationMessage(
        role="assistant",
        content=answer_text,
        tool_calls=recorded_tools,
    )
    db.add(assistant_row)
    db.commit()
    db.refresh(assistant_row)

    return {
        "id": str(assistant_row.id),
        "role": "assistant",
        "content": assistant_row.content,
        "tool_calls": recorded_tools,
        "used_ollama": used_ollama,
        "model": model if used_ollama else "deterministic-local",
        "created_at": assistant_row.created_at.isoformat(),
    }
