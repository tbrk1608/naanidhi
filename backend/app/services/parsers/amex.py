from __future__ import annotations

import io
import re

import openpyxl

from app.services.parsers.base import (
    BaseStatementParser,
    ParsedStatement,
    ParsedTransaction,
    clean_merchant_name,
    parse_date_flexible,
    parse_decimal,
    read_csv_rows,
)


class AmexParser(BaseStatementParser):
    """Parses American Express CSV and Excel (.xlsx) activity exports.

    Note: Amex card exports list charges as positive numbers and payments/credits as negative,
    so we normalize to VaultFlow's universal convention (negative = spend, positive = credit/payment).
    """

    name = "amex"
    institution_preset = "amex"
    institution_name = "American Express"
    default_currency = "USD"

    def can_parse(self, filename: str, content: bytes, headers: list[str] | None = None) -> float:
        lower = filename.lower()
        if lower.endswith(".csv"):
            hdrs = {h.lower() for h in (headers or [])}
            if {"date", "description", "card member", "account #", "amount"}.issubset(hdrs):
                return 0.98
            if {"date", "description", "amount", "extended details"}.issubset(hdrs):
                return 0.96
            if ("amex" in lower or "american" in lower) and {"date", "description", "amount"}.issubset(hdrs):
                return 0.92
            return 0.0
        if lower.endswith(".xlsx") and ("amex" in lower or "american" in lower or "activity" in lower):
            try:
                wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
                ws = wb.active
                for row in ws.iter_rows(min_row=1, max_row=15, values_only=True):
                    cells = {str(c).strip().lower() for c in row if c is not None}
                    if {"date", "description", "amount"}.issubset(cells) and (
                        "card member" in cells or "appears on your statement as" in cells or "amex" in lower
                    ):
                        return 0.95
            except Exception:
                return 0.0
        return 0.0

    def _parse_rows(self, headers: list[str], rows: list[dict[str, str]], parser_name: str) -> ParsedStatement:
        hdr_lower = {h.lower(): h for h in headers}
        stmt = ParsedStatement(
            parser_name=parser_name,
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint="credit",
        )

        date_col = hdr_lower.get("date")
        desc_col = hdr_lower.get("description")
        amt_col = hdr_lower.get("amount")
        cat_col = hdr_lower.get("category")
        acct_col = hdr_lower.get("account #")

        for row in rows:
            dt = parse_date_flexible(row.get(date_col or ""))
            raw_amt = parse_decimal(row.get(amt_col or ""))
            raw_desc = (row.get(desc_col or "") or "").strip()
            if not dt or raw_amt is None or not raw_desc:
                continue

            # Flip Amex sign convention: positive charge -> negative outflow
            normalized_amt = -raw_amt
            mask = None
            if acct_col and row.get(acct_col):
                m = re.search(r"(\d{4,5})$", row[acct_col].strip())
                if m:
                    mask = m.group(1)[-4:]
                    stmt.account_mask = stmt.account_mask or mask

            stmt.transactions.append(
                ParsedTransaction(
                    posted_date=dt,
                    amount=normalized_amt,
                    raw_description=raw_desc,
                    merchant_name=clean_merchant_name(raw_desc),
                    currency="USD",
                    suggested_category=row.get(cat_col) if cat_col else None,
                    account_mask=mask,
                )
            )
        return stmt

    def parse(self, filename: str, content: bytes) -> ParsedStatement:
        if filename.lower().endswith(".xlsx"):
            wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            ws = wb.active
            header_row: list[str] = []
            dict_rows: list[dict[str, str]] = []
            for row in ws.iter_rows(values_only=True):
                vals = [str(c).strip() if c is not None else "" for c in row]
                if not header_row:
                    lower_set = {v.lower() for v in vals}
                    if {"date", "description", "amount"}.issubset(lower_set):
                        header_row = vals
                    continue
                if any(vals):
                    dict_rows.append({header_row[i]: vals[i] for i in range(min(len(header_row), len(vals)))})
            return self._parse_rows(header_row, dict_rows, "amex_xlsx")

        headers, rows = read_csv_rows(content)
        return self._parse_rows(headers, rows, "amex_csv")
