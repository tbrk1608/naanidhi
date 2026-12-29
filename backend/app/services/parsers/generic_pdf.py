from __future__ import annotations

import io
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pdfplumber

from app.services.parsers.base import (
    BaseStatementParser,
    ParsedStatement,
    ParsedTransaction,
    clean_merchant_name,
    parse_date_flexible,
    parse_decimal,
)
from app.services.parsers.pdf_utils import (
    _CREDIT_KEYWORDS,
    _SKIP_DESC_SUBSTRINGS,
    extract_account_mask,
    extract_balance,
    extract_pdf_text,
    extract_statement_date,
    infer_date_with_year,
    is_pdf_bytes,
    parse_dated_lines,
)

_GENERIC_BALANCE_PATTERNS = [
    r"(?i)(?:ending|closing|new|statement|current|unpaid\s+principal|principal|total|available)\s+balance[:\s]+([-+(]?(?:[$₹€£¥]|rs\.?|usd|inr|eur|gbp|cad|aud|aed|sgd)?\s*[\d,]+\.\d{2}\)?)",
    r"(?i)balance\s+(?:as\s+of|on)\s+[^\n:]{3,28}[:\s]+([-+(]?(?:[$₹€£¥]|rs\.?|usd|inr|eur|gbp|cad|aud|aed|sgd)?\s*[\d,]+\.\d{2}\)?)",
]

# Broad multi-format dated line regex covering US (MM/DD/YYYY, MM/DD, Mon DD), ISO (YYYY-MM-DD),
# and International (DD/MM/YYYY, DD-Mon-YYYY, DD Mon YYYY) statements with global currency symbols
_UNIVERSAL_DATED_LINE_RE = re.compile(
    r"^\s*(?P<date>\d{4}-\d{2}-\d{2}|\d{1,2}[-/]\d{1,2}(?:[-/]\d{2,4})?|\d{1,2}[-\s][A-Za-z]{3}[-\s]\d{2,4}|[A-Za-z]{3}\s+\d{1,2}(?:,?\s+\d{4})?)\s+"
    r"(?:(?:\d{4}-\d{2}-\d{2}|\d{1,2}[-/]\d{1,2}(?:[-/]\d{2,4})?|\d{1,2}[-\s][A-Za-z]{3}[-\s]\d{2,4})\s+)?"
    r"(?P<desc>[A-Za-z0-9#.,/&'\-*() :_@]+?)\s+"
    r"(?P<amt>[-+(]?(?:[$₹€£¥]|Rs\.?)?\s*[\d,]+\.\d{2}\)?(?:\s*(?:DR|CR))?)"
    r"(?:\s+(?:[$₹€£¥]|Rs\.?)?(?P<bal>[-+]?[\d,]+\.\d{2}(?:\s*(?:DR|CR))?))?\s*$",
    re.IGNORECASE,
)


def _detect_pdf_currency(text: str) -> str:
    sample = text[:5000]
    if "₹" in sample or re.search(r"\b(?:INR|Rs\.?)\b", sample, re.IGNORECASE):
        return "INR"
    if "€" in sample or re.search(r"\bEUR\b", sample):
        return "EUR"
    if "£" in sample or re.search(r"\bGBP\b", sample):
        return "GBP"
    if re.search(r"\b(?:CAD|C\$|CA\$)\b", sample):
        return "CAD"
    if re.search(r"\b(?:AUD|A\$|AU\$)\b", sample):
        return "AUD"
    if re.search(r"\b(?:AED|د\.إ)\b", sample):
        return "AED"
    if re.search(r"\b(?:SGD|S\$)\b", sample):
        return "SGD"
    if re.search(r"\bCHF\b", sample):
        return "CHF"
    if "¥" in sample or re.search(r"\bJPY\b", sample):
        return "JPY"
    return "USD"


def _detect_pdf_account_type(text: str) -> str:
    low = text[:5000].lower()
    if any(k in low for k in ("credit card", "minimum payment", "credit limit", "cash advance", "revolving credit")):
        return "credit"
    if any(k in low for k in ("mortgage", "unpaid principal", "loan statement", "escrow balance", "principal balance")):
        return "loan"
    if any(k in low for k in ("savings account", "savings statement", "high yield savings", "apy earned")):
        return "savings"
    return "checking"


def _parse_date_with_hint(raw: str, ref_date: date | None, dayfirst: bool) -> date | None:
    s = (raw or "").strip()
    if not s:
        return None
    if dayfirst:
        dt = parse_date_flexible(s, dayfirst=True)
        if dt:
            return dt
    return infer_date_with_year(s, ref_date) or parse_date_flexible(s, dayfirst=dayfirst)


def _extract_table_transactions(
    content: bytes,
    ref_date: date | None,
    *,
    currency: str,
    account_mask: str | None,
    is_credit: bool,
    dayfirst: bool,
) -> tuple[list[ParsedTransaction], Decimal | None, date | None]:
    txs: list[ParsedTransaction] = []
    latest_bal: Decimal | None = None
    latest_bal_date: date | None = None

    with pdfplumber.open(io.BytesIO(content)) as pdf:
        for page in pdf.pages:
            tables = page.extract_tables() or []
            for table in tables:
                if not table or len(table) < 2:
                    continue

                header_idx: int | None = None
                col_map: dict[str, int] = {}

                for r_i, row in enumerate(table[:5]):
                    cells = [re.sub(r"\s+", " ", (c or "").strip()).lower() for c in row]
                    date_i = next((i for i, c in enumerate(cells) if "date" in c), None)
                    desc_i = next(
                        (
                            i
                            for i, c in enumerate(cells)
                            if any(
                                k in c
                                for k in (
                                    "description",
                                    "particular",
                                    "narration",
                                    "detail",
                                    "merchant",
                                    "payee",
                                    "transaction",
                                    "activity",
                                    "memo",
                                )
                            )
                            and i != date_i
                        ),
                        None,
                    )
                    debit_i = next(
                        (
                            i
                            for i, c in enumerate(cells)
                            if i not in (date_i, desc_i)
                            and (
                                any(k in c for k in ("debit", "withdrawal", "outflow", "charge", "paid out", "money out"))
                                or bool(re.search(r"\bdr\.?\b", c))
                            )
                            and "credit" not in c
                        ),
                        None,
                    )
                    credit_i = next(
                        (
                            i
                            for i, c in enumerate(cells)
                            if i not in (date_i, desc_i, debit_i)
                            and (
                                any(k in c for k in ("credit", "deposit", "inflow", "payment", "paid in", "money in"))
                                or bool(re.search(r"\bcr\.?\b", c))
                            )
                            and "debit" not in c
                        ),
                        None,
                    )
                    amt_i = next(
                        (
                            i
                            for i, c in enumerate(cells)
                            if i not in (date_i, desc_i, debit_i, credit_i)
                            and any(k in c for k in ("amount", "value"))
                        ),
                        None,
                    )
                    bal_i = next(
                        (i for i, c in enumerate(cells) if "balance" in c or c == "bal"),
                        None,
                    )

                    if date_i is not None and (amt_i is not None or debit_i is not None or credit_i is not None):
                        header_idx = r_i
                        col_map = {
                            "date": date_i,
                            "desc": desc_i if desc_i is not None else (date_i + 1 if date_i + 1 < len(cells) else date_i),
                        }
                        if amt_i is not None:
                            col_map["amt"] = amt_i
                        if debit_i is not None:
                            col_map["debit"] = debit_i
                        if credit_i is not None:
                            col_map["credit"] = credit_i
                        if bal_i is not None:
                            col_map["bal"] = bal_i
                        break

                if header_idx is None:
                    continue

                for row in table[header_idx + 1 :]:
                    if not row:
                        continue
                    def _cell(key: str) -> str:
                        idx = col_map.get(key)
                        if idx is None or idx >= len(row) or row[idx] is None:
                            return ""
                        return re.sub(r"\s+", " ", str(row[idx])).strip()

                    dt = _parse_date_with_hint(_cell("date"), ref_date, dayfirst=dayfirst)
                    desc = _cell("desc")
                    if not dt or len(desc) < 2:
                        continue
                    desc_low = desc.lower()
                    if any(skip in desc_low for skip in _SKIP_DESC_SUBSTRINGS):
                        continue

                    amt: Decimal | None = None
                    if "debit" in col_map or "credit" in col_map:
                        d_val = parse_decimal(_cell("debit")) if "debit" in col_map else None
                        c_val = parse_decimal(_cell("credit")) if "credit" in col_map else None
                        if d_val is not None and d_val != 0:
                            amt = -abs(d_val)
                        elif c_val is not None and c_val != 0:
                            amt = abs(c_val)
                    if amt is None and "amt" in col_map:
                        amt = parse_decimal(_cell("amt"))
                        if amt is not None and is_credit and amt > 0 and not any(k in desc_low for k in _CREDIT_KEYWORDS):
                            amt = -amt

                    if amt is None or amt == 0:
                        continue

                    bal = parse_decimal(_cell("bal")) if "bal" in col_map else None
                    if bal is not None and (latest_bal_date is None or dt >= latest_bal_date):
                        latest_bal = bal
                        latest_bal_date = dt

                    txs.append(
                        ParsedTransaction(
                            posted_date=dt,
                            amount=amt,
                            raw_description=desc,
                            merchant_name=clean_merchant_name(desc),
                            currency=currency,
                            running_balance=bal,
                            account_mask=account_mask,
                        )
                    )

    return txs, latest_bal, latest_bal_date


def _extract_universal_lines(
    text: str,
    ref_date: date | None,
    *,
    currency: str,
    account_mask: str | None,
    is_credit: bool,
    dayfirst: bool,
) -> tuple[list[ParsedTransaction], Decimal | None, date | None]:
    txs: list[ParsedTransaction] = []
    latest_bal: Decimal | None = None
    latest_bal_date: date | None = None

    for raw_line in text.splitlines():
        m = _UNIVERSAL_DATED_LINE_RE.match(raw_line)
        if not m:
            continue
        desc = re.sub(r"\s{2,}", " ", m.group("desc")).strip(" -*")
        if len(desc) < 2:
            continue
        desc_low = desc.lower()
        if any(skip in desc_low for skip in _SKIP_DESC_SUBSTRINGS):
            continue

        dt = _parse_date_with_hint(m.group("date"), ref_date, dayfirst=dayfirst)
        amt = parse_decimal(m.group("amt"))
        if not dt or amt is None or amt == 0:
            continue

        bal = parse_decimal(m.group("bal")) if m.group("bal") else None
        if is_credit and amt > 0 and not any(k in desc_low for k in _CREDIT_KEYWORDS):
            amt = -amt

        if bal is not None and (latest_bal_date is None or dt >= latest_bal_date):
            latest_bal = bal
            latest_bal_date = dt

        txs.append(
            ParsedTransaction(
                posted_date=dt,
                amount=amt,
                raw_description=desc,
                merchant_name=clean_merchant_name(desc),
                currency=currency,
                running_balance=bal,
                account_mask=account_mask,
            )
        )

    return txs, latest_bal, latest_bal_date


class GenericPdfParser(BaseStatementParser):
    """Universal text-based PDF parser for any bank, credit card, or loan statement."""

    name = "generic_pdf"
    institution_preset = "custom"
    institution_name = "Generic PDF Statement"
    default_currency = "USD"

    def can_parse(self, filename: str, content: bytes, headers: list[str] | None = None) -> float:
        return 0.5 if is_pdf_bytes(filename, content) else 0.0

    def parse(self, filename: str, content: bytes) -> ParsedStatement:
        text = extract_pdf_text(content)
        currency = _detect_pdf_currency(text)
        account_type = _detect_pdf_account_type(text)
        is_credit = account_type == "credit"
        dayfirst = currency in {"INR", "EUR", "GBP", "AUD", "NZD", "SGD", "AED", "ZAR"}
        stmt_date = extract_statement_date(text, filename)
        mask = extract_account_mask(text, filename)

        stem = Path(filename).stem
        clean_stem = re.sub(r"[\-_]+", " ", stem).strip()
        inst_name = f"{clean_stem[:40]} (PDF)" if clean_stem and not clean_stem.isdigit() else "Generic PDF Statement"

        stmt = ParsedStatement(
            parser_name=self.name,
            institution_preset=self.institution_preset,
            institution_name=inst_name,
            currency=currency,
            account_type_hint=account_type,
            account_mask=mask,
        )

        # Pass 1: structured PDF tables
        txs, table_bal, table_bal_date = _extract_table_transactions(
            content,
            stmt_date,
            currency=currency,
            account_mask=mask,
            is_credit=is_credit,
            dayfirst=dayfirst,
        )

        # Pass 2: universal dated lines fallback
        if not txs:
            txs, table_bal, table_bal_date = _extract_universal_lines(
                text,
                stmt_date,
                currency=currency,
                account_mask=mask,
                is_credit=is_credit,
                dayfirst=dayfirst,
            )

        # Pass 3: existing US dated lines helper as last fallback
        if not txs:
            txs = parse_dated_lines(
                text,
                stmt_date,
                is_credit_card=is_credit,
                currency=currency,
                account_mask=mask,
            )

        stmt.transactions = txs

        ending_bal = extract_balance(text, _GENERIC_BALANCE_PATTERNS, allow_zero=False)
        if ending_bal is None:
            ending_bal = table_bal
        if ending_bal is not None:
            stmt.ending_balance = abs(ending_bal) if account_type in ("credit", "loan") else ending_bal
            stmt.balance_date = stmt_date or table_bal_date or (txs[-1].posted_date if txs else None)

        stmt.warnings.append(
            f"Parsed with Universal Generic PDF parser ({currency}). Verify transaction signs, currency, and balance before committing."
        )
        return stmt
