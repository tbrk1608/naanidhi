from __future__ import annotations

import re
from typing import Any

from app.services.parsers.base import (
    ParsedStatement,
    ParsedTransaction,
    clean_merchant_name,
    parse_date_flexible,
    parse_decimal,
    read_tabular_rows,
)

_DATE_ALIASES = (
    "posted date",
    "post date",
    "transaction date",
    "trans date",
    "txn date",
    "value date",
    "booking date",
    "trade date",
    "date",
)
_DESC_ALIASES = (
    "description",
    "particulars",
    "narration",
    "transaction details",
    "details",
    "merchant",
    "merchant name",
    "payee",
    "name",
    "memo",
    "remarks",
    "reference",
)
_AMOUNT_ALIASES = (
    "amount",
    "transaction amount",
    "amount ($)",
    "amount (usd)",
    "amount (inr)",
    "amount (eur)",
    "amount (gbp)",
    "net amount",
    "value",
)
_DEBIT_ALIASES = (
    "debit",
    "debit amount",
    "withdrawal",
    "withdrawals",
    "withdrawal amt.",
    "withdrawal amt",
    "outflow",
    "dr",
    "money out",
    "paid out",
)
_CREDIT_ALIASES = (
    "credit",
    "credit amount",
    "deposit",
    "deposits",
    "deposit amt.",
    "deposit amt",
    "inflow",
    "cr",
    "money in",
    "paid in",
)
_BALANCE_ALIASES = (
    "balance",
    "running balance",
    "closing balance",
    "available balance",
    "bal",
)
_ACCOUNT_ALIASES = (
    "account number",
    "account #",
    "account no.",
    "account no",
    "acct number",
    "acct #",
    "card no.",
    "card number",
    "account",
    "acct",
)


def _mask_from_value(raw: str | None) -> str | None:
    if not raw:
        return None
    digits = re.sub(r"\D", "", str(raw))
    return digits[-4:] if len(digits) >= 4 else None


def _mask_from_filename(filename: str) -> str | None:
    m = re.search(r"(?<!\d)(\d{4})(?!\d)", filename or "")
    if m and not m.group(1).startswith("20"):
        return m.group(1)
    return None


def _find_header_match(headers: list[str], aliases: tuple[str, ...]) -> str | None:
    hdr_lower = {h.strip().lower(): h for h in headers}
    for alias in aliases:
        if alias in hdr_lower:
            return hdr_lower[alias]
    # Substring fallback for bank-decorated column headers like "Transaction Date (DD/MM/YYYY)" or "Debit (INR)"
    for alias in aliases:
        if len(alias) < 4:
            continue
        for low, orig in hdr_lower.items():
            if alias in low:
                return orig
    return None


def _guess_tabular_currency(headers: list[str]) -> str:
    joined = " ".join(headers).lower()
    if any(k in joined for k in ("inr", "₹", "particulars", "narration")):
        return "INR"
    if any(k in joined for k in ("eur", "€")):
        return "EUR"
    if any(k in joined for k in ("gbp", "£")):
        return "GBP"
    if "cad" in joined:
        return "CAD"
    if "aud" in joined:
        return "AUD"
    if "aed" in joined:
        return "AED"
    if "sgd" in joined:
        return "SGD"
    return "USD"


def auto_detect_tabular_mapping(headers: list[str]) -> dict[str, Any] | None:
    """Best-effort generic column mapper for any bank CSV or Excel (.xlsx) export."""
    if not headers:
        return None
    date_col = _find_header_match(headers, _DATE_ALIASES)
    desc_col = _find_header_match(headers, _DESC_ALIASES)
    debit_col = _find_header_match(headers, _DEBIT_ALIASES)
    credit_col = _find_header_match(headers, _CREDIT_ALIASES)
    amt_col = None if (debit_col and credit_col) else _find_header_match(headers, _AMOUNT_ALIASES)
    if amt_col in (debit_col, credit_col):
        amt_col = None
    bal_col = _find_header_match(headers, _BALANCE_ALIASES)
    acct_col = _find_header_match(headers, _ACCOUNT_ALIASES)
    if acct_col in (date_col, desc_col, amt_col, debit_col, credit_col, bal_col):
        acct_col = None

    if not date_col or not desc_col or not (amt_col or debit_col or credit_col):
        return None

    currency = _guess_tabular_currency(headers)
    return {
        "date_col": date_col,
        "description_col": desc_col,
        "amount_col": amt_col,
        "debit_col": debit_col,
        "credit_col": credit_col,
        "balance_col": bal_col,
        "account_col": acct_col,
        "currency": currency,
        "dayfirst": currency in {"INR", "EUR", "GBP", "AUD", "AED", "SGD"},
    }


def match_saved_template(
    headers: list[str],
    saved_templates: list[Any],
) -> tuple[Any, dict[str, Any]] | None:
    """Match incoming CSV/Excel headers against user-saved mapping templates."""
    if not headers or not saved_templates:
        return None
    hdr_lower = {h.strip().lower(): h for h in headers}

    best: tuple[int, Any, dict[str, Any]] | None = None
    for tpl in saved_templates:
        mapping = tpl.mapping if isinstance(tpl.mapping, dict) else {}
        date_col = (mapping.get("date_col") or "").strip()
        desc_col = (mapping.get("description_col") or "").strip()
        amt_col = (mapping.get("amount_col") or "").strip()
        debit_col = (mapping.get("debit_col") or "").strip()
        credit_col = (mapping.get("credit_col") or "").strip()
        bal_col = (mapping.get("balance_col") or "").strip()
        acct_col = (mapping.get("account_col") or "").strip()

        if not date_col or not desc_col:
            continue
        if date_col.lower() not in hdr_lower or desc_col.lower() not in hdr_lower:
            continue

        matched_amt = hdr_lower.get(amt_col.lower()) if amt_col else None
        matched_debit = hdr_lower.get(debit_col.lower()) if debit_col else None
        matched_credit = hdr_lower.get(credit_col.lower()) if credit_col else None
        if not (matched_amt or matched_debit or matched_credit):
            continue
        if amt_col and not matched_amt:
            continue
        if debit_col and not matched_debit:
            continue
        if credit_col and not matched_credit:
            continue

        resolved = dict(mapping)
        resolved["date_col"] = hdr_lower[date_col.lower()]
        resolved["description_col"] = hdr_lower[desc_col.lower()]
        resolved["amount_col"] = matched_amt
        resolved["debit_col"] = matched_debit
        resolved["credit_col"] = matched_credit
        resolved["balance_col"] = hdr_lower.get(bal_col.lower()) if bal_col else None
        resolved["account_col"] = (
            hdr_lower.get(acct_col.lower()) if acct_col else _find_header_match(headers, _ACCOUNT_ALIASES)
        )
        if not resolved.get("institution_name"):
            resolved["institution_name"] = tpl.name

        score = sum(
            1
            for col in (
                resolved["date_col"],
                resolved["description_col"],
                matched_amt,
                matched_debit,
                matched_credit,
                resolved["balance_col"],
            )
            if col
        )
        if best is None or score > best[0]:
            best = (score, tpl, resolved)

    return (best[1], best[2]) if best else None


def parse_with_custom_mapping(
    filename: str,
    content: bytes,
    mapping: dict[str, Any],
    *,
    parser_name: str = "custom_tabular",
) -> ParsedStatement:
    """Parse any CSV or Excel (.xlsx) file using a user-configured or auto-detected column mapping.

    Expected mapping keys:
      - date_col: str
      - description_col: str
      - amount_col: str | None (single signed column)
      - debit_col: str | None
      - credit_col: str | None
      - balance_col: str | None
      - account_col: str | None (optional account/card number column to keep multiple accounts separate)
      - invert_sign: bool (True for credit card exports where purchases are positive)
      - dayfirst: bool (True for DD/MM/YYYY formats)
      - currency: str (any 3-letter currency code, e.g. USD, INR, EUR, GBP)
    """
    headers, rows = read_tabular_rows(filename, content)
    hdr_lower = {h.strip().lower(): h for h in headers}

    def _resolve_col(col_name: Any) -> str | None:
        raw = (str(col_name).strip() if col_name else "")
        if not raw:
            return None
        return hdr_lower.get(raw.lower(), raw)

    date_col = _resolve_col(mapping.get("date_col")) or ""
    desc_col = _resolve_col(mapping.get("description_col")) or ""
    amount_col = _resolve_col(mapping.get("amount_col"))
    debit_col = _resolve_col(mapping.get("debit_col"))
    credit_col = _resolve_col(mapping.get("credit_col"))
    balance_col = _resolve_col(mapping.get("balance_col"))
    account_col = _resolve_col(mapping.get("account_col")) or _find_header_match(headers, _ACCOUNT_ALIASES)
    if account_col in (date_col, desc_col, amount_col, debit_col, credit_col, balance_col):
        account_col = None
    invert_sign = bool(mapping.get("invert_sign", False))
    dayfirst = bool(mapping.get("dayfirst", False))
    currency = (mapping.get("currency") or "USD").strip().upper()[:3]

    is_excel = filename.lower().endswith((".xlsx", ".xlsm"))
    default_label = "Custom Excel" if is_excel else "Custom CSV"

    stmt = ParsedStatement(
        parser_name=parser_name,
        institution_preset="custom",
        institution_name=mapping.get("institution_name") or default_label,
        currency=currency,
        account_type_hint=mapping.get("account_type") or "checking",
    )

    latest_date = None
    latest_balance = None
    distinct_masks: set[str] = set()
    file_mask = _mask_from_filename(filename)

    for row in rows:
        dt = parse_date_flexible(row.get(date_col, ""), dayfirst=dayfirst)
        raw_desc = (row.get(desc_col, "") or "").strip()
        if not dt or not raw_desc:
            continue

        amt = None
        if debit_col or credit_col:
            debit = parse_decimal(row.get(debit_col, "")) if debit_col else None
            credit = parse_decimal(row.get(credit_col, "")) if credit_col else None
            if debit is not None and debit != 0:
                amt = -abs(debit)
            elif credit is not None and credit != 0:
                amt = abs(credit)
        elif amount_col:
            amt = parse_decimal(row.get(amount_col, ""))
            if amt is not None and invert_sign:
                amt = -amt

        if amt is None:
            continue

        row_mask = _mask_from_value(row.get(account_col, "")) if account_col else None
        if row_mask:
            distinct_masks.add(row_mask)

        bal = parse_decimal(row.get(balance_col, "")) if balance_col else None
        if bal is not None and (latest_date is None or dt >= latest_date):
            latest_date = dt
            latest_balance = bal

        stmt.transactions.append(
            ParsedTransaction(
                posted_date=dt,
                amount=amt,
                raw_description=raw_desc,
                merchant_name=clean_merchant_name(raw_desc),
                currency=currency,
                running_balance=bal,
                account_mask=row_mask or file_mask,
            )
        )

    if len(distinct_masks) == 1:
        stmt.account_mask = next(iter(distinct_masks))
    elif not distinct_masks and file_mask:
        stmt.account_mask = file_mask

    if latest_balance is not None:
        stmt.ending_balance = latest_balance
        stmt.balance_date = latest_date
    return stmt
