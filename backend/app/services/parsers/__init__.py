from __future__ import annotations

import io
from typing import Any

from app.services.parsers.amex import AmexParser
from app.services.parsers.base import BaseStatementParser, ParsedStatement, read_csv_rows
from app.services.parsers.capital_one import CapitalOneParser
from app.services.parsers.chase import ChaseParser
from app.services.parsers.custom_csv import parse_with_custom_mapping
from app.services.parsers.discover import DiscoverParser
from app.services.parsers.fidelity import FidelityParser
from app.services.parsers.idfc_first import IdfcFirstParser
from app.services.parsers.marcus import MarcusParser
from app.services.parsers.ofx_parser import OfxQfxParser
from app.services.parsers.wealthfront import WealthfrontParser

PARSERS: list[BaseStatementParser] = [
    OfxQfxParser(),
    ChaseParser(),
    AmexParser(),
    CapitalOneParser(),
    DiscoverParser(),
    FidelityParser(),
    IdfcFirstParser(),
    MarcusParser(),
    WealthfrontParser(),
]

PARSER_BY_PRESET: dict[str, BaseStatementParser] = {
    p.institution_preset: p for p in PARSERS if p.institution_preset != "custom"
}


def inspect_csv_headers(filename: str, content: bytes) -> list[str]:
    if not filename.lower().endswith(".csv"):
        return []
    try:
        headers, _ = read_csv_rows(content)
        return headers
    except Exception:
        return []


def _diagnose_pdf_failure(filename: str, content: bytes) -> str:
    """Inspect a PDF that could not be auto-parsed and return a specific, actionable error message."""
    if not content or not content.lstrip().startswith(b"%PDF"):
        return f"'{filename}' is not a valid PDF file (missing PDF header)."

    try:
        import pdfplumber

        with pdfplumber.open(io.BytesIO(content)) as pdf:
            if not pdf.pages:
                return f"'{filename}' contains 0 pages."
            sample_text = "\n".join((p.extract_text() or "") for p in pdf.pages[:2]).strip()
    except Exception as exc:
        err_low = str(exc).lower()
        if "password" in err_low or "encrypt" in err_low:
            return (
                f"'{filename}' is password-protected. Please remove the PDF password "
                "(Print -> Save as PDF) or download CSV / Excel (.xlsx) / OFX instead."
            )
        return f"Could not open PDF '{filename}': {exc}"

    if len(sample_text) < 20:
        return (
            f"'{filename}' has no readable text (it appears to be a scanned/image-only PDF). "
            "Please export CSV, Excel (.xlsx), or OFX/QFX from your bank instead."
        )

    low = sample_text.lower()
    csv_only_banks = [
        ("chase", "Chase Checking/Credit Card"),
        ("jpmorgan", "Chase Checking/Credit Card"),
        ("american express", "American Express"),
        ("capital one", "Capital One"),
        ("discover", "Discover"),
        ("fidelity", "Fidelity"),
    ]
    for kw, label in csv_only_banks:
        if kw in low:
            return (
                f"Detected a {label} PDF statement in '{filename}', but {label} PDFs are not supported "
                "(only Chase Mortgage PDFs are supported). "
                f"Please export your {label} transactions as CSV, Excel (.xlsx), or QFX/OFX instead."
            )

    return (
        f"Could not recognize the PDF statement layout in '{filename}'. "
        "Supported PDF statements are Chase Mortgage, Marcus, Wealthfront, and IDFC First Bank; "
        "for other banks please export as CSV, Excel (.xlsx), or OFX/QFX."
    )


def _validate_non_empty(filename: str, stmt: ParsedStatement) -> ParsedStatement:
    has_data = bool(stmt.transactions or stmt.holdings or stmt.ending_balance is not None)
    if not has_data:
        ext = filename.rsplit(".", 1)[-1].upper() if "." in filename else "file"
        raise ValueError(
            f"Import failed for '{filename}' ({stmt.parser_name}): 0 transactions, 0 holdings, "
            f"and no balance could be extracted from this {ext}. "
            "The file may be empty, password-protected, scanned/image-only, or use an unrecognized layout — "
            "try exporting CSV, Excel (.xlsx), or OFX/QFX instead."
        )
    return stmt


def detect_and_parse(
    filename: str,
    content: bytes,
    forced_preset: str | None = None,
    custom_mapping: dict[str, Any] | None = None,
) -> tuple[ParsedStatement, float, list[str]]:
    """Auto-detect institution format and parse raw statement bytes.

    Returns (ParsedStatement, confidence, csv_headers).
    """
    headers = inspect_csv_headers(filename, content)

    if custom_mapping:
        stmt = parse_with_custom_mapping(filename, content, custom_mapping)
        return _validate_non_empty(filename, stmt), 1.0, headers

    if forced_preset and forced_preset != "auto":
        if forced_preset == "ofx_qfx":
            stmt = OfxQfxParser().parse(filename, content)
            return _validate_non_empty(filename, stmt), 1.0, headers
        if forced_preset in PARSER_BY_PRESET:
            stmt = PARSER_BY_PRESET[forced_preset].parse(filename, content)
            return _validate_non_empty(filename, stmt), 1.0, headers

    best_parser: BaseStatementParser | None = None
    best_score = 0.0
    for parser in PARSERS:
        score = parser.can_parse(filename, content, headers)
        if score > best_score:
            best_score = score
            best_parser = parser

    if best_parser and best_score >= 0.65:
        stmt = best_parser.parse(filename, content)
        return _validate_non_empty(filename, stmt), best_score, headers

    # Generic CSV best-effort auto-mapping if headers are recognizable
    if filename.lower().endswith(".csv") and headers:
        hdr_lower = {h.lower(): h for h in headers}
        date_col = next((hdr_lower[k] for k in ("posted date", "post date", "transaction date", "date") if k in hdr_lower), None)
        desc_col = next((hdr_lower[k] for k in ("description", "particulars", "merchant", "name", "memo") if k in hdr_lower), None)
        amt_col = next((hdr_lower[k] for k in ("amount", "transaction amount", "amount ($)") if k in hdr_lower), None)
        debit_col = next((hdr_lower[k] for k in ("debit", "withdrawal") if k in hdr_lower), None)
        credit_col = next((hdr_lower[k] for k in ("credit", "deposit") if k in hdr_lower), None)
        bal_col = next((hdr_lower[k] for k in ("balance", "running balance") if k in hdr_lower), None)
        if date_col and desc_col and (amt_col or debit_col or credit_col):
            mapping = {
                "date_col": date_col,
                "description_col": desc_col,
                "amount_col": amt_col,
                "debit_col": debit_col,
                "credit_col": credit_col,
                "balance_col": bal_col,
                "currency": "INR" if "particulars" in hdr_lower else "USD",
            }
            stmt = parse_with_custom_mapping(filename, content, mapping)
            stmt.warnings.append("Auto-mapped generic CSV columns. Verify signs before committing.")
            return _validate_non_empty(filename, stmt), 0.55, headers

    if filename.lower().endswith(".pdf"):
        raise ValueError(_diagnose_pdf_failure(filename, content))

    raise ValueError(
        f"Could not automatically recognize format for '{filename}'. "
        "Please select a bank preset or configure custom CSV column mapping."
    )
