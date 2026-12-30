from __future__ import annotations

import io
from typing import Any

from app.services.parsers.amex import AmexParser
from app.services.parsers.base import (
    BaseStatementParser,
    ParsedStatement,
    is_balance_summary_description,
    is_ending_balance_description,
    read_tabular_rows,
)
from app.services.parsers.capital_one import CapitalOneParser
from app.services.parsers.chase import ChaseParser
from app.services.parsers.custom_csv import (
    auto_detect_tabular_mapping,
    match_saved_template,
    parse_with_custom_mapping,
)
from app.services.parsers.discover import DiscoverParser
from app.services.parsers.fidelity import FidelityParser
from app.services.parsers.generic_pdf import GenericPdfParser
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

GENERIC_PDF_PARSER = GenericPdfParser()


def inspect_tabular_headers(filename: str, content: bytes) -> list[str]:
    lower = (filename or "").lower()
    if not lower.endswith((".csv", ".tsv", ".txt", ".xlsx", ".xlsm")):
        return []
    try:
        headers, _ = read_tabular_rows(filename, content)
        return headers
    except Exception:
        return []


# Backward-compatible alias
inspect_csv_headers = inspect_tabular_headers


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

    return (
        f"Could not extract transactions or balances from '{filename}' using either bank presets or the Universal PDF parser. "
        "Try selecting a specific bank preset, or export CSV / Excel (.xlsx) / OFX from your bank."
    )


def _sanitize_statement(stmt: ParsedStatement) -> ParsedStatement:
    """Generic post-parse safety filter applied to every parser and saved template.

    - Drops balance summary rows (Beginning/Starting/Opening/Ending/Closing/New Balance, Balance Forward).
      If an Ending/Closing/New Balance row carries a balance and stmt.ending_balance isn't set yet, preserve it.
    - Drops zero-amount rows (e.g. empty or 0.00 Credit & Debit columns).
    """
    filtered = []
    for tx in stmt.transactions:
        if is_balance_summary_description(tx.raw_description):
            if is_ending_balance_description(tx.raw_description):
                candidate = tx.running_balance if tx.running_balance is not None else tx.amount
                if candidate is not None and (stmt.balance_date is None or tx.posted_date >= stmt.balance_date):
                    if stmt.ending_balance is None or tx.posted_date > (stmt.balance_date or tx.posted_date):
                        stmt.ending_balance = candidate
                        stmt.balance_date = tx.posted_date
            continue
        if tx.amount is None or tx.amount == 0:
            continue
        filtered.append(tx)
    stmt.transactions = filtered
    return stmt


def _validate_non_empty(filename: str, stmt: ParsedStatement) -> ParsedStatement:
    stmt = _sanitize_statement(stmt)
    has_data = bool(stmt.transactions or stmt.holdings or stmt.account_summaries or stmt.ending_balance is not None)
    if not has_data:
        ext = filename.rsplit(".", 1)[-1].upper() if "." in filename else "file"
        raise ValueError(
            f"Import failed for '{filename}' ({stmt.parser_name}): 0 transactions, 0 holdings, "
            f"and no balance could be extracted from this {ext}. "
            "The file may be empty, password-protected, scanned/image-only, or use an unrecognized layout — "
            "try the Column Mapper (for CSV/Excel) or export CSV, Excel (.xlsx), or OFX/QFX."
        )
    return stmt


def _parse_with_generic_pipeline(
    filename: str,
    content: bytes,
    headers: list[str],
    saved_templates: list[Any] | None = None,
) -> tuple[ParsedStatement, float] | None:
    lower = (filename or "").lower()

    if lower.endswith((".ofx", ".qfx")):
        return OfxQfxParser().parse(filename, content), 0.95

    if lower.endswith((".csv", ".tsv", ".txt", ".xlsx", ".xlsm")) and headers:
        tpl_match = match_saved_template(headers, saved_templates or [])
        if tpl_match:
            tpl, resolved_mapping = tpl_match
            stmt = parse_with_custom_mapping(
                filename,
                content,
                resolved_mapping,
                parser_name=f"template:{tpl.name}",
            )
            return stmt, 0.92

        auto_map = auto_detect_tabular_mapping(headers)
        if auto_map:
            stmt = parse_with_custom_mapping(
                filename,
                content,
                auto_map,
                parser_name="generic_excel" if lower.endswith((".xlsx", ".xlsm")) else "generic_csv",
            )
            stmt.warnings.append(
                f"Auto-mapped columns using Universal Generic parser ({auto_map['currency']}). "
                "Verify signs and currency before committing, or save a reusable template."
            )
            return stmt, 0.60

    if lower.endswith(".pdf"):
        try:
            stmt = GENERIC_PDF_PARSER.parse(filename, content)
            if stmt.transactions or stmt.ending_balance is not None:
                return stmt, 0.58
        except Exception:
            pass

    return None


def detect_and_parse(
    filename: str,
    content: bytes,
    forced_preset: str | None = None,
    custom_mapping: dict[str, Any] | None = None,
    saved_templates: list[Any] | None = None,
) -> tuple[ParsedStatement, float, list[str]]:
    """Auto-detect statement format (specialized presets + saved templates + universal generic parsers).

    Returns (ParsedStatement, confidence, tabular_headers).
    """
    headers = inspect_tabular_headers(filename, content)

    if custom_mapping:
        stmt = parse_with_custom_mapping(filename, content, custom_mapping)
        return _validate_non_empty(filename, stmt), 1.0, headers

    if forced_preset and forced_preset != "auto":
        if forced_preset.startswith("template:"):
            tpl_id = forced_preset.split(":", 1)[1].strip()
            tpl = next((t for t in (saved_templates or []) if str(t.id) == tpl_id), None)
            if not tpl:
                raise ValueError("Selected saved mapping template was not found.")
            mapping = dict(tpl.mapping or {})
            if not mapping.get("institution_name"):
                mapping["institution_name"] = tpl.name
            stmt = parse_with_custom_mapping(
                filename,
                content,
                mapping,
                parser_name=f"template:{tpl.name}",
            )
            return _validate_non_empty(filename, stmt), 1.0, headers

        if forced_preset == "generic":
            generic_res = _parse_with_generic_pipeline(filename, content, headers, saved_templates)
            if generic_res:
                stmt, conf = generic_res
                return _validate_non_empty(filename, stmt), conf, headers
            if filename.lower().endswith(".pdf"):
                raise ValueError(_diagnose_pdf_failure(filename, content))
            raise ValueError(
                f"Universal generic parser could not auto-map columns in '{filename}'. "
                "Use the Column Mapper below to pick Date, Description, and Amount/Debit/Credit columns."
            )

        if forced_preset == "ofx_qfx":
            stmt = OfxQfxParser().parse(filename, content)
            return _validate_non_empty(filename, stmt), 1.0, headers

        if forced_preset in PARSER_BY_PRESET:
            stmt = PARSER_BY_PRESET[forced_preset].parse(filename, content)
            return _validate_non_empty(filename, stmt), 1.0, headers

    # 1. Try specialized bank / OFX parsers first (handles Fidelity holdings, credit card signs, etc.)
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

    # 2. Universal generic pipeline: Saved Mapping Templates -> Generic CSV/Excel -> Generic PDF
    generic_res = _parse_with_generic_pipeline(filename, content, headers, saved_templates)
    if generic_res:
        stmt, conf = generic_res
        return _validate_non_empty(filename, stmt), conf, headers

    if filename.lower().endswith(".pdf"):
        raise ValueError(_diagnose_pdf_failure(filename, content))

    raise ValueError(
        f"Could not automatically recognize format for '{filename}'. "
        "Select a parser preset or use the Column Mapper (CSV / Excel) below — you can save your mapping as a reusable template."
    )
