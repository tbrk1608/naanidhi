from __future__ import annotations

from typing import Any

from app.services.parsers.base import (
    ParsedStatement,
    ParsedTransaction,
    clean_merchant_name,
    parse_date_flexible,
    parse_decimal,
    read_csv_rows,
)


def parse_with_custom_mapping(
    filename: str,
    content: bytes,
    mapping: dict[str, Any],
) -> ParsedStatement:
    """Parse any CSV using a user-configured column mapping.

    Expected mapping keys:
      - date_col: str
      - description_col: str
      - amount_col: str | None (single signed column)
      - debit_col: str | None
      - credit_col: str | None
      - balance_col: str | None
      - invert_sign: bool (True for credit card exports where purchases are positive)
      - dayfirst: bool (True for DD/MM/YYYY formats)
      - currency: str ("USD" or "INR")
    """
    headers, rows = read_csv_rows(content)
    date_col = mapping.get("date_col", "")
    desc_col = mapping.get("description_col", "")
    amount_col = mapping.get("amount_col")
    debit_col = mapping.get("debit_col")
    credit_col = mapping.get("credit_col")
    balance_col = mapping.get("balance_col")
    invert_sign = bool(mapping.get("invert_sign", False))
    dayfirst = bool(mapping.get("dayfirst", False))
    currency = (mapping.get("currency") or "USD").upper()

    stmt = ParsedStatement(
        parser_name="custom_csv",
        institution_preset="custom",
        institution_name=mapping.get("institution_name") or "Custom CSV",
        currency=currency,
        account_type_hint=mapping.get("account_type") or "checking",
    )

    latest_date = None
    latest_balance = None

    for row in rows:
        dt = parse_date_flexible(row.get(date_col, ""), dayfirst=dayfirst)
        raw_desc = (row.get(desc_col, "") or "").strip()
        if not dt or not raw_desc:
            continue

        amt = None
        if debit_col or credit_col:
            debit = parse_decimal(row.get(debit_col, "")) if debit_col else None
            credit = parse_decimal(row.get(credit_col, "")) if credit_col else None
            if debit is not None and debit != 0:
                amt = -abs(debit)
            elif credit is not None and credit != 0:
                amt = abs(credit)
        elif amount_col:
            amt = parse_decimal(row.get(amount_col, ""))
            if amt is not None and invert_sign:
                amt = -amt

        if amt is None:
            continue

        bal = parse_decimal(row.get(balance_col, "")) if balance_col else None
        if bal is not None and (latest_date is None or dt >= latest_date):
            latest_date = dt
            latest_balance = bal

        stmt.transactions.append(
            ParsedTransaction(
                posted_date=dt,
                amount=amt,
                raw_description=raw_desc,
                merchant_name=clean_merchant_name(raw_desc),
                currency=currency,
                running_balance=bal,
            )
        )

    if latest_balance is not None:
        stmt.ending_balance = latest_balance
        stmt.balance_date = latest_date
    return stmt
