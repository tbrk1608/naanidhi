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
class ParsedStatement:
    parser_name: str
    institution_preset: str
    institution_name: str
    currency: str
    account_type_hint: str = "checking"
    account_mask: str | None = None
    transactions: list[ParsedTransaction] = field(default_factory=list)
    holdings: list[ParsedHolding] = field(default_factory=list)
    ending_balance: Decimal | None = None
    balance_date: date | None = None
    warnings: list[str] = field(default_factory=list)


def parse_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text in ("-", "--", "N/A", "n/a", "None"):
        return None

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()
    if text.upper().endswith("DR"):
        negative = True
        text = text[:-2].strip()
    elif text.upper().endswith("CR"):
        text = text[:-2].strip()

    # Strip currency symbols ($, ₹, Rs., INR, USD) and commas (handles US & Indian grouping)
    text = re.sub(r"(?i)(rs\.?|inr|usd)", "", text)
    text = text.replace("$", "").replace("₹", "").replace(",", "").replace(" ", "")
    if not text:
        return None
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


def read_csv_rows(content: bytes) -> tuple[list[str], list[dict[str, str]]]:
    text = decode_text_bytes(content)
    lines = text.splitlines()
    # Skip leading blank or metadata lines until we find a header row with at least 2 commas
    start_idx = 0
    for idx, line in enumerate(lines[:25]):
        if line.count(",") >= 2 and any(
            kw in line.lower()
            for kw in ("date", "description", "amount", "debit", "credit", "particulars", "action", "symbol")
        ):
            start_idx = idx
            break
    trimmed = "\n".join(lines[start_idx:])
    reader = csv.DictReader(io.StringIO(trimmed))
    headers = [h.strip() for h in (reader.fieldnames or []) if h is not None]
    rows: list[dict[str, str]] = []
    for raw_row in reader:
        if not raw_row:
            continue
        cleaned_row = {
            (k.strip() if k else ""): (v.strip() if isinstance(v, str) else "")
            for k, v in raw_row.items()
            if k is not None
        }
        if any(cleaned_row.values()):
            rows.append(cleaned_row)
    return headers, rows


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
