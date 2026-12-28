from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Budget, Category, RecurringSeries, Rule
from app.seed import seed_demo_data
from app.services.ai_ollama import (
    detect_spending_anomalies,
    tool_get_budget_status,
    tool_get_cash_flow,
    tool_get_net_worth,
    tool_get_recurring_bills,
)
from app.services.analytics import compute_budgets_for_month
from app.services.fx import FxConverter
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
