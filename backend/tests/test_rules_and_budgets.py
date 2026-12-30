from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, Budget, Category, Institution, RecurringSeries, Rule, Transaction
from app.seed import clear_all_user_data, seed_demo_data
from app.services.ai_ollama import (
    detect_spending_anomalies,
    suggest_categories_with_ai,
    tool_get_budget_status,
    tool_get_cash_flow,
    tool_get_net_worth,
    tool_get_recurring_bills,
)
from app.services.analytics import (
    compute_annual_budgets,
    compute_budgets_for_month,
    compute_cash_flow,
    compute_investments_overview,
)
from app.services.fx import FxConverter
from app.services.recurring import detect_recurring_series
from app.services.rules_engine import preview_rule_matches


def test_demo_seed_analytics_recurring_and_fx(db_session: Session):
    assert seed_demo_data(db_session, force=True) is True

    # Multi-currency Net Worth in USD vs INR
    nw_usd = tool_get_net_worth(db_session, display_currency="USD")
    nw_inr = tool_get_net_worth(db_session, display_currency="INR")
    assert nw_usd["net_worth"] > 0
    fx = FxConverter(db_session)
    rate = float(fx.get_usd_to_inr())
    assert abs(nw_inr["net_worth"] - nw_usd["net_worth"] * rate) / nw_inr["net_worth"] < 0.01

    # Cash Flow excludes paired transfers & returns positive savings rate
    cf = tool_get_cash_flow(db_session, display_currency="USD", months=6)
    assert len(cf["monthly_series"]) == 6
    assert cf["summary"]["income"] > 0
    assert cf["summary"]["expenses"] > 0

    # Recurring detection finds Netflix price hike ($17.99 -> $22.99)
    rec = tool_get_recurring_bills(db_session, display_currency="USD")
    assert len(rec["bills"]) >= 3
    hikes = [h["merchant"].lower() for h in rec["price_hikes"]]
    assert any("netflix" in h for h in hikes)

    # Budget pace & rollover computation
    today_m = date.today().strftime("%Y-%m")
    b_res = compute_budgets_for_month(db_session, month_str=today_m, display_currency="USD")
    assert b_res["total_budgeted"] > 0
    assert len(b_res["items"]) >= 5

    # Rule live preview
    prev = preview_rule_matches(db_session, {"merchant_contains": "TRADER JOE"})
    assert prev["match_count"] >= 4

    # Anomaly detection returns structured results
    anomalies = detect_spending_anomalies(db_session, display_currency="USD")
    assert "anomalies" in anomalies
    assert "price_hikes" in anomalies
    assert len(anomalies["price_hikes"]) >= 1


def test_clear_preserves_rules_and_rescan_prunes_stale_recurring(db_session: Session):
    seed_demo_data(db_session, force=True)

    # Confirm rules and recurring series exist
    custom_rule = Rule(
        name="Keep My Custom Rule",
        priority=5,
        conditions={"merchant_contains": "KEEPME"},
        actions={"rename_merchant": "Kept Merchant"},
        enabled=True,
    )
    db_session.add(custom_rule)
    db_session.commit()
    rules_before = len(list(db_session.scalars(select(Rule)).all()))
    assert rules_before >= 1

    # Remove all Netflix transactions and re-scan -> Netflix recurring series must be pruned
    netflix_txs = list(
        db_session.scalars(select(Transaction).where(Transaction.merchant_name.ilike("%netflix%"))).all()
    )
    assert len(netflix_txs) >= 2
    for tx in netflix_txs:
        db_session.delete(tx)
    db_session.commit()

    detect_recurring_series(db_session)
    remaining_names = [r.merchant_name.lower() for r in db_session.scalars(select(RecurringSeries)).all()]
    assert all("netflix" not in n for n in remaining_names)

    # Clear user data -> transactions/accounts cleared, rules PRESERVED
    clear_all_user_data(db_session)
    assert len(list(db_session.scalars(select(Account)).all())) == 0
    assert len(list(db_session.scalars(select(Transaction)).all())) == 0
    remaining_rules = list(db_session.scalars(select(Rule)).all())
    assert len(remaining_rules) == rules_before
    assert any(r.name == "Keep My Custom Rule" for r in remaining_rules)


def test_manual_assets_in_investments_overview(db_session: Session):
    seed_demo_data(db_session, force=True)
    inst = db_session.scalar(select(Institution).limit(1))
    gold = Account(
        institution_id=inst.id,
        name="Gold (24K Coins)",
        type="asset",
        current_balance=Decimal("12500.00"),
        currency="USD",
        include_in_net_worth=True,
    )
    db_session.add(gold)
    db_session.commit()

    inv = compute_investments_overview(db_session, display_currency="USD", months=6)
    assert inv["manual_assets_total"] == 12500.0
    assert inv["combined_total"] == round(inv["total_value"] + 12500.0, 2)
    assert any(a["name"] == "Gold (24K Coins)" for a in inv["manual_assets"])


def test_annual_budget_monthly_tracking_and_asset_exclusion(db_session: Session):
    inst = db_session.scalar(select(Institution).limit(1))
    cat = db_session.scalar(select(Category).where(Category.group_name == "Flexible").limit(1))
    assert inst is not None and cat is not None

    checking = Account(
        institution_id=inst.id,
        name="Checking",
        type="checking",
        current_balance=Decimal("5000.00"),
        currency="USD",
    )
    car = Account(
        institution_id=inst.id,
        name="Family Car",
        type="asset",
        current_balance=Decimal("18000.00"),
        currency="USD",
    )
    db_session.add_all([checking, car])
    db_session.flush()

    db_session.add(
        Budget(
            category_id=cat.id,
            month="2026",
            limit_amount=Decimal("6000.00"),
            currency="USD",
        )
    )
    # Normal checking spend should count; asset-account transaction must NOT count as spending
    db_session.add_all(
        [
            Transaction(
                account_id=checking.id,
                posted_date=date(2026, 2, 10),
                amount=Decimal("-400.00"),
                currency="USD",
                raw_description="GROCERY RUN",
                merchant_name="Grocery Run",
                category_id=cat.id,
            ),
            Transaction(
                account_id=car.id,
                posted_date=date(2026, 2, 15),
                amount=Decimal("-2000.00"),
                currency="USD",
                raw_description="CAR DEPRECIATION",
                merchant_name="Car Depreciation",
                category_id=cat.id,
            ),
        ]
    )
    db_session.commit()

    annual = compute_annual_budgets(db_session, year=2026, selected_month="2026-02", display_currency="USD")
    assert annual["total_annual_budget"] == 6000.0
    assert annual["total_monthly_target"] == 500.0
    assert annual["total_ytd_spent"] == 400.0
    assert annual["total_month_spent"] == 400.0
    assert len(annual["monthly_series"]) == 12

    monthly = compute_budgets_for_month(db_session, month_str="2026-02", display_currency="USD")
    assert monthly["total_budgeted"] == 500.0
    assert monthly["total_spent"] == 400.0
    assert monthly["items"][0]["source"] == "annual"

    cf = compute_cash_flow(
        db_session,
        months=6,
        display_currency="USD",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 3, 31),
    )
    assert cf["scope_mode"] == "range"
    assert cf["active_month"] is None
    assert cf["summary"]["expenses"] == 400.0


def test_ai_categorize_pagination_includes_all_uncategorized_merchants(db_session: Session):
    inst = db_session.scalar(select(Institution).limit(1))
    assert inst is not None
    acct = Account(
        institution_id=inst.id,
        name="Checking",
        type="checking",
        current_balance=Decimal("1000.00"),
        currency="USD",
    )
    db_session.add(acct)
    db_session.flush()

    for idx in range(28):
        db_session.add(
            Transaction(
                account_id=acct.id,
                posted_date=date(2026, 3, 1),
                amount=Decimal("-15.00"),
                currency="USD",
                raw_description=f"UNCAT MERCHANT {idx:02d}",
                merchant_name=f"Uncat Merchant {idx:02d}",
                category_id=None,
            )
        )
    db_session.commit()

    page1 = suggest_categories_with_ai(db_session, limit=20, use_llm=False, page=1)
    page2 = suggest_categories_with_ai(db_session, limit=20, use_llm=False, page=2)
    assert page1["total_uncategorized_merchants"] == 28
    assert page1["total_pages"] == 2
    assert len(page1["suggestions"]) == 20
    assert len(page2["suggestions"]) == 8
    seen = {s["merchant_name"] for s in page1["suggestions"]} | {s["merchant_name"] for s in page2["suggestions"]}
    assert len(seen) == 28
