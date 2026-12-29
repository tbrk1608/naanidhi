from __future__ import annotations

import io
import re

import pdfplumber

from app.services.parsers.base import (
    BaseStatementParser,
    ParsedStatement,
    ParsedTransaction,
    clean_merchant_name,
    is_balance_summary_description,
    is_ending_balance_description,
    parse_date_flexible,
    parse_decimal,
    read_csv_rows,
)


class MarcusParser(BaseStatementParser):
    """Parses Marcus by Goldman Sachs High-Yield Savings CSV & PDF statements."""

    name = "marcus"
    institution_preset = "marcus"
    institution_name = "Marcus by Goldman Sachs"
    default_currency = "USD"

    def can_parse(self, filename: str, content: bytes, headers: list[str] | None = None) -> float:
        lower = filename.lower()
        if lower.endswith(".csv"):
            hdrs = {h.lower() for h in (headers or [])}
            if "marcus" in lower and ({"date", "amount"}.issubset(hdrs) or {"transaction date", "amount"}.issubset(hdrs)):
                return 0.96
            if {"transaction date", "description", "amount", "balance"}.issubset(hdrs) and "goldman" in lower:
                return 0.94
        if lower.endswith(".pdf"):
            try:
                with pdfplumber.open(io.BytesIO(content)) as pdf:
                    first_text = (pdf.pages[0].extract_text() or "").lower()
                    if "marcus" in first_text and "goldman sachs" in first_text:
                        return 0.97
            except Exception:
                return 0.0
        return 0.0

    def _parse_pdf(self, content: bytes) -> ParsedStatement:
        stmt = ParsedStatement(
            parser_name="marcus_pdf",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint="savings",
        )
        full_text = []
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages:
                full_text.append(page.extract_text() or "")
        text = "\n".join(full_text)

        # Look for Ending Balance
        bal_match = re.search(r"(?i)ending\s+balance[:\s]+\$?([\d,]+\.\d{2})", text)
        if bal_match:
            stmt.ending_balance = parse_decimal(bal_match.group(1))

        # Match standard transaction lines: MM/DD/YYYY Description $Amount [$Balance]
        line_re = re.compile(
            r"^(?P<date>\d{2}/\d{2}/\d{4})\s+(?P<desc>.+?)\s+(?P<amt>[-+]?\$?[\d,]+\.\d{2})(?:\s+\$?(?P<bal>[\d,]+\.\d{2}))?$"
        )
        latest_date = None
        for line in text.splitlines():
            m = line_re.match(line.strip())
            if not m:
                continue
            dt = parse_date_flexible(m.group("date"))
            amt = parse_decimal(m.group("amt"))
            desc = m.group("desc").strip()
            bal = parse_decimal(m.group("bal")) if m.group("bal") else None
            if not dt or amt is None:
                continue
            low_desc = desc.lower()
            if is_balance_summary_description(desc):
                # Never treat Beginning/Ending Balance summary rows as ledger transactions.
                if is_ending_balance_description(desc) and (latest_date is None or dt >= latest_date):
                    stmt.ending_balance = bal if bal is not None else amt
                    stmt.balance_date = dt
                    latest_date = dt
                continue
            if amt == 0:
                continue
            if "withdrawal" in low_desc and amt > 0:
                amt = -amt
            if latest_date is None or dt >= latest_date:
                latest_date = dt
                if bal is not None and stmt.ending_balance is None:
                    stmt.ending_balance = bal
            stmt.transactions.append(
                ParsedTransaction(
                    posted_date=dt,
                    amount=amt,
                    raw_description=desc,
                    merchant_name=clean_merchant_name(desc),
                    currency="USD",
                    running_balance=bal,
                )
            )
        if stmt.ending_balance is not None and latest_date:
            stmt.balance_date = latest_date
        return stmt

    def parse(self, filename: str, content: bytes) -> ParsedStatement:
        if filename.lower().endswith(".pdf"):
            return self._parse_pdf(content)

        headers, rows = read_csv_rows(content)
        hdr_lower = {h.lower(): h for h in headers}
        stmt = ParsedStatement(
            parser_name="marcus_csv",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint="savings",
        )
        date_col = hdr_lower.get("transaction date") or hdr_lower.get("date")
        desc_col = hdr_lower.get("description") or hdr_lower.get("type")
        amt_col = hdr_lower.get("amount")
        bal_col = hdr_lower.get("balance") or hdr_lower.get("running balance")

        latest_date = None
        latest_bal = None
        for row in rows:
            dt = parse_date_flexible(row.get(date_col or ""))
            amt = parse_decimal(row.get(amt_col or ""))
            raw_desc = (row.get(desc_col or "") or "Marcus Savings Activity").strip()
            if not dt or amt is None:
                continue
            bal = parse_decimal(row.get(bal_col)) if bal_col else None
            if is_balance_summary_description(raw_desc):
                if is_ending_balance_description(raw_desc) and (latest_date is None or dt >= latest_date):
                    latest_date = dt
                    latest_bal = bal if bal is not None else amt
                continue
            if amt == 0:
                continue
            if bal is not None and (latest_date is None or dt >= latest_date):
                latest_date = dt
                latest_bal = bal
            stmt.transactions.append(
                ParsedTransaction(
                    posted_date=dt,
                    amount=amt,
                    raw_description=raw_desc,
                    merchant_name=clean_merchant_name(raw_desc),
                    currency="USD",
                    running_balance=bal,
                )
            )
        if latest_bal is not None:
            stmt.ending_balance = latest_bal
            stmt.balance_date = latest_date
        return stmt
