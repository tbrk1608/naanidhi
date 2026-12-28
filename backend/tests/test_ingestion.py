from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, Institution, Transaction
from app.services.analytics import compute_net_worth
from app.services.ingestion import commit_statement, preview_statement, rollback_import_batch


def test_deduplication_transfer_pairing_remittance_and_rollback(db_session: Session):
    inst_chase = db_session.scalar(select(Institution).where(Institution.parser_preset == "chase"))
    inst_amex = db_session.scalar(select(Institution).where(Institution.parser_preset == "amex"))
    inst_idfc = db_session.scalar(select(Institution).where(Institution.parser_preset == "idfc_first"))

    chase_acc = Account(institution_id=inst_chase.id, name="Chase Checking", type="checking", currency="USD", current_balance=Decimal("10000.00"))
    amex_acc = Account(institution_id=inst_amex.id, name="Amex Gold", type="credit", currency="USD", current_balance=Decimal("1450.00"))
    idfc_acc = Account(institution_id=inst_idfc.id, name="IDFC NRE", type="savings", currency="INR", current_balance=Decimal("500000.00"))
    db_session.add_all([chase_acc, amex_acc, idfc_acc])
    db_session.commit()

    chase_csv = (
        "Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #\n"
        "DEBIT,12/18/2026,WISE INC REMITTANCE INR,-1000.00,ACH_DEBIT,9000.00,\n"
        "DEBIT,12/22/2026,AMERICAN EXPRESS ACH PMT,-1450.00,ACH_DEBIT,7550.00,\n"
    ).encode()

    # Preview then commit Chase
    prev = preview_statement(db_session, "chase.csv", chase_csv, account_id=chase_acc.id)
    assert prev["rows_new"] == 2
    assert prev["rows_duplicate"] == 0

    res1 = commit_statement(db_session, "chase.csv", chase_csv, account_id=chase_acc.id)
    assert res1["rows_imported"] == 2
    assert res1["rows_skipped_duplicate"] == 0

    # Re-importing exact same Chase CSV skips 100% as duplicates
    res_dup = commit_statement(db_session, "chase.csv", chase_csv, account_id=chase_acc.id)
    assert res_dup["rows_imported"] == 0
    assert res_dup["rows_skipped_duplicate"] == 2

    # Commit Amex payment -> should pair with Chase -1450.00!
    amex_csv = (
        "Date,Description,Card Member,Account #,Amount\n"
        "12/23/2026,ONLINE PAYMENT - THANK YOU,OWNER,-11008,-1450.00\n"
    ).encode()
    res_amex = commit_statement(db_session, "amex.csv", amex_csv, account_id=amex_acc.id)
    assert res_amex["rows_imported"] == 1
    assert res_amex["transfers_paired"] == 1

    # Commit IDFC INR inward remittance -> should pair cross-currency with Chase -1000.00 USD!
    idfc_csv = (
        "Transaction Date,Value Date,Particulars,Debit,Credit,Balance\n"
        "20/12/2026,20/12/2026,NEFT/WISE INWARD REMITTANCE USD 1000,,86500.00,586500.00\n"
    ).encode()
    res_idfc = commit_statement(db_session, "idfc.csv", idfc_csv, account_id=idfc_acc.id)
    assert res_idfc["rows_imported"] == 1
    assert res_idfc["transfers_paired"] == 1

    # Rollback Amex batch cleanly unlinks transfer pair and deletes only Amex rows
    rb = rollback_import_batch(db_session, uuid.UUID(res_amex["batch_id"]))
    assert rb["deleted_transactions"] == 1
    remaining_amex = list(db_session.scalars(select(Transaction).where(Transaction.account_id == amex_acc.id)).all())
    assert len(remaining_amex) == 0


def test_chase_multi_account_separation_and_account_type_override(db_session: Session):
    credit_0265 = (
        "Transaction Date,Post Date,Description,Category,Type,Amount,Memo\n"
        "12/10/2026,12/11/2026,WHOLE FOODS,Groceries,Sale,-120.00,\n"
        "12/15/2026,12/15/2026,Payment Thank You-Mobile,Payment,Payment,500.00,\n"
    ).encode()
    checking_1058 = (
        "Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #\n"
        "DEBIT,12/15/2026,CHASE CREDIT CRD AUTOPAY,-500.00,ACH_DEBIT,9369.71,\n"
    ).encode()
    credit_6753 = (
        "Transaction Date,Post Date,Description,Category,Type,Amount,Memo\n"
        "12/12/2026,12/13/2026,TARGET,Shopping,Sale,-45.00,\n"
    ).encode()

    r1 = commit_statement(db_session, "Chase0265_Activity_20261228.csv", credit_0265)
    r2 = commit_statement(db_session, "Chase1058_Activity_20261228.csv", checking_1058)
    r3 = commit_statement(db_session, "Chase6753_Activity_20261228.csv", credit_6753)

    assert r1["account_id"] != r2["account_id"]
    assert r1["account_id"] != r3["account_id"]
    assert r2["account_id"] != r3["account_id"]
    assert r1["account_type"] == "credit"
    assert r2["account_type"] == "checking"
    assert r3["account_type"] == "credit"
    # Checking -> Credit card payment should pair automatically now that they are separate accounts!
    assert r2["transfers_paired"] == 1

    # Net worth must be +9369.71 (checking asset), NOT -9369.71!
    nw = compute_net_worth(db_session, display_currency="USD")
    assert nw["total_assets"] == 9369.71
    assert nw["total_liabilities"] == 0.0
    assert nw["net_worth"] == 9369.71

    # Explicit account_type_override tags an imported account as loan / savings
    r_loan = commit_statement(
        db_session,
        "Chase9999_Activity_20261228.csv",
        credit_6753,
        account_type_override="loan",
    )
    assert r_loan["account_type"] == "loan"
