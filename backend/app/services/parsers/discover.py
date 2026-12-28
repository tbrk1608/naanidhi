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
        lower = filename.lower()
        if lower.endswith(".pdf"):
            from app.services.parsers.pdf_utils import safe_pdf_preview_text

            preview = safe_pdf_preview_text(filename, content, max_pages=2).lower()
            if preview and ("discover" in preview or "discover" in lower):
                return 0.96
            return 0.0
        if not lower.endswith(".csv"):
            return 0.0
        hdrs = {h.lower() for h in (headers or [])}
        if {"trans. date", "post date", "description", "amount", "category"}.issubset(hdrs):
            return 0.99
        if "discover" in lower and {"description", "amount"}.issubset(hdrs):
            return 0.90
        return 0.0

    def _parse_pdf(self, filename: str, content: bytes) -> ParsedStatement:
        from datetime import date
        from app.services.parsers.pdf_utils import (
            extract_account_mask,
            extract_balance,
            extract_pdf_text,
            extract_statement_date,
            parse_dated_lines,
        )

        text = extract_pdf_text(content)
        low = text.lower()
        is_bank = any(k in low for k in ("cashback debit", "online savings", "money market", "beginning balance"))
        acct_type = "savings" if ("savings" in low) else ("checking" if is_bank else "credit")
        stmt_date = extract_statement_date(text, filename)
        mask = extract_account_mask(text, filename)
        bal = extract_balance(
            text,
            [
                r"(?i)new\s+balance[^\d$]{0,30}\$?\s*([\d,]+\.\d{2})",
                r"(?i)ending\s+balance[^\d$]{0,30}\$?\s*([\d,]+\.\d{2})",
            ],
        )
        txs = parse_dated_lines(
            text,
            stmt_date,
            is_credit_card=not is_bank,
            account_mask=mask,
            start_pattern=r"(?:TRANSACTIONS|Payments\s+and\s+Credits|Account\s+Activity)",
            end_pattern=r"(?:TOTAL\s+FEES\s+FOR|Interest\s+Charge\s+Calculation|CASHBACK\s+BONUS)",
            invert_positive_charges=not is_bank,
        )
        return ParsedStatement(
            parser_name="discover_bank_pdf" if is_bank else "discover_credit_pdf",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint=acct_type,
            account_mask=mask,
            transactions=txs,
            ending_balance=(abs(bal) if (bal is not None and not is_bank) else bal),
            balance_date=(stmt_date or max((t.posted_date for t in txs), default=date.today())) if bal is not None else None,
            warnings=["Parsed from Discover PDF. CSV or QFX is recommended when available for maximum accuracy."],
        )

    def parse(self, filename: str, content: bytes) -> ParsedStatement:
        if filename.lower().endswith(".pdf"):
            return self._parse_pdf(filename, content)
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
