from __future__ import annotations

import io
from decimal import Decimal

import openpyxl

from app.services.parsers import detect_and_parse


def test_chase_checking_and_credit_csv():
    checking_csv = (
        "Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #\n"
        "CREDIT,12/15/2026,DIRECT DEP ACME PAYROLL,4850.00,ACH_CREDIT,14850.42,\n"
        "DEBIT,12/16/2026,AVALON APARTMENTS RENT,-2650.00,ACH_DEBIT,12200.42,\n"
    ).encode()
    stmt, conf, _ = detect_and_parse("Chase4821_Activity.csv", checking_csv)
    assert conf >= 0.9
    assert stmt.institution_preset == "chase"
    assert stmt.account_type_hint == "checking"
    assert len(stmt.transactions) == 2
    assert stmt.transactions[0].amount == Decimal("4850.00")
    assert stmt.transactions[1].amount == Decimal("-2650.00")
    assert stmt.ending_balance == Decimal("12200.42")

    credit_csv = (
        "Transaction Date,Post Date,Description,Category,Type,Amount,Memo\n"
        "12/10/2026,12/11/2026,TST* OSTERIA BELLA,Food & Drink,Sale,-124.50,\n"
    ).encode()
    stmt2, conf2, _ = detect_and_parse("Chase9014.csv", credit_csv)
    assert conf2 >= 0.9
    assert stmt2.account_type_hint == "credit"
    assert stmt2.transactions[0].amount == Decimal("-124.50")


def test_amex_csv_sign_inversion_and_xlsx():
    amex_csv = (
        "Date,Description,Card Member,Account #,Amount\n"
        "12/05/2026,TRADER JOE S #142,JOHN DOE,-11008,142.35\n"
        "12/22/2026,ONLINE PAYMENT - THANK YOU,JOHN DOE,-11008,-1450.00\n"
    ).encode()
    stmt, conf, _ = detect_and_parse("amex_activity.csv", amex_csv)
    assert conf >= 0.9
    assert stmt.institution_preset == "amex"
    assert stmt.account_mask == "1008"
    # Positive charge flipped to negative spend; negative payment flipped to positive inflow
    assert stmt.transactions[0].amount == Decimal("-142.35")
    assert stmt.transactions[1].amount == Decimal("1450.00")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Date", "Description", "Card Member", "Account #", "Amount"])
    ws.append(["12/08/2026", "NETFLIX.COM", "JOHN DOE", "-11008", "22.99"])
    buf = io.BytesIO()
    wb.save(buf)
    stmt_xl, conf_xl, _ = detect_and_parse("amex_activity.xlsx", buf.getvalue())
    assert conf_xl >= 0.9
    assert stmt_xl.transactions[0].amount == Decimal("-22.99")


def test_capital_one_and_discover_csv():
    cap_csv = (
        "Transaction Date,Posted Date,Card No.,Description,Category,Debit,Credit\n"
        "2026-12-12,2026-12-13,3342,APPLE.COM/BILL,Merchandise,19.99,\n"
        "2026-12-20,2026-12-20,3342,CAPITAL ONE AUTOPAY,Payment,,500.00\n"
    ).encode()
    stmt, conf, _ = detect_and_parse("capone.csv", cap_csv)
    assert conf >= 0.95
    assert stmt.institution_preset == "capital_one"
    assert stmt.account_mask == "3342"
    assert stmt.transactions[0].amount == Decimal("-19.99")
    assert stmt.transactions[1].amount == Decimal("500.00")

    disc_csv = (
        "Trans. Date,Post Date,Description,Amount,Category\n"
        "12/13/2026,12/14/2026,AMAZON.COM*MK92A1,114.60,Merchandise\n"
    ).encode()
    stmt_d, conf_d, _ = detect_and_parse("Discover-Statement.csv", disc_csv)
    assert conf_d >= 0.95
    assert stmt_d.institution_preset == "discover"
    assert stmt_d.transactions[0].amount == Decimal("-114.60")


def test_marcus_wealthfront_and_fidelity():
    marcus_csv = (
        "Transaction Date,Description,Amount,Balance\n"
        "12/25/2026,Interest Payment,112.40,32450.00\n"
    ).encode()
    s_m, _, _ = detect_and_parse("marcus_savings_2026.csv", marcus_csv)
    assert s_m.institution_preset == "marcus"
    assert s_m.ending_balance == Decimal("32450.00")

    marcus_csv_with_bal_rows = (
        "Transaction Date,Description,Amount,Balance\n"
        "02/01/2026,Beginning Balance,41258.92,41258.92\n"
        "02/28/2026,Interest Paid,130.02,51379.87\n"
        "02/28/2026,Ending Balance,51379.87,51379.87\n"
    ).encode()
    s_m2, _, _ = detect_and_parse("marcus_feb_2026.csv", marcus_csv_with_bal_rows)
    assert len(s_m2.transactions) == 1
    assert s_m2.transactions[0].raw_description == "Interest Paid"
    assert s_m2.transactions[0].amount == Decimal("130.02")
    assert s_m2.ending_balance == Decimal("51379.87")

    # Test Marcus PDF parser skips Beginning/Ending Balance lines even when Credits/Debits are empty
    from datetime import date
    from unittest.mock import MagicMock, patch
    from app.services.parsers.marcus import MarcusParser

    sample_pdf_text = (
        "Marcus by Goldman Sachs\n"
        "ACCOUNT ACTIVITY\n"
        "Date Description Credits Debits Balance\n"
        "02/01/2026 Beginning Balance $41,258.92\n"
        "02/28/2026 Interest Paid $130.02 $51,379.87\n"
        "02/28/2026 Ending Balance $51,379.87\n"
    )
    mock_page = MagicMock()
    mock_page.extract_text.return_value = sample_pdf_text
    mock_pdf = MagicMock()
    mock_pdf.pages = [mock_page]
    mock_ctx = MagicMock()
    mock_ctx.__enter__.return_value = mock_pdf
    with patch("app.services.parsers.marcus.pdfplumber.open", return_value=mock_ctx):
        s_mpdf = MarcusParser().parse("marcus_feb_2026.pdf", b"%PDF-1.4")
    assert len(s_mpdf.transactions) == 1
    assert s_mpdf.transactions[0].raw_description == "Interest Paid"
    assert s_mpdf.transactions[0].amount == Decimal("130.02")
    assert s_mpdf.ending_balance == Decimal("51379.87")
    assert s_mpdf.balance_date == date(2026, 2, 28)

    wf_csv = (
        "Date,Type,Description,Amount,Balance\n"
        "2026-12-25,Interest,Wealthfront Cash Interest,63.15,18920.00\n"
    ).encode()
    s_wf, _, _ = detect_and_parse("wealthfront_cash.csv", wf_csv)
    assert s_wf.institution_preset == "wealthfront"
    assert s_wf.ending_balance == Decimal("18920.00")

    fid_pos = (
        "Account Number,Account Name,Symbol,Description,Current Value\n"
        "Z88401234,Brokerage,FXAIX,FIDELITY 500 INDEX,$92800.00\n"
        "Z88401234,Brokerage,SPAXX,GOVT MONEY MARKET,$20000.00\n"
    ).encode()
    s_fp, conf_fp, _ = detect_and_parse("Portfolio_Positions.csv", fid_pos)
    assert conf_fp >= 0.95
    assert s_fp.institution_preset == "fidelity"
    assert s_fp.ending_balance == Decimal("112800.00")
    assert s_fp.account_mask == "1234"


def test_idfc_first_india_xlsx_and_csv():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["IDFC FIRST Bank Account Statement"])
    ws.append(["Transaction Date", "Value Date", "Particulars", "Cheque No.", "Debit", "Credit", "Balance"])
    ws.append(["06-Dec-2026", "06-Dec-2026", "UPI/DR/912345/SWIGGY/HDFC", "", "1,499.00", "", "12,45,000.00"])
    ws.append(["18-Dec-2026", "18-Dec-2026", "NEFT/WISE INWARD REMITTANCE USD 1000", "", "", "86,250.00", "13,31,250.00"])
    buf = io.BytesIO()
    wb.save(buf)

    stmt, conf, _ = detect_and_parse("IDFC_Statement_Dec2026.xlsx", buf.getvalue())
    assert conf >= 0.95
    assert stmt.institution_preset == "idfc_first"
    assert stmt.currency == "INR"
    assert len(stmt.transactions) == 2
    assert stmt.transactions[0].amount == Decimal("-1499.00")
    assert stmt.transactions[0].merchant_name == "Swiggy"
    assert stmt.transactions[1].amount == Decimal("86250.00")
    assert stmt.ending_balance == Decimal("1331250.00")


def test_ofx_qfx_and_custom_csv():
    ofx_bytes = b"""OFXHEADER:100
<OFX>
<BANKMSGSRSV1>
<STMTTRNRS>
<STMTRS>
<CURDEF>USD
<BANKACCTFROM><ACCTID>99004821</ACCTID></BANKACCTFROM>
<BANKTRANLIST>
<STMTTRN>
<TRNTYPE>DEBIT
<DTPOSTED>20261210
<TRNAMT>-45.50
<FITID>FIT123456
<NAME>BLUE BOTTLE COFFEE
</STMTTRN>
</BANKTRANLIST>
<LEDGERBAL><BALAMT>5400.00</BALAMT></LEDGERBAL>
</STMTRS>
</STMTTRNRS>
</BANKMSGSRSV1>
</OFX>"""
    stmt, conf, _ = detect_and_parse("export.qfx", ofx_bytes)
    assert conf >= 0.95
    assert len(stmt.transactions) == 1
    assert stmt.transactions[0].amount == Decimal("-45.50")
    assert stmt.transactions[0].external_id == "FIT123456"
    assert stmt.ending_balance == Decimal("5400.00")

    custom_csv = b"When,Vendor,Out,In\n20/12/2026,Local Market,250.00,\n"
    stmt_c, _, _ = detect_and_parse(
        "custom.csv",
        custom_csv,
        custom_mapping={
            "date_col": "When",
            "description_col": "Vendor",
            "debit_col": "Out",
            "credit_col": "In",
            "dayfirst": True,
            "currency": "INR",
        },
    )
    assert stmt_c.transactions[0].amount == Decimal("-250.00")
    assert stmt_c.currency == "INR"


def test_generic_sanitizer_drops_balance_rows_and_empty_or_zero_amounts():
    # Custom / generic CSV with Beginning/Ending Balance, empty Debit/Credit, and 0.00 row
    generic_csv = (
        "Date,Description,Debit,Credit,Balance\n"
        "02/01/2026,Beginning Balance,,,1000.00\n"
        "02/05/2026,Zero Row,0.00,0.00,1000.00\n"
        "02/10/2026,Coffee Shop,6.50,,993.50\n"
        "02/28/2026,Ending Balance,,,993.50\n"
    ).encode()
    stmt, _, _ = detect_and_parse(
        "generic_bank.csv",
        generic_csv,
        custom_mapping={
            "date_col": "Date",
            "description_col": "Description",
            "debit_col": "Debit",
            "credit_col": "Credit",
            "balance_col": "Balance",
            "currency": "USD",
        },
    )
    assert len(stmt.transactions) == 1
    assert stmt.transactions[0].raw_description == "Coffee Shop"
    assert stmt.transactions[0].amount == Decimal("-6.50")
    assert stmt.ending_balance == Decimal("993.50")

    # Generic amount-column CSV with 0.00 and balance summary rows (tests post-parse sanitizer directly)
    amt_csv = (
        "Date,Description,Amount,Balance\n"
        "02/01/2026,Opening Balance,5000.00,5000.00\n"
        "02/03/2026,Zero Memo,0.00,5000.00\n"
        "02/14/2026,Interest Paid,15.25,5015.25\n"
        "02/28/2026,Closing Balance,5015.25,5015.25\n"
    ).encode()
    stmt2, _, _ = detect_and_parse("any_bank_export.csv", amt_csv)
    assert len(stmt2.transactions) == 1
    assert stmt2.transactions[0].raw_description == "Interest Paid"
    assert stmt2.transactions[0].amount == Decimal("15.25")
    assert stmt2.ending_balance == Decimal("5015.25")

    # Capital One credit CSV with 0.00 row
    cap_zero_csv = (
        "Transaction Date,Posted Date,Card No.,Description,Category,Debit,Credit\n"
        "2026-02-01,2026-02-01,3342,Previous Balance,,0.00,\n"
        "2026-02-02,2026-02-02,3342,Empty Line,,,\n"
        "2026-02-05,2026-02-05,3342,Grocery Store,Groceries,42.10,\n"
    ).encode()
    stmt3, _, _ = detect_and_parse("capone_zero.csv", cap_zero_csv)
    assert len(stmt3.transactions) == 1
    assert stmt3.transactions[0].raw_description == "Grocery Store"
    assert stmt3.transactions[0].amount == Decimal("-42.10")

    # Concatenated / camelCase balance names without spaces (e.g. BeginningBalance, EndingBalance)
    concat_csv = (
        "Date,Description,Amount,Balance\n"
        "02/01/2026,BeginningBalance,41258.92,41258.92\n"
        "02/15/2026,OpeningBalance,41258.92,41258.92\n"
        "02/28/2026,Interest Paid,130.02,51379.87\n"
        "02/28/2026,EndingBalance,51379.87,51379.87\n"
    ).encode()
    stmt4, _, _ = detect_and_parse("marcus_concat.csv", concat_csv)
    assert len(stmt4.transactions) == 1
    assert stmt4.transactions[0].raw_description == "Interest Paid"
    assert stmt4.ending_balance == Decimal("51379.87")


def test_pdf_failure_produces_clear_error_message():
    import pytest

    with pytest.raises(ValueError, match="not a valid PDF"):
        detect_and_parse("broken_statement.pdf", b"not actually a pdf")

    empty_csv = b"Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #\n"
    with pytest.raises(ValueError, match="0 transactions"):
        detect_and_parse("empty_chase.csv", empty_csv)


def test_chase_mortgage_pdf(monkeypatch):
    import types
    import app.services.parsers.chase as chase_mod

    sample_text = (
        "CHASE HOME LENDING\n"
        "Mortgage Statement\n"
        "Statement Date: December 18, 2026\n"
        "Loan Number: XXXXX5678\n"
        "Outstanding Principal Balance: $482,315.42\n"
        "Escrow Balance: $6,240.18\n"
        "Interest Rate: 6.125%\n"
        "Payment Amount: $3,412.50\n"
        "Transaction Activity\n"
        "12/01/2026 Mortgage Payment Received $3,412.50\n"
        "12/10/2026 Property Tax Disbursement -$2,150.00\n"
        "Explanation of Amount Due\n"
    )

    class _FakePage:
        def extract_text(self):
            return sample_text

    class _FakePdf:
        pages = [_FakePage()]
        def __enter__(self): return self
        def __exit__(self, *args): pass

    monkeypatch.setattr(chase_mod, "pdfplumber", types.SimpleNamespace(open=lambda *_a, **_kw: _FakePdf()))
    stmt, conf, _ = detect_and_parse("Chase_Mortgage_Dec2026.pdf", b"%PDF-1.7 fake")
    assert conf >= 0.95
    assert stmt.parser_name == "chase_mortgage_pdf"
    assert stmt.institution_preset == "chase"
    assert stmt.account_type_hint == "loan"
    assert stmt.account_mask == "5678"
    assert stmt.ending_balance == Decimal("482315.42")
    assert stmt.balance_date.isoformat() == "2026-12-18"
    assert len(stmt.transactions) == 2
    assert stmt.transactions[0].amount == Decimal("3412.50")
    assert stmt.transactions[1].amount == Decimal("-2150.00")


def test_all_bank_pdf_parsers(monkeypatch):
    import types
    import app.services.parsers.chase as chase_mod
    import app.services.parsers.pdf_utils as pdf_utils_mod

    samples = {
        "Chase_Sapphire_Jan2027.pdf": (
            "CHASE\nSapphire Reserve\nOpening/Closing Date 12/05/26 - 01/04/27\n"
            "Account Number: XXXX XXXX XXXX 9014\nNew Balance $1,245.67\n"
            "ACCOUNT ACTIVITY\n"
            "12/28 TST* OSTERIA BELLA 124.50\n"
            "01/02 PAYMENT THANK YOU -1000.00\n"
            "INTEREST CHARGES\n",
            "chase_credit_pdf", "credit", "9014", Decimal("1245.67"), "2026-12-28", Decimal("-124.50"),
        ),
        "Amex_Gold_Dec2026.pdf": (
            "American Express\nClosing Date 12/20/26\nAccount Ending 1008\n"
            "New Balance $642.10\n"
            "New Charges\n"
            "12/05/26 NETFLIX.COM 22.99\n"
            "12/15/26 ONLINE PAYMENT - THANK YOU -500.00\n"
            "Interest Charge Calculation\n",
            "amex_pdf", "credit", "1008", Decimal("642.10"), "2026-12-05", Decimal("-22.99"),
        ),
        "CapitalOne_VentureX_Dec2026.pdf": (
            "Capital One\nStatement Period: Nov 21, 2026 - Dec 20, 2026\n"
            "Account ending in 3342\nNew Balance $388.00\n"
            "Transactions\n"
            "Dec 12 APPLE.COM/BILL $19.99\n"
            "Dec 18 CAPITAL ONE AUTOPAY -$200.00\n"
            "Year-to-Date\n",
            "capital_one_credit_pdf", "credit", "3342", Decimal("388.00"), "2026-12-12", Decimal("-19.99"),
        ),
        "Discover_It_Dec2026.pdf": (
            "DISCOVER\nClosing Date: 12/22/2026\nCard Number ending in 7719\n"
            "New Balance $214.60\n"
            "TRANSACTIONS\n"
            "12/13 AMAZON.COM $114.60\n"
            "12/19 DIRECTPAY FULL BALANCE -$100.00\n"
            "CASHBACK BONUS\n",
            "discover_credit_pdf", "credit", "7719", Decimal("214.60"), "2026-12-13", Decimal("-114.60"),
        ),
    }

    for fname, (txt, exp_parser, exp_type, exp_mask, exp_bal, exp_dt, exp_amt) in samples.items():
        class _FakePage:
            def extract_text(self, _t=txt): return _t
        class _FakePdf:
            pages = [_FakePage()]
            def __enter__(self): return self
            def __exit__(self, *args): pass
        fake_plumber = types.SimpleNamespace(open=lambda *_a, **_kw: _FakePdf())
        monkeypatch.setattr(chase_mod, "pdfplumber", fake_plumber)
        monkeypatch.setattr(pdf_utils_mod, "pdfplumber", fake_plumber)
        stmt, conf, _ = detect_and_parse(fname, b"%PDF-1.7 fake")
        assert conf >= 0.9, f"{fname}: low confidence {conf}"
        assert stmt.parser_name == exp_parser, f"{fname}: got {stmt.parser_name}"
        assert stmt.account_type_hint == exp_type, f"{fname}: got {stmt.account_type_hint}"
        assert stmt.account_mask == exp_mask, f"{fname}: got {stmt.account_mask}"
        assert stmt.ending_balance == exp_bal, f"{fname}: got {stmt.ending_balance}"
        assert stmt.transactions[0].posted_date.isoformat() == exp_dt, f"{fname}: got {stmt.transactions[0].posted_date}"
        assert stmt.transactions[0].amount == exp_amt, f"{fname}: got {stmt.transactions[0].amount}"


def test_fidelity_consolidated_multi_account_pdf():
    from app.services.parsers.fidelity import FidelityParser

    pages = [
        "INVESTMENT REPORT\nDecember 1, 2026 - December 31, 2026\nYour Portfolio Value: $193,800.50\n",
        (
            "Portfolio Summary\nAccounts Included in This Report\n"
            "Rollover IRA Z28-539629 $95,000.00 $102,450.25\n"
            "Individual Brokerage X12-345678 $70,000.00 $78,350.25\n"
            "529 College Savings 333-444555 $12,500.00 $13,000.00\n"
        ),
        (
            "Holdings Account # Z28-539629\nROLLOVER IRA\n"
            "Description Beginning Market Value Quantity Price Per Unit Ending Market Value Total Cost Basis Unrealized Gain/Loss\n"
            "Core Account\n"
            "FIDELITY GOVERNMENT MONEY MARKET (SPAXX) $2,400.00 2,450.250 $1.0000 $2,450.25 not applicable not applicable\n"
            "Mutual Funds\n"
            "FIDELITY 500 INDEX FUND (FXAIX) $92,600.00 500.000 $200.0000 $100,000.00 c $75,000.00 $25,000.00\n"
        ),
        (
            "Activity Account # Z28-539629\nROLLOVER IRA\n"
            "Dividends, Interest & Other Income\n"
            "12/15 FIDELITY 500 INDEX FUND (FXAIX) Dividend Received $412.50\n"
            "Securities Bought & Sold\n"
            "12/15 FIDELITY 500 INDEX FUND (FXAIX) Reinvestment 2.063 $200.00 −$412.50\n"
            "Daily Additions and Subtractions\n"
            "12/15 SPAXX Purchase into Core Account $412.50\n"
        ),
        (
            "Holdings Account # X12-345678\nIndividual - TOD\n"
            "Description Beginning Market Value Quantity Price Per Unit Ending Market Value Total Cost Basis Unrealized Gain/Loss\n"
            "Stocks\n"
            "APPLE INC (AAPL) $70,000.00 356.137 $220.0000 $78,350.25 $60,000.00 $18,350.25\n"
            "Activity\n"
            "Deposits & Withdrawals\n"
            "12/02 Electronic Funds Transfer Received $2,500.00 12/18 ATM Withdrawal −$200.00\n"
        ),
        (
            "Account Summary Account # 333-444555\n529 College Savings\nAccount Value: $13,000.00\n"
            "Holdings\n"
            "Description Percent of Total Value Quantity Unit Price Ending Value\n"
            "NH PORTFOLIO 2039 (FIDELITY INDEX) 100.00% 650.000 $20.0000 $13,000.00\n"
            "Activity\nDeposits\n12/12 529 Automatic Contribution $500.00\n"
        ),
    ]
    stmt = FidelityParser()._parse_pdf_pages("Fidelity_Statement_Dec_2026.pdf", pages)
    assert len(stmt.account_summaries) == 3
    assert {s.account_mask for s in stmt.account_summaries} == {"9629", "5678", "4555"}
    assert stmt.ending_balance == Decimal("193800.50")
    assert len(stmt.holdings) == 4
    assert len(stmt.transactions) == 5
    assert sum(1 for t in stmt.transactions if t.account_mask == "9629") == 2
    assert sum(1 for t in stmt.transactions if t.account_mask == "5678") == 2
    assert sum(1 for t in stmt.transactions if t.account_mask == "4555") == 1

