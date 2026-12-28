from __future__ import annotations

import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from app.services.parsers.base import (
    BaseStatementParser,
    ParsedHolding,
    ParsedStatement,
    ParsedTransaction,
    clean_merchant_name,
    parse_date_flexible,
    parse_decimal,
    read_csv_rows,
)


def _parse_precise_decimal(value: str | None, places: int = 6) -> Decimal | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text in ("-", "--", "N/A", "n/a", "None"):
        return None
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()
    text = text.replace("$", "").replace("₹", "").replace("%", "").replace(",", "").replace("+", "").replace(" ", "")
    if not text:
        return None
    try:
        dec = Decimal(text)
    except InvalidOperation:
        return None
    if negative and dec > 0:
        dec = -dec
    quant = Decimal("1") if places == 0 else Decimal("1." + "0" * places)
    return dec.quantize(quant)


def _extract_date_from_filename(filename: str) -> date | None:
    # Matches e.g. Portfolio_Positions_Nov-30-2026.csv, 2026-11-30, 20261130, Dec_15_2026
    patterns = [
        r"(20\d{2}[-_]\d{2}[-_]\d{2})",
        r"([A-Za-z]{3,9}[-_]\d{1,2}[-_]20\d{2})",
        r"(\d{1,2}[-_][A-Za-z]{3,9}[-_]20\d{2})",
        r"(?<!\d)(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)",
    ]
    for pat in patterns:
        m = re.search(pat, filename)
        if not m:
            continue
        if len(m.groups()) == 3:
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                continue
        candidate = m.group(1).replace("_", "-")
        dt = parse_date_flexible(candidate)
        if dt:
            return dt
    return None


def _classify_asset_class(symbol: str, description: str, acct_type: str = "") -> str:
    sym = symbol.upper().strip()
    low = description.lower()
    if (
        sym.endswith("**")
        or sym in {"SPAXX", "FDRXX", "FCASH", "CORE", "VMFXX", "SWVXX", "SPRXX", "FZFXX"}
        or "money market" in low
        or "cash" in low
        or "held in fc" in low
    ):
        return "Cash / Money Market"
    if "bond" in low or "treasury" in low or "fixed income" in low or sym in {"BND", "AGG", "FXNAX", "SGOV", "SCHZ"}:
        return "Bonds / Fixed Income"
    if "target date" in low or "freedom" in low or "lifecycle" in low or "retirement" in low:
        return "Target Date Fund"
    if "index" in low or "etf" in low or "s&p" in low or "total market" in low or sym in {"VTI", "VOO", "FXAIX", "FSKAX", "FZROX", "SPY", "QQQ", "VXUS", "FTIHX", "SCHD"}:
        if "international" in low or "intl" in low or sym in {"VXUS", "FTIHX", "FZILX", "IXUS"}:
            return "International Equity"
        return "US Equity / Index"
    if "international" in low or "emerging" in low or "global" in low:
        return "International Equity"
    return "Equity / ETF"


def _find_col(hdr_lower: dict[str, str], candidates: tuple[str, ...]) -> str | None:
    for cand in candidates:
        if cand in hdr_lower:
            return hdr_lower[cand]
    for cand in candidates:
        for k, orig in hdr_lower.items():
            if cand in k:
                return orig
    return None


def _is_footer_or_skip_row(symbol: str, description: str) -> bool:
    sym = symbol.strip().lower()
    desc = description.strip().lower()
    if not sym and not desc:
        return True
    if sym.startswith("pending") or "pending activity" in desc:
        return True
    if sym.startswith("the data") or sym.startswith("brokerage services") or sym.startswith("date downloaded"):
        return True
    if len(symbol.strip()) > 24 and not desc:
        return True
    return False


class FidelityParser(BaseStatementParser):
    """Parses Fidelity Activity/History CSV exports, Positions CSV exports, and basic monthly PDF statements.

    - Activity/History CSV: extracts transactions (deposits, dividends, card/cash-mgmt spend, buys/sells).
    - Positions CSV: extracts every holding (shares, price, cost basis, value, gain/loss) AND a BalanceSnapshot.
    - PDF statement: best-effort extraction of statement date and ending portfolio value via pdfplumber.
    """

    name = "fidelity_csv"
    institution_preset = "fidelity"
    institution_name = "Fidelity"
    default_currency = "USD"

    def can_parse(self, filename: str, content: bytes, headers: list[str] | None = None) -> float:
        fname = filename.lower()
        if fname.endswith(".pdf"):
            if "fidelity" in fname:
                return 0.92
            try:
                head = content[:60000].decode("latin-1", errors="ignore").lower()
                if "fidelity" in head and ("investment report" in head or "account value" in head or "holdings" in head):
                    return 0.85
            except Exception:
                return 0.0
            return 0.0

        if not fname.endswith(".csv"):
            return 0.0
        hdrs = {h.lower() for h in (headers or [])}
        # Fidelity Activity / History CSV
        if {"run date", "action", "symbol"}.issubset(hdrs) and (
            "amount ($)" in hdrs or "amount" in hdrs
        ):
            return 0.99
        # Fidelity Positions CSV
        if {"account number", "account name", "symbol", "current value"}.issubset(hdrs):
            return 0.99
        if "fidelity" in fname and ({"run date", "action"}.issubset(hdrs) or "current value" in hdrs):
            return 0.94
        return 0.0

    def parse(self, filename: str, content: bytes) -> ParsedStatement:
        if filename.lower().endswith(".pdf"):
            return self._parse_pdf(filename, content)

        headers, rows = read_csv_rows(content)
        hdr_lower = {h.lower(): h for h in headers}

        # Handle Fidelity Positions CSV (holdings + balance snapshot)
        if "current value" in hdr_lower and "run date" not in hdr_lower:
            return self._parse_positions_csv(filename, hdr_lower, rows)

        # Handle Fidelity Activity / History CSV
        return self._parse_activity_csv(hdr_lower, rows)

    def _parse_positions_csv(
        self,
        filename: str,
        hdr_lower: dict[str, str],
        rows: list[dict[str, str]],
    ) -> ParsedStatement:
        val_col = _find_col(hdr_lower, ("current value",))
        acct_col = _find_col(hdr_lower, ("account number",))
        acct_name_col = _find_col(hdr_lower, ("account name",))
        sym_col = _find_col(hdr_lower, ("symbol",))
        desc_col = _find_col(hdr_lower, ("description", "security description"))
        qty_col = _find_col(hdr_lower, ("quantity", "shares"))
        price_col = _find_col(hdr_lower, ("last price",))
        basis_col = _find_col(hdr_lower, ("cost basis total", "total cost basis", "cost basis"))
        gain_col = _find_col(hdr_lower, ("total gain/loss dollar", "total gain/loss ($)", "unrealized gain/loss"))
        gain_pct_col = _find_col(hdr_lower, ("total gain/loss percent", "total gain/loss (%)", "unrealized gain/loss (%)"))

        total_value = Decimal("0.00")
        holdings: list[ParsedHolding] = []
        distinct_masks: set[str] = set()
        primary_mask: str | None = None

        for row in rows:
            sym = (row.get(sym_col or "") or "").strip()
            desc = (row.get(desc_col or "") or "").strip()
            if _is_footer_or_skip_row(sym, desc):
                continue

            val = parse_decimal(row.get(val_col)) if val_col else None
            if val is None:
                continue

            acct_raw = (row.get(acct_col or "") or "").strip()
            mask = acct_raw[-4:] if len(acct_raw) >= 4 else None
            if mask:
                distinct_masks.add(mask)
                primary_mask = primary_mask or mask
            acct_name = (row.get(acct_name_col or "") or "").strip() or None

            qty = _parse_precise_decimal(row.get(qty_col), places=6) if qty_col else None
            last_price = _parse_precise_decimal(row.get(price_col), places=4) if price_col else None
            cost_basis = parse_decimal(row.get(basis_col)) if basis_col else None
            gain_loss = parse_decimal(row.get(gain_col)) if gain_col else None
            gain_loss_pct = _parse_precise_decimal(row.get(gain_pct_col), places=2) if gain_pct_col else None

            if gain_loss is None and cost_basis is not None:
                gain_loss = (val - cost_basis).quantize(Decimal("0.01"))
            if gain_loss_pct is None and cost_basis and cost_basis > 0 and gain_loss is not None:
                gain_loss_pct = (gain_loss / cost_basis * Decimal("100")).quantize(Decimal("0.01"))

            clean_sym = sym.rstrip("*").strip().upper() or "CASH"
            asset_class = _classify_asset_class(sym, desc, acct_name or "")

            holdings.append(
                ParsedHolding(
                    symbol=clean_sym,
                    description=(desc or clean_sym)[:200],
                    current_value=val.quantize(Decimal("0.01")),
                    quantity=qty,
                    last_price=last_price,
                    cost_basis=cost_basis,
                    total_gain_loss=gain_loss,
                    total_gain_loss_pct=gain_loss_pct,
                    asset_class=asset_class,
                    currency="USD",
                    account_mask=mask,
                    account_name=acct_name,
                )
            )
            total_value += val

        snap_date = _extract_date_from_filename(filename) or date.today()
        warnings = [
            f"Fidelity Positions CSV parsed: {len(holdings)} holding(s) across {max(1, len(distinct_masks))} account(s) (snapshot date {snap_date.isoformat()})."
        ]
        if len(distinct_masks) > 1:
            warnings.append(
                "Multiple Fidelity accounts detected in this file — holdings and balance snapshots will be assigned to each matching account by last-4."
            )

        return ParsedStatement(
            parser_name="fidelity_positions_csv",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint="investment",
            account_mask=primary_mask if len(distinct_masks) <= 1 else None,
            transactions=[],
            holdings=holdings,
            ending_balance=total_value.quantize(Decimal("0.01")),
            balance_date=snap_date,
            warnings=warnings,
        )

    def _parse_activity_csv(
        self,
        hdr_lower: dict[str, str],
        rows: list[dict[str, str]],
    ) -> ParsedStatement:
        stmt = ParsedStatement(
            parser_name="fidelity_activity_csv",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint="investment",
        )
        date_col = _find_col(hdr_lower, ("run date", "date"))
        action_col = _find_col(hdr_lower, ("action",))
        desc_col = _find_col(hdr_lower, ("security description", "description"))
        sym_col = _find_col(hdr_lower, ("symbol",))
        amt_col = _find_col(hdr_lower, ("amount ($)", "amount"))
        bal_col = _find_col(hdr_lower, ("cash balance ($)", "balance"))
        acct_col = _find_col(hdr_lower, ("account number", "account"))

        latest_date = None
        latest_bal = None
        for row in rows:
            dt = parse_date_flexible(row.get(date_col or ""))
            amt = parse_decimal(row.get(amt_col or ""))
            action = (row.get(action_col or "") or "").strip()
            sec_desc = (row.get(desc_col or "") or "").strip()
            sym = (row.get(sym_col or "") or "").strip()
            if not dt or amt is None or not (action or sec_desc):
                continue

            raw_desc = " ".join(p for p in (action, sym, sec_desc) if p).strip()
            bal = parse_decimal(row.get(bal_col)) if bal_col else None
            if bal is not None and (latest_date is None or dt >= latest_date):
                latest_date = dt
                latest_bal = bal

            mask = None
            if acct_col and row.get(acct_col):
                acct_val = row[acct_col].strip()
                if len(acct_val) >= 4:
                    mask = acct_val[-4:]
                    stmt.account_mask = stmt.account_mask or mask

            suggested = None
            low = raw_desc.lower()
            if any(k in low for k in ("you bought", "you sold", "reinvestment", "purchase into core", "redemption from core", "exchange in", "exchange out")):
                suggested = "Internal Trade"
            elif "dividend" in low or "interest" in low:
                suggested = "Interest & Dividends"
            elif any(k in low for k in ("electronic funds transfer", "direct deposit", "contribution", "funds received")):
                suggested = "Investments & Contributions"

            stmt.transactions.append(
                ParsedTransaction(
                    posted_date=dt,
                    amount=amt,
                    raw_description=raw_desc,
                    merchant_name=clean_merchant_name(raw_desc),
                    currency="USD",
                    suggested_category=suggested,
                    running_balance=bal,
                    account_mask=mask,
                )
            )

        if latest_bal is not None:
            stmt.warnings.append(
                f"Uninvested cash balance (${latest_bal:,.2f}) was not saved as total portfolio value; upload a Fidelity Positions CSV for full portfolio snapshots."
            )
        return stmt

    def _parse_pdf(self, filename: str, content: bytes) -> ParsedStatement:
        warnings: list[str] = []
        full_text = ""
        try:
            import pdfplumber

            with pdfplumber.open(io.BytesIO(content)) as pdf:
                full_text = "\n".join((page.extract_text() or "") for page in pdf.pages[:10])
        except Exception as exc:
            raise ValueError(f"Could not read Fidelity PDF '{filename}': {exc}")

        if not full_text.strip():
            raise ValueError(
                f"Fidelity PDF '{filename}' appears to have no extractable text (it may be scanned). "
                "Export a Positions or Activity CSV from Fidelity for full holdings."
            )

        # Extract statement ending date
        snap_date: date | None = None
        period_match = re.search(
            r"(?:Ending Value|Statement Period|as of|through)\s+([A-Za-z]+\s+\d{1,2},?\s+20\d{2}|\d{1,2}/\d{1,2}/20\d{2})",
            full_text,
            re.IGNORECASE,
        )
        if period_match:
            snap_date = parse_date_flexible(period_match.group(1))
        if not snap_date:
            snap_date = _extract_date_from_filename(filename) or date.today()

        # Extract ending account value
        ending_balance: Decimal | None = None
        bal_patterns = [
            r"Ending Account Value\s*\$?\s*([\d,]+\.\d{2})",
            r"Ending Value\s*(?:on\s+[A-Za-z]+\s+\d{1,2},?\s+20\d{2})?\s*\$?\s*([\d,]+\.\d{2})",
            r"Total Account Value\s*\$?\s*([\d,]+\.\d{2})",
            r"Your Portfolio Value\s*\$?\s*([\d,]+\.\d{2})",
        ]
        for pat in bal_patterns:
            m = re.search(pat, full_text, re.IGNORECASE)
            if m:
                ending_balance = parse_decimal(m.group(1))
                if ending_balance is not None:
                    break

        mask_match = re.search(r"Account(?:\s+Number|#)?\s*[:\-]?\s*[A-Z0-9\-]*?(\d{4})\b", full_text, re.IGNORECASE)
        mask = mask_match.group(1) if mask_match else None

        if ending_balance is None:
            warnings.append(
                "Could not automatically locate Ending Account Value in this Fidelity PDF. "
                "For full holdings & accurate cost basis, export Positions CSV from Fidelity."
            )
        else:
            warnings.append(
                f"Fidelity PDF summary extracted: balance ${ending_balance:,.2f} as of {snap_date.isoformat()}. "
                "Upload a Positions CSV too for symbol-level holdings."
            )

        return ParsedStatement(
            parser_name="fidelity_pdf",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint="investment",
            account_mask=mask,
            transactions=[],
            holdings=[],
            ending_balance=ending_balance,
            balance_date=snap_date,
            warnings=warnings,
        )
