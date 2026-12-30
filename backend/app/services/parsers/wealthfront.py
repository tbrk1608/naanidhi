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
from app.services.parsers.pdf_utils import extract_account_mask


def _mask_from_value(raw: str | None) -> str | None:
    if not raw:
        return None
    digits = re.sub(r"\D", "", str(raw))
    return digits[-4:] if len(digits) >= 4 else None


class WealthfrontParser(BaseStatementParser):
    """Parses Wealthfront Cash Account CSV, Investment Activity CSV, and PDF statements."""

    name = "wealthfront"
    institution_preset = "wealthfront"
    institution_name = "Wealthfront"
    default_currency = "USD"

    def can_parse(self, filename: str, content: bytes, headers: list[str] | None = None) -> float:
        lower = filename.lower()
        if lower.endswith(".csv"):
            hdrs = {h.lower() for h in (headers or [])}
            if "wealthfront" in lower and ({"date", "amount"}.issubset(hdrs) or {"transaction date", "amount"}.issubset(hdrs)):
                return 0.96
            if {"date", "type", "description", "amount", "balance"}.issubset(hdrs) and "wealthfront" in lower:
                return 0.98
        if lower.endswith(".pdf"):
            try:
                with pdfplumber.open(io.BytesIO(content)) as pdf:
                    first_text = (pdf.pages[0].extract_text() or "").lower()
                    if "wealthfront" in first_text:
                        return 0.97
            except Exception:
                return 0.0
        return 0.0

    def _parse_pdf(self, filename: str, content: bytes) -> ParsedStatement:
        stmt = ParsedStatement(
            parser_name="wealthfront_pdf",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint="investment",
        )
        texts = []
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages:
                texts.append(page.extract_text() or "")
        text = "\n".join(texts)

        stmt.account_mask = extract_account_mask(text, filename)

        if "cash account" in text.lower():
            stmt.account_type_hint = "savings"

        bal_match = re.search(r"(?i)(?:ending|total\s+account)\s+(?:balance|value)[:\s]+\$?([\d,]+\.\d{2})", text)
        if bal_match:
            stmt.ending_balance = parse_decimal(bal_match.group(1))

        line_re = re.compile(
            r"^(?P<date>\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})\s+(?P<desc>.+?)\s+(?P<amt>[-+]?\$?[\d,]+\.\d{2})(?:\s+\$?(?P<bal>[\d,]+\.\d{2}))?$"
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
            if is_balance_summary_description(desc):
                if is_ending_balance_description(desc) and (latest_date is None or dt >= latest_date):
                    stmt.ending_balance = bal if bal is not None else amt
                    stmt.balance_date = dt
                    latest_date = dt
                continue
            if amt == 0:
                continue
            if latest_date is None or dt >= latest_date:
                latest_date = dt
            stmt.transactions.append(
                ParsedTransaction(
                    posted_date=dt,
                    amount=amt,
                    raw_description=desc,
                    merchant_name=clean_merchant_name(desc),
                    currency="USD",
                    running_balance=bal,
                    account_mask=stmt.account_mask,
                )
            )
        if stmt.ending_balance is not None and latest_date:
            stmt.balance_date = latest_date
        return stmt

    def parse(self, filename: str, content: bytes) -> ParsedStatement:
        if filename.lower().endswith(".pdf"):
            return self._parse_pdf(filename, content)

        headers, rows = read_csv_rows(content)
        hdr_lower = {h.lower(): h for h in headers}
        is_invest = "symbol" in hdr_lower or "security" in hdr_lower

        stmt = ParsedStatement(
            parser_name="wealthfront_invest_csv" if is_invest else "wealthfront_cash_csv",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint="investment" if is_invest else "savings",
            account_mask=extract_account_mask("", filename),
        )

        date_col = hdr_lower.get("date") or hdr_lower.get("transaction date")
        desc_col = hdr_lower.get("description") or hdr_lower.get("merchant") or hdr_lower.get("type")
        amt_col = hdr_lower.get("amount")
        bal_col = hdr_lower.get("balance")
        acct_col = (
            hdr_lower.get("account number")
            or hdr_lower.get("account #")
            or hdr_lower.get("account no")
            or hdr_lower.get("account")
        )

        latest_date = None
        latest_bal = None
        for row in rows:
            dt = parse_date_flexible(row.get(date_col or ""))
            amt = parse_decimal(row.get(amt_col or ""))
            raw_desc = (row.get(desc_col or "") or "Wealthfront Activity").strip()
            if not dt or amt is None:
                continue
            row_mask = _mask_from_value(row.get(acct_col)) if acct_col else None
            if row_mask and not stmt.account_mask:
                stmt.account_mask = row_mask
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
                    account_mask=row_mask or stmt.account_mask,
                )
            )
        if latest_bal is not None:
            stmt.ending_balance = latest_bal
            stmt.balance_date = latest_date
        return stmt
