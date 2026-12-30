from __future__ import annotations

import io
import re
from datetime import date
from decimal import Decimal

import pdfplumber

from app.services.parsers.base import (
    ParsedTransaction,
    clean_merchant_name,
    is_balance_summary_description,
    parse_date_flexible,
    parse_decimal,
)

_PERIOD_END_PATTERNS = [
    r"(?i)(?:statement|closing|billing)\s+(?:closing\s+)?date[:\s]+([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2})",
    r"(?i)(?:statement|billing)\s+period[:\s]+.*?(?:to|through|-|–)\s*([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{1,2}/\d{1,2}/\d{2,4})",
    r"(?i)(?:opening/closing\s+date)[:\s]+.*?(?:[-–]|through|to)\s*(\d{1,2}/\d{1,2}/\d{2,4})",
    r"(?i)(?:as\s+of|period\s+ending)[:\s]+([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2})",
]

_MASK_PATTERNS = [
    r"(?i)(?:account|acct\.?|card|loan)\s*(?:number|no\.?|ending(?:\s+in)?|#)[:\s\-]*[X*•●\-\s]*(\d{4,})",
    r"(?i)(?:online\s+savings|savings|checking|deposit|brokerage)\s+(?:account|acct\.?)\s*(?:#|no\.?|number|ending(?:\s+in)?)?[:\s\-]*[X*•●\-\s]*(\d{4,})",
    r"(?i)ending(?:\s+in)?[:\s]*[X*•●\-\s]*(\d{4,5})\b",
    r"(?i)(?:x{4,}|\*{4,}|•{2,}|●{2,})[\s\-]*(\d{4})\b",
]

_SKIP_DESC_SUBSTRINGS = (
    "opening balance",
    "beginning balance",
    "previous balance",
    "new balance",
    "ending balance",
    "statement balance",
    "closing balance",
    "minimum payment",
    "payment due date",
    "statement date",
    "closing date",
    "billing period",
    "total payments",
    "total credits",
    "total purchases",
    "total fees",
    "total interest",
    "total deposits",
    "total withdrawals",
    "page ",
    "balance forward",
    "subtotals",
)

_CREDIT_KEYWORDS = (
    "payment",
    "thank you",
    "credit",
    "refund",
    "return",
    "reversal",
    "cashback",
    "reward",
    "deposit",
    "direct dep",
    "interest paid",
    "dividend",
)

_DATED_LINE_RE = re.compile(
    r"^\s*(?P<date>\d{1,2}/\d{1,2}(?:/\d{2,4})?|[A-Za-z]{3}\s+\d{1,2}(?:,?\s+\d{4})?)\s+"
    r"(?:(?:\d{1,2}/\d{1,2}(?:/\d{2,4})?)\s+)?"
    r"(?P<desc>[A-Za-z0-9#.,/&'\-*() :]+?)\s+"
    r"(?P<amt>[-+(]?\$?\s*[\d,]+\.\d{2}\)?)"
    r"(?:\s+\$?(?P<bal>[\d,]+\.\d{2}))?\s*$"
)


def is_pdf_bytes(filename: str, content: bytes) -> bool:
    return filename.lower().endswith(".pdf") and bool(content) and content.lstrip().startswith(b"%PDF")


def extract_pdf_text(content: bytes, max_pages: int | None = None) -> str:
    """Safely extract text from PDF bytes using pdfplumber."""
    texts: list[str] = []
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        pages = pdf.pages[:max_pages] if max_pages else pdf.pages
        for page in pages:
            texts.append(page.extract_text() or "")
    return "\n".join(texts)


def safe_pdf_preview_text(filename: str, content: bytes, max_pages: int = 2) -> str:
    if not is_pdf_bytes(filename, content):
        return ""
    try:
        text = extract_pdf_text(content, max_pages=max_pages)
        return text if len(text.strip()) >= 20 else ""
    except Exception:
        return ""


def extract_statement_date(text: str, filename: str = "") -> date | None:
    for pat in _PERIOD_END_PATTERNS:
        m = re.search(pat, text)
        if m:
            dt = parse_date_flexible(m.group(1))
            if dt:
                return dt
    if filename:
        m = re.search(r"(20\d{2})[-_]?(\d{2})[-_]?(\d{2})", filename)
        if m:
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                pass
    return None


def infer_date_with_year(raw_date: str, ref_date: date | None) -> date | None:
    """Parse MM/DD/YYYY directly, or infer year for MM/DD using statement closing date."""
    s = raw_date.strip()
    if re.search(r"\d{2,4}$", s) and (s.count("/") == 2 or "," in s or len(s.split()) == 3):
        dt = parse_date_flexible(s)
        if dt:
            return dt

    anchor = ref_date or date.today()
    # Try MM/DD
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", s)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        year = anchor.year
        # Handle December transactions on a January statement
        if month > anchor.month + 1:
            year -= 1
        try:
            return date(year, month, day)
        except ValueError:
            return None

    # Try Mon DD (e.g. Dec 14)
    dt = parse_date_flexible(f"{s}, {anchor.year}")
    if dt:
        if dt.month > anchor.month + 1:
            try:
                return dt.replace(year=anchor.year - 1)
            except ValueError:
                return None
        return dt
    return None


def extract_account_mask(text: str, filename: str = "") -> str | None:
    for pat in _MASK_PATTERNS:
        m = re.search(pat, text)
        if m:
            digits = m.group(1)
            return digits[-4:]
    if filename:
        m = re.search(r"(?<!\d)(\d{4})(?!\d)", filename)
        if m and not m.group(1).startswith("20"):
            return m.group(1)
    return None


def extract_balance(text: str, patterns: list[str], *, allow_zero: bool = True) -> Decimal | None:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = parse_decimal(m.group(1))
            if val is not None and (allow_zero or val != 0):
                return val
    return None


def parse_dated_lines(
    text: str,
    ref_date: date | None,
    *,
    is_credit_card: bool = False,
    currency: str = "USD",
    account_mask: str | None = None,
    start_pattern: str | None = None,
    end_pattern: str | None = None,
    invert_positive_charges: bool = False,
) -> list[ParsedTransaction]:
    """Parse dated transaction lines from statement PDF text."""
    body = text
    if start_pattern:
        m = re.search(start_pattern, text, re.IGNORECASE | re.DOTALL)
        if m:
            body = text[m.start() :]
    if end_pattern:
        m = re.search(end_pattern, body, re.IGNORECASE | re.DOTALL)
        if m and m.start() > 20:
            body = body[: m.start()]

    txs: list[ParsedTransaction] = []
    for raw_line in body.splitlines():
        m = _DATED_LINE_RE.match(raw_line)
        if not m:
            continue
        desc = re.sub(r"\s{2,}", " ", m.group("desc")).strip(" -*")
        if len(desc) < 2:
            continue
        desc_low = desc.lower()
        if is_balance_summary_description(desc) or any(skip in desc_low for skip in _SKIP_DESC_SUBSTRINGS):
            continue

        dt = infer_date_with_year(m.group("date"), ref_date)
        amt = parse_decimal(m.group("amt"))
        if not dt or amt is None or amt == 0:
            continue

        bal = parse_decimal(m.group("bal")) if m.group("bal") else None
        if invert_positive_charges and amt > 0:
            # Credit card PDFs list purchases as positive and payments/credits as negative
            if not any(k in desc_low for k in _CREDIT_KEYWORDS):
                amt = -amt
        elif is_credit_card and amt > 0 and not any(k in desc_low for k in _CREDIT_KEYWORDS):
            amt = -amt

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
    return txs
