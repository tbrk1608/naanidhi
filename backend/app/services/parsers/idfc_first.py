from __future__ import annotations

import io
import re

import openpyxl
import pdfplumber

from app.services.parsers.base import (
    BaseStatementParser,
    ParsedStatement,
    ParsedTransaction,
    clean_merchant_name,
    parse_date_flexible,
    parse_decimal,
    read_csv_rows,
)


class IdfcFirstParser(BaseStatementParser):
    """Parses IDFC First Bank (India, INR) statements in Excel (.xlsx), CSV, and PDF formats.

    Handles standard IDFC headers:
    Transaction Date | Value Date | Particulars | Cheque No. | Debit | Credit | Balance
    and Indian date/number conventions (dd-MMM-yyyy, dd/mm/yyyy, ₹1,25,000.00).
    """

    name = "idfc_first"
    institution_preset = "idfc_first"
    institution_name = "IDFC First Bank"
    default_currency = "INR"

    def can_parse(self, filename: str, content: bytes, headers: list[str] | None = None) -> float:
        lower = filename.lower()
        if lower.endswith(".xlsx"):
            try:
                wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
                ws = wb.active
                text_hits = 0
                has_idfc_headers = False
                for row in ws.iter_rows(min_row=1, max_row=35, values_only=True):
                    vals = [str(c).strip().lower() for c in row if c is not None]
                    joined = " ".join(vals)
                    if "idfc" in joined:
                        text_hits += 1
                    cell_set = set(vals)
                    if "particulars" in cell_set and ("debit" in cell_set or "withdrawal" in cell_set) and ("credit" in cell_set or "deposit" in cell_set):
                        has_idfc_headers = True
                if text_hits > 0 and has_idfc_headers:
                    return 0.99
                if has_idfc_headers and ("idfc" in lower or "inr" in lower):
                    return 0.96
                if has_idfc_headers:
                    return 0.85
            except Exception:
                return 0.0
        if lower.endswith(".csv"):
            hdrs = {h.lower() for h in (headers or [])}
            if {"transaction date", "particulars", "debit", "credit", "balance"}.issubset(hdrs):
                return 0.98
            if "idfc" in lower and ("particulars" in hdrs or "narration" in hdrs or "description" in hdrs):
                return 0.95
        if lower.endswith(".pdf"):
            try:
                with pdfplumber.open(io.BytesIO(content)) as pdf:
                    first_text = (pdf.pages[0].extract_text() or "").lower()
                    if "idfc first" in first_text or "idfc bank" in first_text:
                        return 0.98
            except Exception:
                return 0.0
        return 0.0

    def _parse_table_rows(
        self, headers: list[str], rows: list[dict[str, str]], parser_name: str
    ) -> ParsedStatement:
        hdr_lower = {h.lower(): h for h in headers}
        stmt = ParsedStatement(
            parser_name=parser_name,
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="INR",
            account_type_hint="savings",
        )

        date_col = (
            hdr_lower.get("transaction date")
            or hdr_lower.get("txn date")
            or hdr_lower.get("value date")
            or hdr_lower.get("date")
        )
        desc_col = (
            hdr_lower.get("particulars")
            or hdr_lower.get("narration")
            or hdr_lower.get("description")
            or hdr_lower.get("transaction details")
        )
        debit_col = hdr_lower.get("debit") or hdr_lower.get("withdrawal") or hdr_lower.get("withdrawal amt.")
        credit_col = hdr_lower.get("credit") or hdr_lower.get("deposit") or hdr_lower.get("deposit amt.")
        amt_col = hdr_lower.get("amount")
        bal_col = hdr_lower.get("balance") or hdr_lower.get("closing balance")

        latest_date = None
        latest_balance = None

        for row in rows:
            dt = parse_date_flexible(row.get(date_col or ""), dayfirst=True)
            raw_desc = (row.get(desc_col or "") or "").strip()
            if not dt or not raw_desc:
                continue

            debit = parse_decimal(row.get(debit_col)) if debit_col else None
            credit = parse_decimal(row.get(credit_col)) if credit_col else None
            if debit is not None and debit != 0:
                amt = -abs(debit)
            elif credit is not None and credit != 0:
                amt = abs(credit)
            elif amt_col:
                amt = parse_decimal(row.get(amt_col))
            else:
                continue

            if amt is None:
                continue

            bal = parse_decimal(row.get(bal_col)) if bal_col else None
            if bal is not None and (latest_date is None or dt >= latest_date):
                latest_date = dt
                latest_balance = bal

            suggested = None
            low = raw_desc.lower()
            if "interest" in low:
                suggested = "Interest & Dividends"
            elif any(k in low for k in ("wise", "remitly", "xoom", "inward remittance", "swift")):
                suggested = "US to India Remittance"
            elif any(k in low for k in ("swiggy", "zomato", "blinkit", "zepto", "bigbasket")):
                suggested = "India Local & Family"

            stmt.transactions.append(
                ParsedTransaction(
                    posted_date=dt,
                    amount=amt,
                    raw_description=raw_desc,
                    merchant_name=clean_merchant_name(raw_desc),
                    currency="INR",
                    suggested_category=suggested,
                    running_balance=bal,
                )
            )

        if latest_balance is not None:
            stmt.ending_balance = latest_balance
            stmt.balance_date = latest_date
        return stmt

    def _parse_pdf(self, content: bytes) -> ParsedStatement:
        stmt = ParsedStatement(
            parser_name="idfc_first_pdf",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="INR",
            account_type_hint="savings",
        )
        headers: list[str] = []
        dict_rows: list[dict[str, str]] = []
        full_text = []

        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages:
                full_text.append(page.extract_text() or "")
                for table in page.extract_tables() or []:
                    for raw_row in table:
                        vals = [(c or "").replace("\n", " ").strip() for c in raw_row]
                        if not headers:
                            low = {v.lower() for v in vals}
                            if "particulars" in low and ("debit" in low or "credit" in low):
                                headers = vals
                            continue
                        if any(vals) and len(vals) >= 3:
                            dict_rows.append(
                                {headers[i]: vals[i] for i in range(min(len(headers), len(vals)))}
                            )

        if headers and dict_rows:
            return self._parse_table_rows(headers, dict_rows, "idfc_first_pdf")

        # Fallback regex for plain-text IDFC PDFs
        text = "\n".join(full_text)
        line_re = re.compile(
            r"^(?P<date>\d{2}[-/]\w{2,3}[-/]\d{2,4})\s+(?P<desc>.+?)\s+(?P<amt>[\d,]+\.\d{2})\s+(?P<drcr>DR|CR)\s+(?P<bal>[\d,]+\.\d{2})$",
            re.IGNORECASE,
        )
        latest_date = None
        latest_bal = None
        for line in text.splitlines():
            m = line_re.match(line.strip())
            if not m:
                continue
            dt = parse_date_flexible(m.group("date"), dayfirst=True)
            amt = parse_decimal(m.group("amt"))
            bal = parse_decimal(m.group("bal"))
            if not dt or amt is None:
                continue
            if m.group("drcr").upper() == "DR":
                amt = -abs(amt)
            else:
                amt = abs(amt)
            if bal is not None and (latest_date is None or dt >= latest_date):
                latest_date = dt
                latest_bal = bal
            stmt.transactions.append(
                ParsedTransaction(
                    posted_date=dt,
                    amount=amt,
                    raw_description=m.group("desc").strip(),
                    merchant_name=clean_merchant_name(m.group("desc")),
                    currency="INR",
                    running_balance=bal,
                )
            )
        if latest_bal is not None:
            stmt.ending_balance = latest_bal
            stmt.balance_date = latest_date
        return stmt

    def parse(self, filename: str, content: bytes) -> ParsedStatement:
        lower = filename.lower()
        if lower.endswith(".pdf"):
            return self._parse_pdf(content)
        if lower.endswith(".xlsx"):
            wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            ws = wb.active
            header_row: list[str] = []
            dict_rows: list[dict[str, str]] = []
            for row in ws.iter_rows(values_only=True):
                vals = [str(c).strip() if c is not None else "" for c in row]
                if not header_row:
                    low = {v.lower() for v in vals}
                    if ("particulars" in low or "narration" in low) and (
                        "debit" in low or "credit" in low or "withdrawal" in low
                    ):
                        header_row = vals
                    continue
                if any(vals):
                    dict_rows.append(
                        {header_row[i]: vals[i] for i in range(min(len(header_row), len(vals)))}
                    )
            return self._parse_table_rows(header_row, dict_rows, "idfc_first_xlsx")

        headers, rows = read_csv_rows(content)
        return self._parse_table_rows(headers, rows, "idfc_first_csv")
