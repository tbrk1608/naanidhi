from __future__ import annotations

import io
import re
from datetime import date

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

_MORTGAGE_KEYWORDS = (
    "mortgage",
    "home lending",
    "outstanding principal",
    "unpaid principal",
    "principal balance",
    "escrow balance",
    "loan number",
)

_PRINCIPAL_PATTERNS = [
    r"(?i)outstanding\s+principal(?:\s+balance)?[^\d$]{0,40}\$?\s*([\d,]+\.\d{2})",
    r"(?i)unpaid\s+principal(?:\s+balance)?[^\d$]{0,40}\$?\s*([\d,]+\.\d{2})",
    r"(?i)current\s+principal(?:\s+balance)?[^\d$]{0,40}\$?\s*([\d,]+\.\d{2})",
    r"(?i)ending\s+principal(?:\s+balance)?[^\d$]{0,40}\$?\s*([\d,]+\.\d{2})",
    r"(?i)principal\s+balance[^\d$]{0,40}\$?\s*([\d,]+\.\d{2})",
    r"(?i)remaining\s+principal[^\d$]{0,40}\$?\s*([\d,]+\.\d{2})",
]

_STMT_DATE_PATTERNS = [
    r"(?i)statement\s+date[:\s]+([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2})",
    r"(?i)billing\s+date[:\s]+([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2})",
    r"(?i)as\s+of[:\s]+([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2})",
]


class ChaseParser(BaseStatementParser):
    """Parses Chase Checking/Savings CSV, Chase Credit Card CSV, and Chase Mortgage PDF statements."""

    name = "chase"
    institution_preset = "chase"
    institution_name = "Chase"
    default_currency = "USD"

    def can_parse(self, filename: str, content: bytes, headers: list[str] | None = None) -> float:
        lower = filename.lower()
        if lower.endswith(".csv"):
            hdrs = {h.lower() for h in (headers or [])}
            # Chase Checking signature
            if {"details", "posting date", "description", "amount", "type", "balance"}.issubset(hdrs):
                return 0.98
            # Chase Credit Card signature
            if {"transaction date", "post date", "description", "category", "type", "amount"}.issubset(hdrs):
                return 0.96
            if "chase" in lower and {"description", "amount"}.issubset(hdrs):
                return 0.85
            return 0.0

        if lower.endswith(".pdf"):
            if not content or not content.lstrip().startswith(b"%PDF"):
                return 0.0
            try:
                with pdfplumber.open(io.BytesIO(content)) as pdf:
                    if not pdf.pages:
                        return 0.0
                    first_text = "\n".join((p.extract_text() or "") for p in pdf.pages[:2]).lower()
                    has_chase = "chase" in first_text or "jpmorgan" in first_text or "chase" in lower
                    if has_chase and len(first_text.strip()) >= 20:
                        if any(kw in first_text for kw in _MORTGAGE_KEYWORDS) or "mortgage" in lower:
                            return 0.98
                        return 0.95
            except Exception:
                return 0.0
        return 0.0

    def _parse_general_pdf(self, filename: str, content: bytes, text: str) -> ParsedStatement:
        from app.services.parsers.pdf_utils import (
            extract_account_mask,
            extract_balance,
            extract_statement_date,
            parse_dated_lines,
        )

        low = text.lower()
        is_credit = any(
            k in low
            for k in (
                "new balance",
                "minimum payment due",
                "sapphire",
                "freedom",
                "credit access line",
                "account activity",
                "purchases",
            )
        ) and "checking summary" not in low and "savings summary" not in low

        acct_type = "credit" if is_credit else ("savings" if "savings summary" in low else "checking")
        stmt = ParsedStatement(
            parser_name="chase_credit_pdf" if is_credit else "chase_bank_pdf",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint=acct_type,
            account_mask=extract_account_mask(text, filename),
        )

        stmt_date = extract_statement_date(text, filename)
        if is_credit:
            bal = extract_balance(
                text,
                [
                    r"(?i)new\s+balance[^\d$]{0,30}\$?\s*([\d,]+\.\d{2})",
                    r"(?i)statement\s+balance[^\d$]{0,30}\$?\s*([\d,]+\.\d{2})",
                ],
            )
            stmt.ending_balance = abs(bal) if bal is not None else None
            stmt.transactions = parse_dated_lines(
                text,
                stmt_date,
                is_credit_card=True,
                account_mask=stmt.account_mask,
                start_pattern=r"ACCOUNT\s+ACTIVITY",
                end_pattern=r"(?:TOTAL\s+FEES\s+FOR|INTEREST\s+CHARGES|YEAR-TO-DATE\s+TOTALS)",
                invert_positive_charges=True,
            )
        else:
            bal = extract_balance(
                text,
                [
                    r"(?i)ending\s+balance[^\d$]{0,30}\$?\s*([\d,]+\.\d{2})",
                    r"(?i)closing\s+balance[^\d$]{0,30}\$?\s*([\d,]+\.\d{2})",
                ],
            )
            stmt.ending_balance = bal
            stmt.transactions = parse_dated_lines(
                text,
                stmt_date,
                is_credit_card=False,
                account_mask=stmt.account_mask,
                start_pattern=r"(?:TRANSACTION\s+DETAIL|CHECKING\s+SUMMARY|DEPOSITS\s+AND\s+ADDITIONS)",
                end_pattern=r"(?:DAILY\s+ENDING\s+BALANCE|THIS\s+PAGE\s+INTENTIONALLY\s+LEFT\s+BLANK)",
            )

        if stmt.ending_balance is not None:
            stmt.balance_date = stmt_date or max((t.posted_date for t in stmt.transactions), default=date.today())
        stmt.warnings.append("Parsed from Chase PDF. For highest accuracy on checking/cards, CSV or QFX is recommended when available.")
        return stmt

    def _parse_mortgage_pdf(self, filename: str, content: bytes) -> ParsedStatement:
        stmt = ParsedStatement(
            parser_name="chase_mortgage_pdf",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint="loan",
        )

        page_texts: list[str] = []
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages:
                page_texts.append(page.extract_text() or "")
        text = "\n".join(page_texts)

        # Loan / Account number last-4 mask
        acct_match = re.search(
            r"(?i)(?:loan|account)\s*(?:number|no\.?|#)[:\s]*[X*\-\s]*(\d{4,})",
            text,
        )
        if acct_match:
            stmt.account_mask = acct_match.group(1)[-4:]
        else:
            fname_mask = re.search(r"chase[_\-\s]*(\d{4})(?!\d)", filename, re.IGNORECASE)
            if fname_mask:
                stmt.account_mask = fname_mask.group(1)

        # Statement / As-of date
        stmt_date: date | None = None
        for pat in _STMT_DATE_PATTERNS:
            m = re.search(pat, text)
            if m:
                stmt_date = parse_date_flexible(m.group(1))
                if stmt_date:
                    break
        if stmt_date is None:
            fname_dt = re.search(r"(20\d{2})[-_]?(\d{2})[-_]?(\d{2})", filename)
            if fname_dt:
                try:
                    stmt_date = date(int(fname_dt.group(1)), int(fname_dt.group(2)), int(fname_dt.group(3)))
                except ValueError:
                    stmt_date = None

        # Outstanding principal balance (positive liability magnitude)
        for pat in _PRINCIPAL_PATTERNS:
            m = re.search(pat, text)
            if m:
                bal = parse_decimal(m.group(1))
                if bal is not None and bal > 0:
                    stmt.ending_balance = abs(bal)
                    break

        # Informational mortgage details for preview warnings
        escrow_m = re.search(r"(?i)escrow\s+balance[^\d$]{0,30}\$?\s*([\d,]+\.\d{2})", text)
        if escrow_m:
            stmt.warnings.append(f"Escrow balance: ${escrow_m.group(1)}")

        rate_m = re.search(r"(?i)interest\s+rate[:\s]+(\d{1,2}\.\d{1,3})\s*%", text)
        if rate_m:
            stmt.warnings.append(f"Interest rate: {rate_m.group(1)}%")

        due_m = re.search(
            r"(?i)(?:total\s+)?payment\s+(?:amount|due)[^\d$]{0,30}\$?\s*([\d,]+\.\d{2})",
            text,
        )
        if due_m:
            stmt.warnings.append(f"Monthly payment due: ${due_m.group(1)}")

        # Parse dated transaction activity lines: MM/DD/YYYY (or MM/DD/YY) Description $Amount
        # Focus on "Transaction Activity" section if present, else scan full text carefully
        activity_section = text
        act_match = re.search(r"(?is)transaction\s+activity(.*?)(?:important\s+messages|explanation\s+of\s+amount\s+due|past\s+payments\s+breakdown|$)", text)
        if act_match:
            activity_section = act_match.group(1)

        line_re = re.compile(
            r"^\s*(?P<date>\d{1,2}/\d{1,2}/\d{2,4})\s+(?P<desc>[A-Za-z0-9#.,/&'\-() ]+?)\s+(?P<amt>[-+(]?\$?\s*[\d,]+\.\d{2}\)?)\s*$"
        )
        skip_desc_words = ("due date", "statement date", "maturity date", "billing period", "payment due")
        latest_tx_date: date | None = None

        for raw_line in activity_section.splitlines():
            m = line_re.match(raw_line)
            if not m:
                continue
            desc = re.sub(r"\s{2,}", " ", m.group("desc")).strip()
            if not desc or any(w in desc.lower() for w in skip_desc_words):
                continue
            dt = parse_date_flexible(m.group("date"))
            amt = parse_decimal(m.group("amt"))
            if not dt or amt is None or amt == 0:
                continue

            # For a mortgage loan ledger: payments received reduce loan balance (positive inflow)
            # while escrow disbursements/fees/interest charges are outflows (negative)
            desc_low = desc.lower()
            if any(k in desc_low for k in ("payment", "credit", "refund", "reversal")) and amt < 0:
                amt = abs(amt)
            elif any(k in desc_low for k in ("disbursement", "insurance", "property tax", "tax disbursement", "fee", "late charge")) and amt > 0:
                amt = -abs(amt)

            if latest_tx_date is None or dt > latest_tx_date:
                latest_tx_date = dt

            stmt.transactions.append(
                ParsedTransaction(
                    posted_date=dt,
                    amount=amt,
                    raw_description=desc,
                    merchant_name=clean_merchant_name(desc),
                    currency="USD",
                    suggested_category="Rent & Housing" if "payment" in desc_low else None,
                    account_mask=stmt.account_mask,
                )
            )

        if stmt.ending_balance is not None:
            stmt.balance_date = stmt_date or latest_tx_date or date.today()
        if stmt.ending_balance is not None and not stmt.transactions:
            stmt.warnings.insert(
                0,
                "Extracted Chase Mortgage principal balance as a loan snapshot (0 dated transaction rows found in PDF).",
            )
        return stmt

    def parse(self, filename: str, content: bytes) -> ParsedStatement:
        if filename.lower().endswith(".pdf"):
            page_texts: list[str] = []
            with pdfplumber.open(io.BytesIO(content)) as pdf:
                for page in pdf.pages:
                    page_texts.append(page.extract_text() or "")
            text = "\n".join(page_texts)
            low = text.lower()
            if any(kw in low for kw in _MORTGAGE_KEYWORDS) or "mortgage" in filename.lower():
                return self._parse_mortgage_pdf(filename, content)
            return self._parse_general_pdf(filename, content, text)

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
