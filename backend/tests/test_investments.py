from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, InvestmentHolding
from app.seed import seed_demo_data
from app.services.analytics import compute_cash_flow, compute_investments_overview
from app.services.ingestion import commit_statement, rollback_import_batch
from app.services.parsers import detect_and_parse


def test_income_allocation_spent_invested_cash_left(db_session: Session):
    seed_demo_data(db_session, force=True)

    cf = compute_cash_flow(db_session, months=6, display_currency="USD")
    for row in cf["monthly_series"]:
        # Exact identity: spent + invested + cash_left == income (no double counting)
        total_alloc = round(row["expenses"] + row["invested"] + row["cash_left"], 2)
        assert abs(total_alloc - row["income"]) <= 0.02
        assert row["invested"] >= 0
        if row["income"] > 0:
            assert row["invested"] > 0
            assert row["invested_pct"] > 0


def test_fidelity_positions_csv_holdings_and_rollback(db_session: Session):
    seed_demo_data(db_session, force=True)

    csv_bytes = (
        "Account Number,Account Name,Symbol,Description,Quantity,Last Price,Current Value,Total Gain/Loss Dollar,Total Gain/Loss Percent,Cost Basis Total\n"
        "Z88408840,Brokerage,FXAIX,FIDELITY 500 INDEX,350.00,$205.00,$71750.00,+$16750.00,+30.45%,$55000.00\n"
        "Z88408840,Brokerage,SPAXX**,HELD IN FCASH,,,,--,--,\n"
        "Z88408840,Brokerage,Pending Activity,,,,$250.00,,,\n"
        "Z88408840,Brokerage,SPAXX**,FIDELITY GOVERNMENT MONEY MARKET,8000,$1.00,$8000.00,+$0.00,+0.00%,$8000.00\n"
        "The data and information in this spreadsheet is provided to you solely for your use.\n"
    ).encode()

    stmt, conf, _ = detect_and_parse("Portfolio_Positions_Nov-30-2026.csv", csv_bytes)
    assert conf >= 0.95
    assert stmt.balance_date == date(2026, 11, 30)
    assert len(stmt.holdings) == 2  # skipped pending & disclaimer rows
    assert stmt.ending_balance == Decimal("79750.00")
    fxaix = next(h for h in stmt.holdings if h.symbol == "FXAIX")
    assert fxaix.quantity == Decimal("350.000000")
    assert fxaix.cost_basis == Decimal("55000.00")
    assert fxaix.total_gain_loss == Decimal("16750.00")
    assert fxaix.asset_class == "US Equity / Index"

    brok = db_session.scalar(select(Account).where(Account.name == "Fidelity Brokerage"))
    assert brok is not None
    res = commit_statement(
        db_session,
        filename="Portfolio_Positions_Nov-30-2026.csv",
        content=csv_bytes,
        account_id=brok.id,
    )
    assert res["holdings_imported"] == 2
    assert res["balance_date"] == "2026-11-30"

    saved = list(
        db_session.scalars(
            select(InvestmentHolding).where(
                InvestmentHolding.account_id == brok.id,
                InvestmentHolding.snapshot_date == date(2026, 11, 30),
            )
        ).all()
    )
    assert len(saved) == 2

    # Rollback removes those holdings cleanly
    rb = rollback_import_batch(db_session, batch_id=uuid.UUID(res["batch_id"]))
    assert rb["deleted_holdings"] == 2


def test_investments_overview_demo_data(db_session: Session):
    seed_demo_data(db_session, force=True)

    inv = compute_investments_overview(db_session, display_currency="USD", months=6)
    assert inv["total_value"] > 300000
    assert len(inv["accounts"]) == 3
    assert len(inv["holdings"]) == 10
    assert inv["has_cost_basis"] is True
    assert inv["total_unrealized_gain_loss"] > 0
    assert len(inv["allocation"]) >= 3
    assert len(inv["history"]) >= 2
    assert inv["net_contributions"] > 0
