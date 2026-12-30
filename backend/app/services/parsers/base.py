from __future__ import annotations

import csv
import hashlib
import io
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from dateutil import parser as date_parser


@dataclass
class ParsedTransaction:
    posted_date: date
    amount: Decimal  # Negative = outflow/spend, Positive = inflow/income/refund
    raw_description: str
    merchant_name: str
    currency: str = "USD"
    suggested_category: str | None = None
    running_balance: Decimal | None = None
    is_pending: bool = False
    account_mask: str | None = None
    external_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedHolding:
    symbol: str
    description: str
    current_value: Decimal
    quantity: Decimal | None = None
    last_price: Decimal | None = None
    cost_basis: Decimal | None = None
    total_gain_loss: Decimal | None = None
    total_gain_loss_pct: Decimal | None = None
    asset_class: str = "Equity / ETF"
    currency: str = "USD"
    account_mask: str | None = None
    account_name: str | None = None


@dataclass
class ParsedAccountSummary:
    account_mask: str
    account_name: str
    account_type_hint: str = "investment"
    ending_balance: Decimal | None = None
    currency: str = "USD"


@dataclass
class ParsedStatement:
    parser_name: str
    institution_preset: str
    institution_name: str
    currency: str
    account_type_hint: str = "checking"
    account_mask: str | None = None
    transactions: list[ParsedTransaction] = field(default_factory=list)
    holdings: list[ParsedHolding] = field(default_factory=list)
    account_summaries: list[ParsedAccountSummary] = field(default_factory=list)
    ending_balance: Decimal | None = None
    balance_date: date | None = None
    warnings: list[str] = field(default_factory=list)


def parse_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text in ("-", "--", "—", "–", "N/A", "n/a", "None"):
        return None

    # Normalize Unicode minus (−) and leading figure/en dashes to ASCII minus
    text = text.replace("\u2212", "-").replace("\u2012", "-").replace("\u00a0", " ")
    text = re.sub(r"^\u2013(?=\s*[$₹€£¥₩₱\d])", "-", text)

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()
    if re.search(r"(?i)(?:^|\s)dr\.?$", text):
        negative = True
        text = re.sub(r"(?i)\s*dr\.?$", "", text).strip()
    elif re.search(r"(?i)(?:^|\s)cr\.?$", text):
        text = re.sub(r"(?i)\s*cr\.?$", "", text).strip()

    # Strip global currency prefixes/codes and symbols
    text = re.sub(r"(?i)(?:ca\$|us\$|au\$|nz\$|hk\$|mx\$|s\$|a\$|r\$|rs\.|د\.إ)", "", text)
    text = re.sub(
        r"(?i)\b(?:rs|inr|usd|eur|gbp|cad|aud|jpy|sgd|aed|chf|mxn|nzd|hkd|cny|sek|nok|brl|zar|krw|php)\b",
        "",
        text,
    )
    for sym in ("$", "₹", "€", "£", "¥", "₩", "₱", " "):
        text = text.replace(sym, "")
    if not text:
        return None

    # Handle European decimal-comma format (e.g. "1.234,56" or "-45,90") without affecting US/Indian grouping
    if re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})*,\d{1,2}", text) or re.fullmatch(r"[+-]?\d+,\d{1,2}", text):
        text = text.replace(".", "").replace(",", ".")
    else:
        text = text.replace(",", "")

    try:
        dec = Decimal(text)
    except InvalidOperation:
        return None
    if negative and dec > 0:
        dec = -dec
    return dec.quantize(Decimal("0.01"))


def parse_date_flexible(value: Any, dayfirst: bool = False) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    # Strip trailing time/timezone noise where obvious
    formats = [
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%m/%d/%y",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d-%b-%Y",
        "%d %b %Y",
        "%d %B %Y",
        "%b %d, %Y",
        "%B %d, %Y",
        "%b %d %Y",
        "%B %d %Y",
    ]
    if dayfirst:
        formats = [
            "%d/%m/%Y",
            "%d-%m-%Y",
            "%d-%b-%Y",
            "%d %b %Y",
            "%d %B %Y",
            "%d/%m/%y",
            "%Y-%m-%d",
            "%m/%d/%Y",
        ]
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    try:
        return date_parser.parse(text, dayfirst=dayfirst).date()
    except Exception:
        return None


_BALANCE_SUMMARY_DESC_RE = re.compile(
    r"^\s*(?:(?:beginning|starting|opening|previous|prior|ending|closing|new)[\s_\-]*balance|balance[\s_\-]*(?:forward|brought[\s_\-]*forward|carried[\s_\-]*forward))\b",
    re.IGNORECASE,
)


def is_balance_summary_description(desc: str | None) -> bool:
    """Return True for statement summary rows (Beginning/Ending/Opening/Closing Balance, with or without spaces)."""
    return bool(_BALANCE_SUMMARY_DESC_RE.match(desc or ""))


def is_ending_balance_description(desc: str | None) -> bool:
    """Return True specifically for Ending/Closing/New Balance summary rows (with or without spaces)."""
    text = (desc or "").strip().lower()
    return bool(re.match(r"^(?:ending|closing|new)[\s_\-]*balance\b", text))


def clean_merchant_name(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return "Unknown Merchant"

    # Indian UPI / IMPS / NEFT pattern cleanup (e.g. UPI/DR/123456/SWIGGY/HDFC)
    if re.match(r"(?i)^(UPI|IMPS|NEFT|RTGS)[/\-]", text):
        parts = [p.strip() for p in re.split(r"[/\-]", text) if p.strip()]
        # Pick the first meaningful alphabetic token after prefix/DR/CR/numeric ref
        for part in parts[1:]:
            if part.upper() in {"DR", "CR", "P2A", "P2P", "P2M", "MOB", "IB", "IN"}:
                continue
            if re.fullmatch(r"\d{4,}", part):
                continue
            return part.title()[:120]

    # Common US card prefixes
    cleaned = re.sub(
        r"(?i)^(TST\*\s*|SQ\s*\*\s*|SP\s+|POS\s+(DEBIT|PURCHASE)\s+|ACH\s+(DEBIT|CREDIT)\s+|DIRECT\s+DEP\s+)",
        "",
        text,
    )
    # Remove trailing store numbers, card masks, long reference IDs
    cleaned = re.sub(r"\s+#\d+\b.*$", "", cleaned)
    cleaned = re.sub(r"\s+\*\w{4,}\b", "", cleaned)
    cleaned = re.sub(r"\s+\d{6,}\b", "", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" -*")
    if not cleaned:
        cleaned = text
    # Convert ALL CAPS descriptions to readable title case
    if cleaned.isupper() and len(cleaned) > 4:
        cleaned = cleaned.title()
    return cleaned[:150]


def decode_text_bytes(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


_HEADER_KEYWORDS = (
    "date",
    "description",
    "amount",
    "debit",
    "credit",
    "particulars",
    "narration",
    "details",
    "withdrawal",
    "deposit",
    "balance",
    "merchant",
    "payee",
    "memo",
    "action",
    "symbol",
)


def read_csv_rows(content: bytes) -> tuple[list[str], list[dict[str, str]]]:
    text = decode_text_bytes(content)
    lines = text.splitlines()
    delimiter = ","
    # Detect header row & delimiter (supports comma, semicolon, tab)
    start_idx = 0
    for idx, line in enumerate(lines[:25]):
        low = line.lower()
        for cand in (",", ";", "\t"):
            if line.count(cand) >= 2 and any(kw in low for kw in _HEADER_KEYWORDS):
                start_idx = idx
                delimiter = cand
                break
        else:
            continue
        break
    else:
        for line in lines[:10]:
            if line.count(";") >= 2 and line.count(",") < 2:
                delimiter = ";"
                break
            if line.count("\t") >= 2 and line.count(",") < 2:
                delimiter = "\t"
                break

    trimmed = "\n".join(lines[start_idx:])
    reader = csv.DictReader(io.StringIO(trimmed), delimiter=delimiter)
    headers = [h.strip() for h in (reader.fieldnames or []) if h is not None and h.strip()]
    rows: list[dict[str, str]] = []
    for raw_row in reader:
        if not raw_row:
            continue
        cleaned_row = {
            (k.strip() if k else ""): (v.strip() if isinstance(v, str) else "")
            for k, v in raw_row.items()
            if k is not None and k.strip()
        }
        if any(cleaned_row.values()):
            rows.append(cleaned_row)
    return headers, rows


def _excel_cell_to_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return str(val).strip()


def read_excel_rows(content: bytes) -> tuple[list[str], list[dict[str, str]]]:
    """Read any .xlsx/.xlsm spreadsheet into (headers, dict_rows) by auto-finding the header row."""
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    try:
        sheet = wb.active
        all_rows = [list(r) for r in sheet.iter_rows(values_only=True)]
    finally:
        wb.close()

    if not all_rows:
        return [], []

    header_idx: int | None = None
    fallback_idx: int | None = None
    for idx, raw_row in enumerate(all_rows[:40]):
        cells = [_excel_cell_to_str(c) for c in raw_row]
        non_empty = [c for c in cells if c]
        if len(non_empty) < 2:
            continue
        joined = " ".join(non_empty).lower()
        kw_hits = sum(1 for kw in _HEADER_KEYWORDS if kw in joined)
        if kw_hits >= 2:
            header_idx = idx
            break
        if fallback_idx is None and len(non_empty) >= 3 and not any(parse_decimal(c) is not None for c in non_empty[:2]):
            fallback_idx = idx

    if header_idx is None:
        header_idx = fallback_idx if fallback_idx is not None else 0

    raw_headers = [_excel_cell_to_str(c) for c in all_rows[header_idx]]
    # Ensure unique non-empty column names
    headers: list[str] = []
    col_indices: list[tuple[int, str]] = []
    seen: dict[str, int] = {}
    for col_i, h in enumerate(raw_headers):
        if not h:
            continue
        key = h
        if key in seen:
            seen[key] += 1
            key = f"{h} ({seen[key]})"
        else:
            seen[key] = 1
        headers.append(key)
        col_indices.append((col_i, key))

    rows: list[dict[str, str]] = []
    for raw_row in all_rows[header_idx + 1 :]:
        item: dict[str, str] = {}
        has_val = False
        for col_i, key in col_indices:
            val = _excel_cell_to_str(raw_row[col_i]) if col_i < len(raw_row) else ""
            if val:
                has_val = True
            item[key] = val
        if has_val:
            rows.append(item)

    return headers, rows


def read_tabular_rows(filename: str, content: bytes) -> tuple[list[str], list[dict[str, str]]]:
    lower = (filename or "").lower()
    if lower.endswith((".xlsx", ".xlsm")):
        return read_excel_rows(content)
    return read_csv_rows(content)


def compute_import_hash(
    account_id: str,
    tx: ParsedTransaction,
    occurrence_index: int = 0,
) -> str:
    """Deterministic hash preventing duplicate imports across overlapping statements."""
    if tx.external_id:
        key = f"ext|{account_id}|{tx.external_id}"
    else:
        norm_desc = re.sub(r"\s+", " ", tx.raw_description.strip().lower())
        key = (
            f"row|{account_id}|{tx.posted_date.isoformat()}|"
            f"{tx.amount:.2f}|{tx.currency.upper()}|{norm_desc}|{occurrence_index}"
        )
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class BaseStatementParser(ABC):
    name: str = "base"
    institution_preset: str = "custom"
    institution_name: str = "Custom"
    default_currency: str = "USD"

    @abstractmethod
    def can_parse(self, filename: str, content: bytes, headers: list[str] | None = None) -> float:
        """Return confidence score in [0.0, 1.0]."""

    @abstractmethod
    def parse(self, filename: str, content: bytes) -> ParsedStatement:
        """Parse raw bytes into a normalized ParsedStatement."""
