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


class CapitalOneParser(BaseStatementParser):
    """Parses Capital One Credit Card CSV (Debit/Credit columns + Card No.) and 360 Checking/Savings CSV."""

    name = "capital_one_csv"
    institution_preset = "capital_one"
    institution_name = "Capital One"
    default_currency = "USD"

    def can_parse(self, filename: str, content: bytes, headers: list[str] | None = None) -> float:
        lower = filename.lower()
        if lower.endswith(".pdf"):
            from app.services.parsers.pdf_utils import safe_pdf_preview_text

            preview = safe_pdf_preview_text(filename, content, max_pages=2).lower()
            if preview and ("capital one" in preview or "capitalone" in preview or "capital" in lower):
                return 0.96
            return 0.0
        if not lower.endswith(".csv"):
            return 0.0
        hdrs = {h.lower() for h in (headers or [])}
        # Capital One Credit Card CSV signature
        if {"transaction date", "posted date", "card no.", "description", "debit", "credit"}.issubset(hdrs):
            return 0.99
        # Capital One 360 Checking/Savings signature
        if {"account number", "transaction description", "transaction date", "transaction type", "transaction amount", "balance"}.issubset(hdrs):
            return 0.98
        if "capital" in lower and {"description", "debit", "credit"}.issubset(hdrs):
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
        is_bank = any(k in low for k in ("360 checking", "360 performance savings", "money market", "beginning balance"))
        acct_type = "savings" if "savings" in low else ("checking" if is_bank else "credit")
        stmt_date = extract_statement_date(text, filename)
        mask = extract_account_mask(text, filename)
        bal = extract_balance(
            text,
            [
                r"(?i)new\s+balance[^\d$]{0,30}\$?\s*([\d,]+\.\d{2})",
                r"(?i)ending\s+balance[^\d$]{0,30}\$?\s*([\d,]+\.\d{2})",
                r"(?i)closing\s+balance[^\d$]{0,30}\$?\s*([\d,]+\.\d{2})",
            ],
        )
        txs = parse_dated_lines(
            text,
            stmt_date,
            is_credit_card=not is_bank,
            account_mask=mask,
            start_pattern=r"(?:Transactions|Account\s+Activity|Payments,\s+Credits\s+and\s+Adjustments)",
            end_pattern=r"(?:Total\s+Transactions|Interest\s+Charge\s+Calculation|Year-to-Date)",
            invert_positive_charges=not is_bank,
        )
        return ParsedStatement(
            parser_name="capital_one_bank_pdf" if is_bank else "capital_one_credit_pdf",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint=acct_type,
            account_mask=mask,
            transactions=txs,
            ending_balance=(abs(bal) if (bal is not None and not is_bank) else bal),
            balance_date=(stmt_date or max((t.posted_date for t in txs), default=date.today())) if bal is not None else None,
            warnings=["Parsed from Capital One PDF. CSV or QFX is recommended when available for maximum accuracy."],
        )

    def parse(self, filename: str, content: bytes) -> ParsedStatement:
        if filename.lower().endswith(".pdf"):
            return self._parse_pdf(filename, content)
        headers, rows = read_csv_rows(content)
        hdr_lower = {h.lower(): h for h in headers}
        is_bank = "transaction amount" in hdr_lower and "transaction type" in hdr_lower

        stmt = ParsedStatement(
            parser_name="capital_one_bank_csv" if is_bank else "capital_one_credit_csv",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint="checking" if is_bank else "credit",
        )

        latest_date = None
        latest_balance = None

        if is_bank:
            for row in rows:
                dt = parse_date_flexible(row.get(hdr_lower["transaction date"]))
                raw_desc = row.get(hdr_lower["transaction description"], "").strip()
                raw_amt = parse_decimal(row.get(hdr_lower["transaction amount"]))
                tx_type = row.get(hdr_lower["transaction type"], "").strip().lower()
                if not dt or raw_amt is None or not raw_desc:
                    continue
                amt = -abs(raw_amt) if "debit" in tx_type else abs(raw_amt)
                bal = parse_decimal(row.get(hdr_lower.get("balance", "")))
                if bal is not None and (latest_date is None or dt >= latest_date):
                    latest_date = dt
                    latest_balance = bal
                acct_num = row.get(hdr_lower.get("account number", ""), "")
                mask = acct_num[-4:] if len(acct_num) >= 4 else None
                if mask:
                    stmt.account_mask = stmt.account_mask or mask
                stmt.transactions.append(
                    ParsedTransaction(
                        posted_date=dt,
                        amount=amt,
                        raw_description=raw_desc,
                        merchant_name=clean_merchant_name(raw_desc),
                        currency="USD",
                        running_balance=bal,
                        account_mask=mask,
                    )
                )
        else:
            date_col = hdr_lower.get("posted date") or hdr_lower.get("transaction date")
            desc_col = hdr_lower.get("description")
            debit_col = hdr_lower.get("debit")
            credit_col = hdr_lower.get("credit")
            card_col = hdr_lower.get("card no.")
            cat_col = hdr_lower.get("category")

            for row in rows:
                dt = parse_date_flexible(row.get(date_col or ""))
                raw_desc = (row.get(desc_col or "") or "").strip()
                debit = parse_decimal(row.get(debit_col or ""))
                credit = parse_decimal(row.get(credit_col or ""))
                if not dt or not raw_desc or (debit is None and credit is None):
                    continue
                amt = -abs(debit) if debit is not None and debit != 0 else abs(credit or 0)
                mask = None
                if card_col and row.get(card_col):
                    m = re.search(r"(\d{4})$", row[card_col].strip())
                    if m:
                        mask = m.group(1)
                        stmt.account_mask = stmt.account_mask or mask

                stmt.transactions.append(
                    ParsedTransaction(
                        posted_date=dt,
                        amount=amt,
                        raw_description=raw_desc,
                        merchant_name=clean_merchant_name(raw_desc),
                        currency="USD",
                        suggested_category=row.get(cat_col) if cat_col else None,
                        account_mask=mask,
                    )
                )

        if latest_balance is not None:
            stmt.ending_balance = latest_balance
            stmt.balance_date = latest_date
        return stmt
