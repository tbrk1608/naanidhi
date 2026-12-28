from __future__ import annotations

import re

from app.services.parsers.base import (
    BaseStatementParser,
    ParsedStatement,
    ParsedTransaction,
    clean_merchant_name,
    parse_date_flexible,
    parse_decimal,
    read_csv_rows,
)


class ChaseParser(BaseStatementParser):
    """Parses Chase Checking/Savings CSV and Chase Credit Card CSV exports."""

    name = "chase_csv"
    institution_preset = "chase"
    institution_name = "Chase"
    default_currency = "USD"

    def can_parse(self, filename: str, content: bytes, headers: list[str] | None = None) -> float:
        if not filename.lower().endswith(".csv"):
            return 0.0
        hdrs = {h.lower() for h in (headers or [])}
        # Chase Checking signature
        if {"details", "posting date", "description", "amount", "type", "balance"}.issubset(hdrs):
            return 0.98
        # Chase Credit Card signature
        if {"transaction date", "post date", "description", "category", "type", "amount"}.issubset(hdrs):
            return 0.96
        if "chase" in filename.lower() and {"description", "amount"}.issubset(hdrs):
            return 0.85
        return 0.0

    def parse(self, filename: str, content: bytes) -> ParsedStatement:
        headers, rows = read_csv_rows(content)
        hdr_lower = {h.lower(): h for h in headers}
        is_checking = "posting date" in hdr_lower or "balance" in hdr_lower
        mask_match = re.search(r"chase[_\-\s]*(\d{4})(?!\d)", filename, re.IGNORECASE)
        account_mask = mask_match.group(1) if mask_match else None

        stmt = ParsedStatement(
            parser_name="chase_checking_csv" if is_checking else "chase_credit_csv",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint="checking" if is_checking else "credit",
            account_mask=account_mask,
        )

        date_col = hdr_lower.get("posting date") or hdr_lower.get("post date") or hdr_lower.get("transaction date")
        desc_col = hdr_lower.get("description")
        amt_col = hdr_lower.get("amount")
        bal_col = hdr_lower.get("balance")
        cat_col = hdr_lower.get("category")

        latest_date = None
        latest_balance = None

        for row in rows:
            dt = parse_date_flexible(row.get(date_col or ""))
            amt = parse_decimal(row.get(amt_col or ""))
            raw_desc = (row.get(desc_col or "") or "").strip()
            if not dt or amt is None or not raw_desc:
                continue

            bal = parse_decimal(row.get(bal_col)) if bal_col else None
            if bal is not None and (latest_date is None or dt >= latest_date):
                latest_date = dt
                latest_balance = bal

            stmt.transactions.append(
                ParsedTransaction(
                    posted_date=dt,
                    amount=amt,
                    raw_description=raw_desc,
                    merchant_name=clean_merchant_name(raw_desc),
                    currency="USD",
                    suggested_category=row.get(cat_col) if cat_col else None,
                    running_balance=bal,
                )
            )

        if latest_balance is not None:
            stmt.ending_balance = latest_balance
            stmt.balance_date = latest_date
        return stmt
