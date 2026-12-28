from __future__ import annotations

from app.services.parsers.base import (
    BaseStatementParser,
    ParsedStatement,
    ParsedTransaction,
    clean_merchant_name,
    parse_date_flexible,
    parse_decimal,
    read_csv_rows,
)


class DiscoverParser(BaseStatementParser):
    """Parses Discover Credit Card CSV and Discover Bank CSV exports.

    Discover Card CSV lists charges as positive and payments/credits as negative -> inverted to signed convention.
    """

    name = "discover_csv"
    institution_preset = "discover"
    institution_name = "Discover"
    default_currency = "USD"

    def can_parse(self, filename: str, content: bytes, headers: list[str] | None = None) -> float:
        if not filename.lower().endswith(".csv"):
            return 0.0
        hdrs = {h.lower() for h in (headers or [])}
        if {"trans. date", "post date", "description", "amount", "category"}.issubset(hdrs):
            return 0.99
        if "discover" in filename.lower() and {"description", "amount"}.issubset(hdrs):
            return 0.90
        return 0.0

    def parse(self, filename: str, content: bytes) -> ParsedStatement:
        headers, rows = read_csv_rows(content)
        hdr_lower = {h.lower(): h for h in headers}
        is_bank = "balance" in hdr_lower and "trans. date" not in hdr_lower

        stmt = ParsedStatement(
            parser_name="discover_bank_csv" if is_bank else "discover_credit_csv",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint="savings" if is_bank else "credit",
        )

        date_col = hdr_lower.get("post date") or hdr_lower.get("trans. date") or hdr_lower.get("transaction date") or hdr_lower.get("date")
        desc_col = hdr_lower.get("description") or hdr_lower.get("transaction description")
        amt_col = hdr_lower.get("amount")
        cat_col = hdr_lower.get("category")
        bal_col = hdr_lower.get("balance")

        latest_date = None
        latest_balance = None

        for row in rows:
            dt = parse_date_flexible(row.get(date_col or ""))
            raw_amt = parse_decimal(row.get(amt_col or ""))
            raw_desc = (row.get(desc_col or "") or "").strip()
            if not dt or raw_amt is None or not raw_desc:
                continue

            # Credit card exports invert sign; bank exports keep signed amount
            amt = raw_amt if is_bank else -raw_amt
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
