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


_FALLBACK_HEURISTICS: list[tuple[tuple[str, ...], str]] = [
    (("market", "grocery", "grocer", "foods", "mart", "trader joe", "costco", "safeway", "kroger", "sprouts"), "Groceries"),
    (("cafe", "coffee", "starbucks", "grill", "bistro", "kitchen", "bakery", "restaurant", "pizza", "sushi", "chipotle"), "Dining & Coffee"),
    (("air", "airline", "delta", "united", "hotel", "marriott", "hilton", "airbnb", "resort", "flight"), "Travel & Flights"),
    (("uber", "lyft", "shell", "exxon", "chevron", "gas", "fuel", "parking", "transit"), "Transport & Rideshare"),
    (("pharmacy", "cvs", "walgreens", "clinic", "hospital", "dental", "medical", "gym", "fitness"), "Health & Fitness"),
    (("netflix", "spotify", "hulu", "icloud", "youtube", "chatgpt", "subscription"), "Subscriptions"),
    (("xfinity", "comcast", "verizon", "at&t", "electric", "water utility", "airtel", "jio"), "Utilities & Internet"),
    (("geico", "progressive", "state farm", "insurance"), "Insurance"),
    (("rent", "apartments", "mortgage"), "Rent & Housing"),
    (("swiggy", "zomato", "blinkit", "zepto", "upi", "india"), "India Local & Family"),
    (("amazon", "target", "walmart", "best buy", "store", "shop"), "Shopping"),
    (("payroll", "salary", "direct dep"), "Salary & Payroll"),
    (("dividend", "interest"), "Interest & Dividends"),
]


def _collect_uncategorized_groups(
    db: Session,
) -> tuple[
    list[Category],
    dict[str, dict[Any, int]],
    list[tuple[str, str]],
    list[dict[str, Any]],
    int,
]:
    categories = list(db.scalars(select(Category)).all())
    cat_by_id = {c.id: c for c in categories}

    # Build merchant -> category frequency map from all previously categorized transactions
    known_map: dict[str, dict[Any, int]] = defaultdict(lambda: defaultdict(int))
    merchant_display: dict[str, str] = {}
    for tx in db.scalars(select(Transaction).where(Transaction.category_id.is_not(None))).all():
        key = (tx.merchant_name or "").strip().lower()
        if not key:
            continue
        known_map[key][tx.category_id] += 1
        merchant_display.setdefault(key, tx.merchant_name.strip())

    # Top user examples (few-shot learning context for local Ollama)
    ranked_examples: list[tuple[int, str, str]] = []
    for m_key, counts in known_map.items():
        top_cat_id, freq = max(counts.items(), key=lambda x: x[1])
        cat = cat_by_id.get(top_cat_id)
        if cat:
            ranked_examples.append((freq, merchant_display[m_key], cat.name))
    ranked_examples.sort(key=lambda x: x[0], reverse=True)
    few_shot_examples = [(m, c) for _, m, c in ranked_examples[:25]]

    uncat = list(
        db.scalars(
            select(Transaction)
            .where(Transaction.category_id.is_(None), Transaction.is_transfer.is_(False))
            .order_by(desc(Transaction.posted_date))
        ).all()
    )

    groups_by_key: dict[str, dict[str, Any]] = {}
    for tx in uncat:
        m_key = (tx.merchant_name or "").strip().lower()
        if not m_key:
            continue
        if m_key not in groups_by_key:
            groups_by_key[m_key] = {
                "merchant_key": m_key,
                "merchant_name": tx.merchant_name.strip(),
                "sample_tx": tx,
                "matching_count": 1,
            }
        else:
            groups_by_key[m_key]["matching_count"] += 1

    groups = sorted(
        groups_by_key.values(),
        key=lambda g: (-g["matching_count"], -(g["sample_tx"].posted_date.toordinal() if g["sample_tx"].posted_date else 0), g["merchant_key"]),
    )
    return categories, known_map, few_shot_examples, groups, len(uncat)


def _match_heuristic_category(tx: Transaction, cat_by_name: dict[str, Category]) -> Category | None:
    text = f"{tx.merchant_name} {tx.raw_description}".lower()
    for words, cname in _FALLBACK_HEURISTICS:
        if any(w in text for w in words):
            cat = cat_by_name.get(cname.lower())
            if cat:
                return cat
    return None


def suggest_categories_for_uncategorized(db: Session, limit: int = 15) -> list[dict[str, Any]]:
    """Suggest categories for uncategorized merchants using learned history + local heuristics."""
    categories, known_map, _, groups, _ = _collect_uncategorized_groups(db)
    cat_by_id = {c.id: c for c in categories}
    cat_by_name = {c.name.lower(): c for c in categories}

    suggestions: list[dict[str, Any]] = []
    for g in groups:
        tx: Transaction = g["sample_tx"]
        m_key = g["merchant_key"]
        suggested_cat: Category | None = None
        source = "heuristic"
        confidence = "medium"
        reason = "Keyword match"

        if m_key in known_map:
            top_cat_id = max(known_map[m_key].items(), key=lambda x: x[1])[0]
            suggested_cat = cat_by_id.get(top_cat_id)
            source = "history"
            confidence = "high"
            reason = "Learned from your past categorizations"
        else:
            suggested_cat = _match_heuristic_category(tx, cat_by_name)

        if suggested_cat:
            suggestions.append(
                {
                    "transaction_id": str(tx.id),
                    "merchant_name": g["merchant_name"],
                    "raw_description": tx.raw_description,
                    "sample_amount": float(tx.amount),
                    "currency": tx.currency,
                    "matching_count": g["matching_count"],
                    "suggested_category_id": str(suggested_cat.id),
                    "suggested_category_name": suggested_cat.name,
                    "source": source,
                    "confidence": confidence,
                    "reason": reason,
                }
            )
        if len(suggestions) >= limit:
            break

    return suggestions


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    text = (raw_text or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(text[start : end + 1])
                return parsed if isinstance(parsed, dict) else None
            except Exception:
                return None
    return None


async def suggest_categories_with_ai(
    db: Session,
    *,
    limit: int = 25,
    page: int = 1,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Categorize uncategorized merchants 100% locally with full pagination.

    Pipeline per page: learned history -> local keyword heuristics -> local Ollama LLM
    -> manual fallback (so every uncategorized merchant can be categorized or left uncategorized).
    """
    base_url, model = get_ollama_config(db)
    categories, known_map, few_shot_examples, groups, total_uncat_txs = _collect_uncategorized_groups(db)
    cat_by_id = {c.id: c for c in categories}
    cat_by_name = {c.name.lower(): c for c in categories}
    # Also support "Parent > Child" or "Parent › Child" lookups
    cat_by_full: dict[str, Category] = {}
    for c in categories:
        if c.parent_id and c.parent_id in cat_by_id:
            parent_name = cat_by_id[c.parent_id].name
            cat_by_full[f"{parent_name} > {c.name}".lower()] = c
            cat_by_full[f"{parent_name} › {c.name}".lower()] = c

    page_size = max(1, min(50, limit))
    total_merchants = len(groups)
    total_pages = max(1, (total_merchants + page_size - 1) // page_size) if total_merchants > 0 else 1
    safe_page = max(1, min(page, total_pages))
    start_idx = (safe_page - 1) * page_size
    page_groups = groups[start_idx : start_idx + page_size]

    suggestions_by_key: dict[str, dict[str, Any]] = {}
    unmatched_groups: list[dict[str, Any]] = []

    for g in page_groups:
        tx: Transaction = g["sample_tx"]
        m_key = g["merchant_key"]

        if m_key in known_map:
            top_cat_id = max(known_map[m_key].items(), key=lambda x: x[1])[0]
            cat = cat_by_id.get(top_cat_id)
            if cat:
                suggestions_by_key[m_key] = {
                    "transaction_id": str(tx.id),
                    "merchant_name": g["merchant_name"],
                    "raw_description": tx.raw_description,
                    "sample_amount": float(tx.amount),
                    "currency": tx.currency,
                    "matching_count": g["matching_count"],
                    "suggested_category_id": str(cat.id),
                    "suggested_category_name": cat.name,
                    "source": "history",
                    "confidence": "high",
                    "reason": "Learned from your past categorizations",
                }
                continue

        heur_cat = _match_heuristic_category(tx, cat_by_name)
        if heur_cat:
            suggestions_by_key[m_key] = {
                "transaction_id": str(tx.id),
                "merchant_name": g["merchant_name"],
                "raw_description": tx.raw_description,
                "sample_amount": float(tx.amount),
                "currency": tx.currency,
                "matching_count": g["matching_count"],
                "suggested_category_id": str(heur_cat.id),
                "suggested_category_name": heur_cat.name,
                "source": "heuristic",
                "confidence": "medium",
                "reason": "Keyword match",
            }
            continue

        unmatched_groups.append(g)

    ollama_used = False
    ollama_error: str | None = None

    if use_llm and unmatched_groups and categories:
        # Cap each Ollama prompt at 20 merchants so large page sizes (30/50) respond quickly
        llm_batch = unmatched_groups[:20]
        allowed_categories = [
            {
                "name": c.name,
                "group": c.group_name,
                **({"parent": cat_by_id[c.parent_id].name} if c.parent_id and c.parent_id in cat_by_id else {}),
            }
            for c in sorted(categories, key=lambda x: x.name.lower())
        ]
        merchant_batch = [
            {
                "merchant_name": g["merchant_name"],
                "raw_description": (g["sample_tx"].raw_description or "")[:120],
                "amount": float(g["sample_tx"].amount),
                "currency": g["sample_tx"].currency,
                "direction": "inflow" if Decimal(g["sample_tx"].amount) > 0 else "outflow",
            }
            for g in llm_batch
        ]

        examples_text = (
            "\n".join(f'- "{m}" -> "{c}"' for m, c in few_shot_examples)
            if few_shot_examples
            else "None yet."
        )
        system_prompt = (
            "You are NaaNidhi's offline transaction categorizer running locally. "
            "Assign each uncategorized merchant to the single best matching category from the ALLOWED CATEGORIES list. "
            "Follow the user's past manual categorization examples whenever similar. "
            "You MUST choose an exact category `name` from ALLOWED CATEGORIES — never invent a new category name. "
            "If a merchant is truly ambiguous or cryptic, still pick your closest guess and set confidence to \"low\". "
            "Return strictly valid JSON with this schema:\n"
            '{"suggestions": [{"merchant_name": "...", "category_name": "...", "confidence": "high|medium|low", "reason": "short 4-10 word explanation"}]}'
        )
        user_prompt = (
            f"ALLOWED CATEGORIES:\n{json.dumps(allowed_categories)}\n\n"
            f"USER'S PAST MANUAL MAPPINGS (learn from these):\n{examples_text}\n\n"
            f"UNCATEGORIZED MERCHANTS TO CLASSIFY:\n{json.dumps(merchant_batch)}"
        )

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=3.0)) as client:
                resp = await client.post(
                    f"{base_url.rstrip('/')}/api/chat",
                    json={
                        "model": model,
                        "stream": False,
                        "format": "json",
                        "options": {"temperature": 0.1},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                )
                resp.raise_for_status()
                raw_content = resp.json().get("message", {}).get("content", "")
                parsed = _extract_json_object(raw_content)
                ollama_used = True

                group_by_key = {g["merchant_key"]: g for g in unmatched_groups}
                seen_llm: set[str] = set()
                for item in (parsed or {}).get("suggestions", []):
                    if not isinstance(item, dict):
                        continue
                    m_name = str(item.get("merchant_name") or "").strip()
                    c_name = str(item.get("category_name") or "").strip()
                    if not m_name or not c_name:
                        continue
                    m_key = m_name.lower()
                    g = group_by_key.get(m_key)
                    if not g or m_key in seen_llm:
                        continue
                    cat = cat_by_name.get(c_name.lower()) or cat_by_full.get(c_name.lower())
                    if not cat:
                        continue
                    seen_llm.add(m_key)
                    conf = str(item.get("confidence") or "medium").strip().lower()
                    if conf not in ("high", "medium", "low"):
                        conf = "medium"
                    reason = str(item.get("reason") or f"Suggested by local Ollama ({model})").strip()[:120]
                    tx = g["sample_tx"]
                    suggestions_by_key[m_key] = {
                        "transaction_id": str(tx.id),
                        "merchant_name": g["merchant_name"],
                        "raw_description": tx.raw_description,
                        "sample_amount": float(tx.amount),
                        "currency": tx.currency,
                        "matching_count": g["matching_count"],
                        "suggested_category_id": str(cat.id),
                        "suggested_category_name": cat.name,
                        "source": "ollama",
                        "confidence": conf,
                        "reason": reason,
                    }
        except Exception as exc:
            ollama_error = f"Local Ollama offline or busy ({exc.__class__.__name__}); showing learned & keyword matches plus manual pick."

    # Preserve deterministic page order and include any remaining unmatched merchants so none are hidden
    ordered_suggestions: list[dict[str, Any]] = []
    for g in page_groups:
        m_key = g["merchant_key"]
        if m_key in suggestions_by_key:
            ordered_suggestions.append(suggestions_by_key[m_key])
        else:
            tx = g["sample_tx"]
            ordered_suggestions.append(
                {
                    "transaction_id": str(tx.id),
                    "merchant_name": g["merchant_name"],
                    "raw_description": tx.raw_description,
                    "sample_amount": float(tx.amount),
                    "currency": tx.currency,
                    "matching_count": g["matching_count"],
                    "suggested_category_id": None,
                    "suggested_category_name": None,
                    "source": "manual",
                    "confidence": "low",
                    "reason": "No automatic match — choose a category or leave uncategorized",
                }
            )

    return {
        "suggestions": ordered_suggestions,
        "page": safe_page,
        "page_size": page_size,
        "total_pages": total_pages,
        "total_uncategorized_merchants": total_merchants,
        "total_uncategorized_transactions": total_uncat_txs,
        "ollama_used": ollama_used,
        "ollama_model": model,
        "ollama_error": ollama_error,
    }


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
        "\n\n*(Answered using NaaNidhi's exact local analytics engine. Start Ollama on your computer "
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
        "You are NaaNidhi, a private, 100% local personal finance assistant. "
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
