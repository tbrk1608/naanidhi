from __future__ import annotations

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
        return parse_with_custom_mapping(filename, content, custom_mapping), 1.0, headers

    if forced_preset and forced_preset != "auto":
        if forced_preset == "ofx_qfx":
            return OfxQfxParser().parse(filename, content), 1.0, headers
        if forced_preset in PARSER_BY_PRESET:
            return PARSER_BY_PRESET[forced_preset].parse(filename, content), 1.0, headers

    best_parser: BaseStatementParser | None = None
    best_score = 0.0
    for parser in PARSERS:
        score = parser.can_parse(filename, content, headers)
        if score > best_score:
            best_score = score
            best_parser = parser

    if best_parser and best_score >= 0.65:
        return best_parser.parse(filename, content), best_score, headers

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
            return stmt, 0.55, headers

    raise ValueError(
        f"Could not automatically recognize format for '{filename}'. "
        "Please select a bank preset or configure custom CSV column mapping."
    )
