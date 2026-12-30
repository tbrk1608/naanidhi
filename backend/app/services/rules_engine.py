from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import asc, func, select
from sqlalchemy.orm import Session

from app.models import Category, Rule, Transaction


def rule_matches_transaction(rule: Rule, tx: Transaction) -> bool:
    cond = rule.conditions or {}
    if not cond:
        return False

    merchant_sub = (cond.get("merchant_contains") or "").strip().lower()
    if merchant_sub:
        haystack = f"{tx.merchant_name} {tx.raw_description}".lower()
        if merchant_sub not in haystack:
            return False

    desc_sub = (cond.get("description_contains") or "").strip().lower()
    if desc_sub and desc_sub not in (tx.raw_description or "").lower():
        return False

    account_id = cond.get("account_id")
    if account_id and str(tx.account_id) != str(account_id):
        return False

    currency = (cond.get("currency") or "").strip().upper()
    if currency and tx.currency.upper() != currency:
        return False

    direction = (cond.get("direction") or "").strip().lower()
    if direction == "outflow" and tx.amount >= 0:
        return False
    if direction == "inflow" and tx.amount <= 0:
        return False

    abs_amt = abs(Decimal(tx.amount))
    min_amount = cond.get("min_amount")
    if min_amount is not None and str(min_amount) != "":
        if abs_amt < Decimal(str(min_amount)):
            return False

    max_amount = cond.get("max_amount")
    if max_amount is not None and str(max_amount) != "":
        if abs_amt > Decimal(str(max_amount)):
            return False

    return True


def apply_rule_actions(rule: Rule, tx: Transaction) -> bool:
    actions = rule.actions or {}
    changed = False

    rename = (actions.get("rename_merchant") or "").strip()
    if rename and tx.merchant_name != rename:
        tx.merchant_name = rename
        changed = True

    cat_id = actions.get("category_id")
    if cat_id:
        parsed_id = uuid.UUID(str(cat_id))
        if tx.category_id != parsed_id:
            tx.category_id = parsed_id
            changed = True

    if "is_transfer" in actions and actions["is_transfer"] is not None:
        val = bool(actions["is_transfer"])
        if tx.is_transfer != val:
            tx.is_transfer = val
            changed = True

    if "is_excluded" in actions and actions["is_excluded"] is not None:
        val = bool(actions["is_excluded"])
        if tx.is_excluded != val:
            tx.is_excluded = val
            changed = True

    add_tag = (actions.get("add_tag") or "").strip()
    if add_tag:
        existing_tags = list(tx.tags or [])
        if add_tag not in existing_tags:
            existing_tags.append(add_tag)
            tx.tags = existing_tags
            changed = True

    return changed


def apply_rules_to_transactions(
    db: Session,
    transactions: list[Transaction],
    only_rule: Rule | None = None,
) -> int:
    """Evaluate enabled rules in priority order against a list of transactions."""
    if only_rule is not None:
        rules = [only_rule] if only_rule.enabled else []
    else:
        rules = list(
            db.scalars(
                select(Rule).where(Rule.enabled.is_(True)).order_by(asc(Rule.priority), asc(Rule.created_at))
            ).all()
        )

    updated_count = 0
    for tx in transactions:
        tx_changed = False
        for rule in rules:
            if rule_matches_transaction(rule, tx):
                if apply_rule_actions(rule, tx):
                    tx_changed = True
                if rule.actions.get("stop_processing", True):
                    break
        if tx_changed:
            updated_count += 1
    return updated_count


def apply_fallback_category_hints(db: Session, tx: Transaction, bank_category: str | None = None) -> None:
    """If no user rule matched, map exact parser hints or obvious keywords cleanly."""
    if tx.category_id is not None:
        return
    categories = {c.name.lower(): c for c in db.scalars(select(Category)).all()}

    if bank_category:
        direct_cat = categories.get(bank_category.strip().lower())
        if direct_cat:
            tx.category_id = direct_cat.id
            if direct_cat.group_name == "Transfer":
                tx.is_transfer = True
            return

    haystack = f"{tx.merchant_name} {tx.raw_description} {bank_category or ''}".lower()

    keyword_map = [
        (("you bought", "you sold", "reinvestment", "purchase into core", "redemption from core", "exchange in", "exchange out"), "Internal Trade"),
        (("payroll", "direct dep", "salary"), "Salary & Payroll"),
        (("interest", "dividend"), "Interest & Dividends"),
        (("rent", "apartments", "mortgage", "avalon"), "Rent & Housing"),
        (("xfinity", "comcast", "pg&e", "electric", "water utility", "verizon", "at&t", "airtel", "jio"), "Utilities & Internet"),
        (("geico", "progressive", "state farm", "insurance"), "Insurance"),
        (("netflix", "spotify", "hulu", "apple.com/bill", "icloud", "chatgpt", "youtube premium"), "Subscriptions"),
        (("trader joe", "whole foods", "wholefds", "costco", "safeway", "kroger", "sprouts", "grocer"), "Groceries"),
        (("swiggy", "zomato", "blinkit", "zepto", "family support"), "India Local & Family"),
        (("starbucks", "coffee", "restaurant", "sweetgreen", "chipotle", "sushi", "pizza", "cafe", "dining"), "Dining & Coffee"),
        (("amazon", "target", "best buy", "apple store", "walmart", "merchandise"), "Shopping"),
        (("delta", "united", "american air", "marriott", "hilton", "airbnb", "expedia", "airline", "hotel"), "Travel & Flights"),
        (("uber", "lyft", "shell", "chevron", "gas", "transit", "bart", "parking"), "Transport & Rideshare"),
        (("equinox", "gym", "fitness", "cvs", "walgreens", "pharmacy", "dental", "medical"), "Health & Fitness"),
        (("wise", "remitly", "xoom", "inward remittance"), "US to India Remittance"),
        (("autopay", "payment - thank you", "epayment", "ach pmt", "credit card payment"), "Credit Card Payment"),
    ]
    for keywords, cat_name in keyword_map:
        if any(kw in haystack for kw in keywords):
            cat = categories.get(cat_name.lower())
            if cat:
                tx.category_id = cat.id
                if cat.group_name == "Transfer":
                    tx.is_transfer = True
                return


def preview_rule_matches(db: Session, conditions: dict[str, Any], limit: int = 25) -> dict[str, Any]:
    temp_rule = Rule(name="preview", priority=0, conditions=conditions, actions={}, enabled=True)
    all_txs = list(
        db.scalars(select(Transaction).order_by(Transaction.posted_date.desc()).limit(1000)).all()
    )
    matches = [tx for tx in all_txs if rule_matches_transaction(temp_rule, tx)]
    return {
        "match_count": len(matches),
        "sample": [
            {
                "id": str(tx.id),
                "posted_date": tx.posted_date.isoformat(),
                "merchant_name": tx.merchant_name,
                "raw_description": tx.raw_description,
                "amount": str(tx.amount),
                "currency": tx.currency,
            }
            for tx in matches[:limit]
        ],
    }


def apply_learned_merchant_history(db: Session, transactions: list[Transaction]) -> int:
    """Categorize uncategorized transactions using past manual/historical categorizations of the same merchant."""
    uncat = [tx for tx in transactions if tx.category_id is None and not tx.is_transfer]
    if not uncat:
        return 0

    exclude_ids = {tx.id for tx in transactions if tx.id is not None}
    history_counts: dict[str, Counter[uuid.UUID]] = defaultdict(Counter)
    rows = db.execute(
        select(Transaction.id, Transaction.merchant_name, Transaction.category_id).where(
            Transaction.category_id.is_not(None)
        )
    ).all()
    for tx_id, merchant_name, cat_id in rows:
        if tx_id in exclude_ids or not merchant_name or cat_id is None:
            continue
        key = merchant_name.strip().lower()
        if key:
            history_counts[key][cat_id] += 1

    if not history_counts:
        return 0

    cat_by_id = {c.id: c for c in db.scalars(select(Category)).all()}
    matched = 0
    for tx in uncat:
        key = (tx.merchant_name or "").strip().lower()
        counts = history_counts.get(key)
        if not counts:
            continue
        top_cat_id = counts.most_common(1)[0][0]
        cat = cat_by_id.get(top_cat_id)
        if not cat:
            continue
        tx.category_id = cat.id
        if cat.group_name == "Transfer":
            tx.is_transfer = True
        matched += 1
    return matched


def upsert_learned_merchant_rule(
    db: Session,
    *,
    merchant_name: str,
    category_id: uuid.UUID,
    apply_to_existing: bool = True,
    save_rule: bool = True,
    only_uncategorized: bool = False,
) -> dict[str, Any]:
    """Save or update a merchant -> category rule and optionally apply it to matching transactions."""
    clean_merchant = (merchant_name or "").strip()
    if not clean_merchant:
        raise ValueError("Merchant name is required.")

    cat = db.get(Category, category_id)
    if not cat:
        raise ValueError("Category not found.")

    rule_id: str | None = None
    rule_action = "none"

    if save_rule:
        merchant_low = clean_merchant.lower()
        existing_rule = None
        for r in db.scalars(select(Rule).order_by(asc(Rule.priority), asc(Rule.created_at))).all():
            cond = r.conditions or {}
            # Match a simple single-condition merchant_contains rule for the same merchant
            if (
                set(cond.keys()) == {"merchant_contains"}
                and str(cond.get("merchant_contains") or "").strip().lower() == merchant_low
            ):
                existing_rule = r
                break

        new_actions: dict[str, Any] = {"category_id": str(cat.id)}
        if cat.group_name == "Transfer":
            new_actions["is_transfer"] = True

        if existing_rule:
            existing_rule.name = f"{clean_merchant} -> {cat.name}"[:120]
            existing_rule.actions = {**(existing_rule.actions or {}), **new_actions}
            existing_rule.enabled = True
            rule_id = str(existing_rule.id)
            rule_action = "updated"
        else:
            rule = Rule(
                name=f"{clean_merchant} -> {cat.name}"[:120],
                priority=75,
                conditions={"merchant_contains": clean_merchant},
                actions=new_actions,
                enabled=True,
            )
            db.add(rule)
            db.flush()
            rule_id = str(rule.id)
            rule_action = "created"

    updated_count = 0
    if apply_to_existing:
        stmt = select(Transaction).where(func.lower(Transaction.merchant_name) == clean_merchant.lower())
        if only_uncategorized:
            stmt = stmt.where(Transaction.category_id.is_(None), Transaction.is_transfer.is_(False))
        matching_txs = list(db.scalars(stmt).all())
        for tx in matching_txs:
            changed = False
            if tx.category_id != cat.id:
                tx.category_id = cat.id
                changed = True
            if cat.group_name == "Transfer" and not tx.is_transfer:
                tx.is_transfer = True
                changed = True
            if changed:
                updated_count += 1

    return {
        "merchant_name": clean_merchant,
        "category_id": str(cat.id),
        "category_name": cat.name,
        "updated_count": updated_count,
        "rule_id": rule_id,
        "rule_action": rule_action,
    }
