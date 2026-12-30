from __future__ import annotations

import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from app.services.parsers.base import (
    BaseStatementParser,
    ParsedAccountSummary,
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
    if not text or text in ("-", "--", "—", "–", "N/A", "n/a", "None"):
        return None
    text = text.replace("\u2212", "-").replace("\u2012", "-").replace("\u00a0", " ")
    text = re.sub(r"^\u2013(?=\s*[$₹\d])", "-", text)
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
                return 0.95
            try:
                from app.services.parsers.pdf_utils import safe_pdf_preview_text

                preview = safe_pdf_preview_text(filename, content, max_pages=2).lower()
                if preview and (
                    "fidelity.com" in preview
                    or "fidelity brokerage services" in preview
                    or ("fidelity" in preview and ("investment report" in preview or "account value" in preview or "holdings" in preview or "portfolio value" in preview))
                    or ("accounts included in this report" in preview and "investment report" in preview)
                ):
                    return 0.95
            except Exception:
                pass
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
        if {"account number", "symbol", "current value"}.issubset(hdrs):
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
        acct_totals_by_mask: dict[str, Decimal] = {}
        acct_names_by_mask: dict[str, str] = {}
        for h in holdings:
            if h.account_mask:
                acct_totals_by_mask[h.account_mask] = acct_totals_by_mask.get(h.account_mask, Decimal("0.00")) + h.current_value
                if h.account_name and h.account_mask not in acct_names_by_mask:
                    acct_names_by_mask[h.account_mask] = h.account_name

        account_summaries = [
            ParsedAccountSummary(
                account_mask=m,
                account_name=acct_names_by_mask.get(m) or f"Fidelity {m}",
                account_type_hint="checking" if "cash management" in (acct_names_by_mask.get(m) or "").lower() else "investment",
                ending_balance=acct_totals_by_mask[m].quantize(Decimal("0.01")),
                currency="USD",
            )
            for m in sorted(acct_totals_by_mask.keys())
        ]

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
            account_summaries=account_summaries,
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
        page_texts: list[str] = []
        try:
            import pdfplumber

            with pdfplumber.open(io.BytesIO(content)) as pdf:
                page_texts = [(page.extract_text() or "") for page in pdf.pages]
        except Exception as exc:
            raise ValueError(f"Could not read Fidelity PDF '{filename}': {exc}")

        if not any(t.strip() for t in page_texts):
            raise ValueError(
                f"Fidelity PDF '{filename}' appears to have no extractable text (it may be scanned). "
                "Export a Positions or Activity CSV from Fidelity for full holdings."
            )

        return self._parse_pdf_pages(filename, page_texts)

    def _parse_pdf_pages(self, filename: str, page_texts: list[str]) -> ParsedStatement:
        warnings: list[str] = []
        first_pages_text = "\n".join(page_texts[:3])

        # 1. Extract statement ending date (supports "July 1 – July 31, 2026", "December 1, 2026 - December 31, 2026", etc.)
        snap_date: date | None = None
        range_match = re.search(
            r"([A-Za-z]+\s+\d{1,2}(?:,?\s+20\d{2})?)\s*(?:[–\-—]|\bto\b|\bthrough\b)\s*([A-Za-z]+\s+\d{1,2},?\s+20\d{2})",
            first_pages_text,
            re.IGNORECASE,
        )
        if range_match:
            snap_date = parse_date_flexible(range_match.group(2))
        if not snap_date:
            period_match = re.search(
                r"(?:Ending Value|Statement Period|as of|through)\s+(?:on\s+)?([A-Za-z]+\s+\d{1,2},?\s+20\d{2}|\d{1,2}/\d{1,2}/20\d{2})",
                first_pages_text,
                re.IGNORECASE,
            )
            if period_match:
                snap_date = parse_date_flexible(period_match.group(1))
        if not snap_date:
            snap_date = _extract_date_from_filename(filename) or date.today()

        # Helpers for cleaning Fidelity PDF text lines
        def _normalize_pdf_line(raw: str) -> str:
            s = raw.replace("\u2212", "-").replace("\u2012", "-").replace("\u00a0", " ")
            s = re.sub(r"\u2013(?=\s*\$?\d)", "-", s)
            # Collapse multi-word Fidelity placeholders into single tokens before splitting
            s = re.sub(r"(?i)\bnot\s+applicable\b", "n/a", s)
            s = re.sub(r"(?i)\bunavailable\b", "n/a", s)
            # Strip detached single-letter footnote superscripts after numbers or unknown/n/a (e.g. "$7,536.91 c", "203.15 A")
            s = re.sub(r"(\d\.\d{1,6})\s+[A-Za-z](?=\s|$)", r"\1", s)
            s = re.sub(r"(?i)(\bunknown)\s+[A-Za-z](?=\s|$)", r"\1", s)
            s = re.sub(r"(?i)(\bn/a)\s+[A-Za-z](?=\s|$)", r"\1", s)
            return re.sub(r"\s+", " ", s).strip()

        def _infer_pdf_date(raw_dt: str, anchor: date) -> date | None:
            s = raw_dt.strip()
            if s.count("/") == 2:
                return parse_date_flexible(s)
            m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", s)
            if m:
                month, day = int(m.group(1)), int(m.group(2))
                yr = anchor.year
                if month > anchor.month + 1:
                    yr -= 1
                try:
                    return date(yr, month, day)
                except ValueError:
                    return None
            dt = parse_date_flexible(f"{s}, {anchor.year}")
            if dt:
                if dt.month > anchor.month + 1:
                    try:
                        return dt.replace(year=anchor.year - 1)
                    except ValueError:
                        return None
                return dt
            return None

        _ACCT_TYPE_KEYWORDS = (
            "rollover ira",
            "traditional ira",
            "roth ira",
            "sep ira",
            "simple ira",
            "inherited ira",
            "ira",
            "401(k)",
            "401k",
            "403(b)",
            "403b",
            "457(b)",
            "529",
            "education",
            "college",
            "individual",
            "brokerage",
            "joint",
            "tod",
            "hsa",
            "health savings",
            "cash management",
            "trust",
            "utma",
            "ugma",
            "pension",
            "keogh",
            "espp",
            "stock plan",
            "retirement",
            "managed",
            "brokeragelink",
        )

        _TOLL_FREE_PREFIXES = ("800", "888", "877", "866", "855", "844", "833")

        def _is_valid_fidelity_acct_num(raw: str) -> bool:
            cand = raw.strip().upper()
            if len(cand) < 5 or len(cand) > 16:
                return False
            # Reject phone numbers (800-544-6666, 800-343-3548, etc.)
            if re.fullmatch(r"\d{3}-\d{3}-\d{4}", cand):
                return False
            digits = re.sub(r"\D", "", cand)
            if len(digits) < 4:
                return False
            if len(digits) == 10 and digits[:3] in _TOLL_FREE_PREFIXES:
                return False
            if re.fullmatch(r"(?:19|20)\d{2}", cand):
                return False
            return True

        def _format_acct_name_casing(name: str) -> str:
            if not name:
                return ""
            if name.isupper() and len(name) > 3:
                titled = name.title()
                replacements = [
                    (r"\bIra\b", "IRA"),
                    (r"\bTod\b", "TOD"),
                    (r"\bHsa\b", "HSA"),
                    (r"\bSep\b", "SEP"),
                    (r"\bSimple\b", "SIMPLE"),
                    (r"\bUtma\b", "UTMA"),
                    (r"\bUgma\b", "UGMA"),
                    (r"\bEspp\b", "ESPP"),
                    (r"\b401\(K\)", "401(k)"),
                    (r"\b403\(B\)", "403(b)"),
                    (r"\b457\(B\)", "457(b)"),
                    (r"\b401K\b", "401(k)"),
                    (r"\bJtwros\b", "JTWROS"),
                    (r"\bFbo\b", "FBO"),
                ]
                for pat, rep in replacements:
                    titled = re.sub(pat, rep, titled)
                return titled
            return name

        def _clean_account_name(raw_name: str) -> str:
            s = re.sub(r"\s+", " ", (raw_name or "").replace("\u00a0", " ")).strip()
            if not s:
                return ""
            # Strip merged left-column headers/dates/values when pdfplumber combines left & right columns on one line
            strip_patterns = [
                r"(?i)\bInvestment\s+Report\b",
                r"(?i)\bAccount\s+Summary\s*(?:\(continued\))?",
                r"(?i)\bPortfolio\s+Summary\s*(?:\(continued\))?",
                r"(?i)\b(?:Your\s+|Account\s+)?Holdings\s*(?:\(continued\))?",
                r"(?i)\b(?:Account\s+)?Activity\s*(?:\(continued\))?",
                r"(?i)\bChange\s+in\s+Account\s+Value\b",
                r"(?i)\b(?:Ending\s+)?Account\s+Value:?\s*\$?[\d,]+\.\d{2}",
                r"(?i)\bBeginning\s+(?:Account\s+|Market\s+)?Value:?\s*\$?[\d,]+\.\d{2}",
                r"(?i)\bPage\s+\d+\s+of\s+\d+\b",
                r"(?i)\b[A-Za-z]{3,9}\s+\d{1,2}(?:,?\s+20\d{2})?\s*[–\-—]\s*[A-Za-z]{3,9}\s+\d{1,2},?\s+20\d{2}\b",
                r"(?i)\bAccount\s*(?:#|Number|No\.?)?\s*:?\s*[A-Z0-9*#\-]{4,16}\b",
                r"[-+]?\$[\d,]+\.\d{2}",
            ]
            for pat in strip_patterns:
                s = re.sub(pat, " ", s)
            s = re.sub(r"\s+", " ", s).strip(" -–—:|·")
            if not s or len(s) < 2 or len(s) > 80:
                return ""
            low = s.lower()
            # Reject obvious non-name lines (addresses, boilerplate, headers, pure numbers)
            if any(
                bad in low
                for bad in (
                    "fidelity.com",
                    "brokerage services",
                    "envelope",
                    "boston, ma",
                    "p.o. box",
                    "member nyse",
                    "sipc",
                    "beginning market value",
                    "ending market value",
                    "total portfolio",
                    "total account",
                    "estimated cash flow",
                    "additional information",
                    "percent of account",
                    "asset allocation",
                    "statement period",
                    "for questions",
                    "call 800",
                    "*** sample",
                )
            ):
                return ""
            if re.fullmatch(r"[\d,.$%\s/\-—–]+", s):
                return ""
            # Strip owner prefix like "John W. Doe - Individual - TOD" ONLY if left part has no account-type keyword
            if " - " in s or " — " in s:
                sep = " - " if " - " in s else " — "
                parts = [p.strip() for p in s.split(sep) if p.strip()]
                if len(parts) >= 2:
                    left_low = parts[0].lower()
                    if not any(kw in left_low for kw in _ACCT_TYPE_KEYWORDS):
                        s = " - ".join(parts[1:])
            return _format_acct_name_casing(s.strip(" -–—:|"))

        def _name_quality_score(name: str) -> int:
            if not name:
                return 0
            low = name.lower()
            score = 10
            if any(kw in low for kw in _ACCT_TYPE_KEYWORDS):
                score += 50
            if 4 <= len(name) <= 45:
                score += 10
            return score

        def _infer_account_type(name: str) -> str:
            low = (name or "").lower()
            if "cash management" in low or "checking" in low:
                return "checking"
            return "investment"

        # 2. Account Registry (merges masked/unmasked variants of the same account cleanly)
        accounts_meta: dict[str, dict[str, object]] = {}

        def _register_account(
            acct_num: str,
            raw_name: str = "",
            ending_val: Decimal | None = None,
            from_account_page: bool = False,
        ) -> dict[str, object] | None:
            if not _is_valid_fidelity_acct_num(acct_num):
                return None
            norm_num = acct_num.upper().strip()
            compact = re.sub(r"[^A-Z0-9]", "", norm_num)
            digits = re.sub(r"\D", "", norm_num)
            mask = digits[-4:] if len(digits) >= 4 else compact[-4:]
            is_masked = "X" in norm_num or "*" in norm_num

            # Match existing entry by exact compact number, or by last-4 mask if either side is masked
            entry: dict[str, object] | None = accounts_meta.get(compact)
            if entry is None:
                for existing in accounts_meta.values():
                    ex_num = str(existing["account_num"])
                    ex_masked = "X" in ex_num or "*" in ex_num
                    if str(existing["mask"]) == mask and (is_masked or ex_masked):
                        entry = existing
                        if not is_masked and ex_masked:
                            existing["account_num"] = norm_num
                        break
            if entry is None:
                entry = {
                    "account_num": norm_num,
                    "mask": mask,
                    "name": "",
                    "ending_value": None,
                    "ending_from_acct_page": False,
                }
                accounts_meta[compact] = entry

            clean_name = _clean_account_name(raw_name)
            if clean_name:
                cur_name = str(entry["name"])
                cur_score = _name_quality_score(cur_name)
                new_score = _name_quality_score(clean_name)
                if not cur_name or new_score > cur_score or (new_score == cur_score and len(clean_name) > len(cur_name)):
                    entry["name"] = clean_name

            if ending_val is not None:
                # Authoritative Ending Account Value on individual account page takes precedence over summary table
                if from_account_page or not entry["ending_from_acct_page"]:
                    entry["ending_value"] = ending_val
                    if from_account_page:
                        entry["ending_from_acct_page"] = True
            return entry

        # Regexes for Fidelity account numbers
        # Strict standalone pattern (used in Portfolio Summary tables without "Account #" prefix)
        acct_num_table_re = re.compile(
            r"\b([A-Z]\d{2}-\d{6}|\d{3}-\d{6}|[A-Z]\d{8}|[X*]{2,5}[-]?[A-Z0-9]{4,6})\b"
        )
        # Explicit header pattern: "Account # Z28-539629", "Account # 123-456789", "Account Number: 123456789", "Account 111-111111"
        acct_header_re = re.compile(
            r"\bAccount\s*(?:#|Number|No\.?)?\s*:?\s*"
            r"([A-Z]\d{2}-\d{6}|\d{3}-\d{6}|[A-Z]\d{8}|[A-Z0-9]{2,5}-[A-Z0-9]{4,8}|[X*]{2,5}[-]?[A-Z0-9]{4,6}|\d{5,12})\b",
            re.IGNORECASE,
        )

        # 2a. Parse Portfolio Summary / Accounts Included in This Report (first 1-4 pages)
        portfolio_total_val: Decimal | None = None
        m_port = re.search(
            r"(?:Your\s+Portfolio\s+Value|Total\s+Portfolio\s+Value|Portfolio\s+Value(?:\s+as\s+of[^\n$]{0,35})?)\s*:?\s*\$?\s*([\d,]+\.\d{2})",
            first_pages_text,
            re.IGNORECASE,
        )
        if m_port:
            portfolio_total_val = parse_decimal(m_port.group(1))

        summary_page_indices: set[int] = set()
        for p_idx, txt in enumerate(page_texts[:4]):
            low = txt.lower()
            is_summary_page = (
                "accounts included in this report" in low
                or "portfolio summary" in low
                or "summary by account" in low
                or ("your portfolio value" in low and "holdings" not in low)
            )
            if not is_summary_page:
                continue

            # Detect whether table header has a "Change" column AFTER "Ending Value"
            change_after_ending = False
            for raw_l in txt.splitlines():
                l_low = raw_l.lower()
                if "ending" in l_low and "change" in l_low and l_low.find("change") > l_low.find("ending"):
                    change_after_ending = True
                    break

            lines = txt.splitlines()
            found_on_page = 0
            for l_idx, raw_line in enumerate(lines):
                line = _normalize_pdf_line(raw_line)
                if not line:
                    continue
                low_line = line.lower()
                if low_line.startswith(("total ", "subtotal", "portfolio total")):
                    continue

                m = acct_header_re.search(line) or acct_num_table_re.search(line)
                if not m:
                    continue
                acct_num = m.group(1)
                if not _is_valid_fidelity_acct_num(acct_num):
                    continue

                # Extract account name from prefix on same line, text between account # and amounts, or previous line
                prefix = re.sub(r"^\d+\s+", "", line[: m.start()]).strip()
                prefix = re.sub(r"(?i)\bAccount\s*(?:#|Number|No\.?)?\s*:?$", "", prefix).strip()
                cand_name = _clean_account_name(prefix)
                tail = line[m.end() :]
                if not cand_name:
                    m_first_money = re.search(r"[-+]?\$?[\d,]+\.\d{2}", tail)
                    between = tail[: m_first_money.start()].strip() if m_first_money else tail.strip()
                    cand_name = _clean_account_name(between)
                if not cand_name and l_idx > 0:
                    prev_clean = _clean_account_name(_normalize_pdf_line(lines[l_idx - 1]))
                    if prev_clean and not acct_num_table_re.search(lines[l_idx - 1]) and not acct_header_re.search(lines[l_idx - 1]):
                        cand_name = prev_clean

                # Extract dollar values after account number
                money_vals = re.findall(r"(?:[-+]?\$?[\d,]+\.\d{2})", tail)
                end_val: Decimal | None = None
                if money_vals:
                    if change_after_ending and len(money_vals) >= 3:
                        # Columns: Beginning | Ending | Change (or Beginning | Change | Ending -> check if last is signed change)
                        end_val = parse_decimal(money_vals[-2])
                    elif change_after_ending and len(money_vals) == 2:
                        end_val = parse_decimal(money_vals[0])
                    else:
                        # Standard Fidelity table: [Beginning Value,] Ending Value
                        end_val = parse_decimal(money_vals[-1])

                if _register_account(acct_num, cand_name, end_val, from_account_page=False):
                    found_on_page += 1

            # Mark as a portfolio summary page (to skip holdings/activity parsing on it) if it had portfolio summary headers
            # and no individual Holdings/Activity section
            if (
                "portfolio summary" in low
                or "accounts included in this report" in low
                or found_on_page >= 2
            ) and not re.search(r"(?m)^\s*(?:Your\s+|Account\s+)?(?:Holdings|Activity)\b", txt):
                summary_page_indices.add(p_idx)

        # 3. Holdings & Activity parsing helpers
        section_asset_class = {
            "core account": "Cash / Money Market",
            "core position": "Cash / Money Market",
            "mutual funds": "Equity / ETF",
            "bond funds": "Bonds / Fixed Income",
            "short-term funds": "Cash / Money Market",
            "money market": "Cash / Money Market",
            "money market funds": "Cash / Money Market",
            "exchange traded products": "US Equity / Index",
            "exchange traded funds": "US Equity / Index",
            "etfs": "US Equity / Index",
            "stocks": "Equity / ETF",
            "common stock": "Equity / ETF",
            "common stocks": "Equity / ETF",
            "preferred stock": "Equity / ETF",
            "preferred stocks": "Equity / ETF",
            "bonds": "Bonds / Fixed Income",
            "fixed income": "Bonds / Fixed Income",
            "asset backed securities": "Bonds / Fixed Income",
            "corporate bonds": "Bonds / Fixed Income",
            "municipal bonds": "Bonds / Fixed Income",
            "other bonds": "Bonds / Fixed Income",
            "us treasury/agency securities": "Bonds / Fixed Income",
            "u.s. treasury/agency securities": "Bonds / Fixed Income",
            "cds": "Bonds / Fixed Income",
            "certificates of deposit": "Bonds / Fixed Income",
            "investment options": "Target Date Fund",
            "other": "Equity / ETF",
        }

        holdings_skip_prefixes = (
            "total ",
            "subtotal",
            "description ",
            "cusip:",
            "isin:",
            "sedol:",
            "int. ",
            "fixed coupon",
            "semi-annual",
            "based on ",
            "ltp partnership",
            "unconfirmed est",
            "percent of",
            "ending market",
            "beginning market",
            "accrued interest",
            "*** sample",
            "for informational",
            "investment report",
            "account ",
            "holdings",
            "page ",
            "est. ",
            "price ",
            "cost basis",
            "unrealized",
            "trade executed",
            "all positions",
            "t third party",
            "moody",
            "s&p ",
            "call date",
            "next call",
            "ytm ",
        )

        # Numeric or placeholder token in Fidelity holdings tables
        num_token_re = re.compile(
            r"^(?:[-+]?\$?[-+]?[\d,]+\.\d+[%A-Za-z]?|unknown[A-Za-z]?|n/?a[A-Za-z]?|[—–\-])$",
            re.IGNORECASE,
        )
        ticker_paren_re = re.compile(r"\(([A-Z]{1,6}(?:\.[A-Z])?)\)")
        cusip_re = re.compile(r"CUSIP:\s*([A-Z0-9]{7,9})", re.IGNORECASE)

        def _strip_num_token(tok: str) -> str:
            t = tok.strip()
            if t.lower().startswith(("unknown", "n/a")) or t.lower() == "na" or t in ("—", "–", "-"):
                return ""
            return re.sub(r"[A-Za-z%]+$", "", t).strip()

        def _make_short_symbol(desc: str) -> str:
            words = re.findall(r"[A-Za-z0-9]+", desc.upper())
            if not words:
                return "HOLDING"
            if len(words[0]) <= 6 and len(words) >= 2 and words[1].isdigit():
                return f"{words[0]}{words[1]}"[:12]
            return "".join(w[:3] for w in words[:3])[:10]

        def _matches_qty_price_val(qty: Decimal | None, price: Decimal | None, val: Decimal | None, is_bond: bool) -> bool:
            if qty is None or price is None or val is None or val <= 0 or qty <= 0 or price <= 0:
                return False
            prod = qty * price
            tol = max(Decimal("1.50"), abs(val) * Decimal("0.03"))
            if abs(prod - val) <= tol:
                return True
            if is_bond and abs((prod / Decimal("100")) - val) <= tol:
                return True
            return False

        def _extract_holding_numbers(
            trailing_nums: list[str],
            has_beginning_val: bool,
            is_529: bool,
            is_bond: bool,
        ) -> tuple[Decimal | None, Decimal | None, Decimal | None, Decimal | None, Decimal | None]:
            def _at_offset(off: int) -> tuple[Decimal | None, Decimal | None, Decimal | None, Decimal | None, Decimal | None]:
                if len(trailing_nums) < off + 3:
                    return (None, None, None, None, None)
                qty = _parse_precise_decimal(_strip_num_token(trailing_nums[off]), places=6)
                price = _parse_precise_decimal(_strip_num_token(trailing_nums[off + 1]), places=4)
                val = parse_decimal(_strip_num_token(trailing_nums[off + 2]))
                cb = parse_decimal(_strip_num_token(trailing_nums[off + 3])) if len(trailing_nums) >= off + 4 else None
                gl = parse_decimal(_strip_num_token(trailing_nums[off + 4])) if len(trailing_nums) >= off + 5 else None
                return (qty, price, val, cb, gl)

            # 529 table: Description | Percent% | Quantity | Unit Price | Ending Value
            if is_529 and len(trailing_nums) >= 4:
                q1, p1, v1, _, _ = _at_offset(1)
                if v1 is not None and v1 != 0:
                    return (q1, p1, v1, None, None)

            default_off = 1 if has_beginning_val and len(trailing_nums) >= 4 else 0
            alt_off = 0 if default_off == 1 else (1 if len(trailing_nums) >= 4 else None)

            primary = _at_offset(default_off)
            if _matches_qty_price_val(primary[0], primary[1], primary[2], is_bond):
                return primary

            if alt_off is not None:
                alt = _at_offset(alt_off)
                if _matches_qty_price_val(alt[0], alt[1], alt[2], is_bond):
                    return alt

            return primary

        # Activity subsection classification
        _SKIP_ACTIVITY_SUBS = (
            "trades pending settlement",
            "pending activity",
            "daily additions and subtractions",
            "core fund activity",
            "core account activity",
            "margin activity",
            "margin interest",
            "estimated cash flow",
            "option activity summary",
        )

        # (keywords, canonical_subsection, suggested_category, default_outflow_if_unsigned)
        _ACTIVITY_SUB_RULES: list[tuple[tuple[str, ...], str, str | None, bool]] = [
            (("securities bought & sold", "securities bought and sold", "purchases and sales", "purchases & sales"), "trades", "Internal Trade", False),
            (("securities transferred in", "securities transferred out", "transfers between", "transfers in", "transfers out", "account transfers"), "transfers", "Internal Transfer", False),
            (("dividends, interest & other income", "dividends, interest and other income", "dividends & interest", "dividends and interest", "taxable dividends", "tax-exempt dividends"), "income", "Interest & Dividends", False),
            (("deposits & withdrawals", "deposits and withdrawals", "electronic funds transfer"), "dep_with", "Investments & Contributions", False),
            (("deposits", "contributions", "employer contributions", "employee contributions"), "deposits", "Investments & Contributions", False),
            (("withdrawals", "distributions"), "withdrawals", "Investments & Contributions", True),
            (("fees and charges", "fees & charges", "account fees", "advisor fees", "management fees"), "fees", "Fees & Charges", True),
            (("taxes withheld", "tax withholding", "federal tax", "state tax"), "taxes", "Taxes", True),
            (("debit card activity", "debit card", "bill payments", "billpay", "bill pay", "checking activity", "checkwriting", "checks paid", "atm activity"), "cash_spend", None, True),
            (("exchanges in", "exchanges out", "reinvestments"), "trades", "Internal Trade", False),
            (("other activity", "miscellaneous activity", "other additions", "other subtractions"), "other", None, False),
        ]

        def _match_activity_subsection(line_low: str) -> tuple[str, str | None, bool, bool] | None:
            """Return (sub_key, suggested_cat, default_outflow, should_skip) if line is an activity subsection heading."""
            clean = re.sub(r"\s*\(continued\)\s*$", "", line_low).strip(" :-–—")
            if len(clean) > 65:
                return None
            for skip_kw in _SKIP_ACTIVITY_SUBS:
                if clean == skip_kw or clean.startswith(skip_kw):
                    return (skip_kw, None, False, True)
            for kws, sub_key, cat, def_out in _ACTIVITY_SUB_RULES:
                for kw in kws:
                    if clean == kw or clean.startswith(kw + " ") or clean.startswith(kw + ":"):
                        return (sub_key, cat, def_out, False)
            return None

        # Activity dated row regex (MM/DD or MM/DD/YY or MM/DD/YYYY at start)
        act_date_prefix_re = re.compile(r"^(?P<date>\d{1,2}/\d{1,2}(?:/\d{2,4})?)\s+(?P<rest>.+)$")
        act_amount_end_re = re.compile(r"(?P<amt>[-+]?\(?\$?[-+]?[\d,]+\.\d{2}\)?)\s*$")
        # Detects a 2-column side-by-side dated line (e.g., "07/02 Deposit $500.00 07/05 Withdrawal -$100.00")
        act_two_col_re = re.compile(
            r"^(?P<left>\d{1,2}/\d{1,2}(?:/\d{2,4})?\s+.+?[-+]?\(?\$?[-+]?[\d,]+\.\d{2}\)?)\s+(?P<right>\d{1,2}/\d{1,2}(?:/\d{2,4})?\s+.+?[-+]?\(?\$?[-+]?[\d,]+\.\d{2}\)?)\s*$"
        )

        act_skip_desc_substrings = (
            "total ",
            "subtotal",
            "net ",
            "settlement date",
            "trade date",
            "security name",
            "transaction type",
            "transaction cost",
            "total cost basis",
            "beginning balance",
            "ending balance",
            "opening balance",
            "closing balance",
            "page ",
            "for informational",
            "account #",
            "account number",
        )

        def _strip_acct_header_from_line(line: str) -> str:
            return re.sub(acct_header_re, "", line).strip()

        def _detect_page_account(lines: list[str]) -> dict[str, object] | None:
            """Scan ALL lines of a page for an individual account header (top-right 'Account # <num>' + name below it)."""
            for l_i, raw_l in enumerate(lines):
                line = _normalize_pdf_line(raw_l)
                if not line:
                    continue
                m = acct_header_re.search(line)
                if not m:
                    continue
                acct_num = m.group(1)
                if not _is_valid_fidelity_acct_num(acct_num):
                    continue

                # 1) Check text on the SAME line immediately after the account number (e.g. "Account # Z28-539629 Rollover IRA")
                same_line_after = _clean_account_name(line[m.end() :])
                # 2) Check the line directly BELOW "Account # <num>" (Fidelity standard top-right format)
                next_line_name = ""
                for offset in (1, 2):
                    if l_i + offset >= len(lines):
                        break
                    cand_raw = _normalize_pdf_line(lines[l_i + offset])
                    if not cand_raw:
                        continue
                    # Stop if the next line starts another Account # or holdings table column header
                    if acct_header_re.search(cand_raw):
                        break
                    cleaned = _clean_account_name(cand_raw)
                    if cleaned:
                        next_line_name = cleaned
                        break

                best_name = (
                    next_line_name
                    if _name_quality_score(next_line_name) >= _name_quality_score(same_line_after)
                    else same_line_after
                )
                reg = _register_account(acct_num, best_name, from_account_page=True)
                if reg is not None:
                    return reg
            return None

        # 4. Walk ALL pages to parse per-account summary balance, holdings, and activity transactions
        all_holdings: list[ParsedHolding] = []
        all_transactions: list[ParsedTransaction] = []
        current_acct: dict[str, object] | None = None
        active_mode: str | None = None  # "holdings" | "activity" | None
        # Carry section state across continuation pages for the same account
        current_holding_class = "Equity / ETF"
        holdings_has_beginning_val = False
        current_act_sub = "other"
        current_act_cat: str | None = None
        current_act_default_outflow = False
        current_act_skip = False

        for p_idx, txt in enumerate(page_texts):
            if not txt.strip():
                continue
            if p_idx in summary_page_indices:
                continue
            low = txt.lower()

            # Skip legal/boilerplate/projection pages
            if (
                "additional information and endnotes" in low
                or "information about your fidelity statement" in low
                or "estimated cash flow" in low
                or "welcome to your new fidelity statement" in low
                or "glossary of terms" in low
            ):
                continue

            lines = txt.splitlines()
            page_acct = _detect_page_account(lines)
            if page_acct is not None:
                if current_acct is None or page_acct["account_num"] != current_acct["account_num"]:
                    # Switched to a new individual account — reset section state
                    current_acct = page_acct
                    active_mode = None
                    current_holding_class = "Equity / ETF"
                    holdings_has_beginning_val = False
                    current_act_sub = "other"
                    current_act_cat = None
                    current_act_default_outflow = False
                    current_act_skip = False

            if current_acct is None:
                continue

            # Capture authoritative per-account Ending Account Value / Account Value
            m_val = re.search(
                r"(?:Ending\s+Account\s+Value|Account\s+Value:|Total\s+Account\s+Value|Ending\s+Value\s+on\s+[A-Za-z]+\s+\d{1,2},?\s+20\d{2})\s*\$?\s*([\d,]+\.\d{2})",
                txt,
                re.IGNORECASE,
            )
            if m_val:
                val = parse_decimal(m_val.group(1))
                if val is not None:
                    current_acct["ending_value"] = val
                    current_acct["ending_from_acct_page"] = True

            is_529_acct = (
                "education" in str(current_acct.get("name", "")).lower()
                or "529" in str(current_acct.get("name", "")).lower()
                or "percent of total value" in low
            )

            # Section-aware line walk on this page (handles Holdings, Activity, or both on one page)
            pending_desc_parts: list[str] = []
            pending_cusip: str | None = None
            pending_tx_date: date | None = None
            pending_tx_parts: list[str] = []

            def _emit_activity_tx(dt: date, desc_raw: str, amt_str: str) -> None:
                nonlocal current_acct
                if current_acct is None or current_act_skip:
                    return
                amt = parse_decimal(amt_str)
                if amt is None or amt == 0:
                    return
                desc = re.sub(r"\s+", " ", desc_raw).strip(" -–—:*")
                if len(desc) < 2:
                    return
                desc_low = desc.lower()
                if any(desc_low.startswith(sk) for sk in act_skip_desc_substrings):
                    return
                if any(sk in desc_low for sk in ("total securities", "total dividends", "total deposits", "total withdrawals", "total fees", "total taxes", "total activity", "subtotal")):
                    return

                # Normalize sign when subsection lists outflows as unsigned positive values
                explicit_sign = amt_str.strip().startswith(("-", "+", "("))
                if not explicit_sign and amt > 0:
                    if current_act_default_outflow and not any(
                        k in desc_low for k in ("credit", "refund", "reversal", "deposit", "dividend", "interest", "sold", "received")
                    ):
                        amt = -amt
                    elif current_act_sub == "trades" and any(k in desc_low for k in ("you bought", "reinvestment", "bought")):
                        amt = -amt
                    elif current_act_sub == "dep_with" and any(k in desc_low for k in ("withdrawal", "debit", "transfer out", "distribution", "check paid")):
                        amt = -amt

                # Determine suggested category cleanly (override with specific keywords if needed)
                suggested = current_act_cat
                if any(k in desc_low for k in ("you bought", "you sold", "reinvestment", "exchange in", "exchange out")):
                    suggested = "Internal Trade"
                elif any(k in desc_low for k in ("dividend", "interest", "capital gain", "return of capital", "royalty")):
                    suggested = "Interest & Dividends"
                elif any(k in desc_low for k in ("electronic funds transfer", "direct deposit", "contribution", "wire transfer", "funds received")):
                    suggested = "Investments & Contributions"
                elif any(k in desc_low for k in ("trans. from", "trans. to", "transfer from", "transfer to", "journaled")):
                    suggested = "Internal Transfer"
                elif any(k in desc_low for k in ("advisory fee", "account fee", "service fee", "maintenance fee")):
                    suggested = "Fees & Charges"
                elif "tax withheld" in desc_low or "withholding" in desc_low:
                    suggested = "Taxes"

                all_transactions.append(
                    ParsedTransaction(
                        posted_date=dt,
                        amount=amt.quantize(Decimal("0.01")),
                        raw_description=desc[:240],
                        merchant_name=clean_merchant_name(desc),
                        currency="USD",
                        suggested_category=suggested,
                        account_mask=str(current_acct["mask"]),
                    )
                )

            def _process_activity_segment(seg: str) -> None:
                nonlocal pending_tx_date, pending_tx_parts
                seg = seg.strip()
                if not seg or current_act_skip:
                    return
                seg_low = seg.lower()
                if any(seg_low.startswith(sk) for sk in act_skip_desc_substrings):
                    pending_tx_date = None
                    pending_tx_parts.clear()
                    return

                m_start = act_date_prefix_re.match(seg)
                if m_start:
                    # Flush any stale pending partial row
                    pending_tx_date = None
                    pending_tx_parts.clear()
                    dt = _infer_pdf_date(m_start.group("date"), snap_date)
                    if not dt:
                        return
                    rest = m_start.group("rest").strip()
                    # Strip optional second date (Trade Date + Settlement Date)
                    rest = re.sub(r"^\d{1,2}/\d{1,2}(?:/\d{2,4})?\s+", "", rest).strip()
                    m_amt = act_amount_end_re.search(rest)
                    if m_amt:
                        amt_str = m_amt.group("amt")
                        before_amt = rest[: m_amt.start()].strip()
                        # In trade rows (Qty, Price, CostBasis, TxCost before Amount), strip trailing pure numeric columns
                        # while keeping description + ticker + action readable
                        if current_act_sub == "trades":
                            toks = before_amt.split()
                            while toks and num_token_re.match(toks[-1]):
                                toks.pop()
                            before_amt = " ".join(toks).strip() or before_amt
                        _emit_activity_tx(dt, before_amt, amt_str)
                    else:
                        # Wrapped row: date & start of description on line 1, amount on line 2
                        if not re.search(r"(?i)\b(?:n/a|unknown)$", rest):
                            pending_tx_date = dt
                            pending_tx_parts.append(rest)
                elif pending_tx_date is not None:
                    # Continuation line of a wrapped Activity row
                    m_amt = act_amount_end_re.search(seg)
                    if m_amt:
                        amt_str = m_amt.group("amt")
                        before_amt = seg[: m_amt.start()].strip()
                        if current_act_sub == "trades":
                            toks = before_amt.split()
                            while toks and num_token_re.match(toks[-1]):
                                toks.pop()
                            before_amt = " ".join(toks).strip()
                        combined = " ".join(p for p in (*pending_tx_parts, before_amt) if p)
                        _emit_activity_tx(pending_tx_date, combined, amt_str)
                        pending_tx_date = None
                        pending_tx_parts.clear()
                    elif len(seg) <= 95 and not seg.endswith(".") and len(pending_tx_parts) < 3:
                        pending_tx_parts.append(seg)
                    else:
                        pending_tx_date = None
                        pending_tx_parts.clear()

            for raw_l in lines:
                raw = _normalize_pdf_line(raw_l)
                if not raw:
                    continue
                # Strip top-right "Account # ..." if merged on same line as a section title (e.g. "Holdings Account # Z28-539629")
                heading_cand = _strip_acct_header_from_line(raw)
                h_low = heading_cand.lower()
                low_line = raw.lower()

                # Stop at endnotes
                if low_line.startswith("a investments such as") or low_line.startswith("additional information"):
                    pending_desc_parts.clear()
                    pending_tx_date = None
                    pending_tx_parts.clear()
                    break

                # Check section switches: Holdings vs Activity
                if re.fullmatch(r"(?:your\s+|account\s+)?holdings(?:\s*\(continued\))?", h_low):
                    active_mode = "holdings"
                    pending_desc_parts.clear()
                    pending_tx_date = None
                    pending_tx_parts.clear()
                    continue

                if re.fullmatch(r"(?:account\s+)?activity(?:\s*\(continued\))?", h_low):
                    active_mode = "activity"
                    pending_desc_parts.clear()
                    pending_tx_date = None
                    pending_tx_parts.clear()
                    continue

                # Also detect Activity subsection headings directly (even on combined Account Summary + Activity pages)
                sub_match = _match_activity_subsection(h_low)
                if sub_match is not None and active_mode != "holdings":
                    active_mode = "activity"
                    current_act_sub, current_act_cat, current_act_default_outflow, current_act_skip = sub_match
                    pending_tx_date = None
                    pending_tx_parts.clear()
                    continue

                # If currently in Holdings, switching to a clear Activity subsection (like "Securities Bought & Sold") switches mode
                if sub_match is not None and active_mode == "holdings" and sub_match[0] in ("trades", "income", "dep_with", "deposits", "withdrawals", "fees", "taxes", "cash_spend"):
                    active_mode = "activity"
                    current_act_sub, current_act_cat, current_act_default_outflow, current_act_skip = sub_match
                    pending_desc_parts.clear()
                    pending_tx_date = None
                    pending_tx_parts.clear()
                    continue

                # Check Holdings sub-section heading (e.g. "Core Account", "Mutual Funds", "Stocks", "Bonds", "Exchange Traded Products")
                clean_sec = re.sub(r"\s*\(.*?\)\s*$", "", h_low).strip()
                if clean_sec in section_asset_class and active_mode != "activity":
                    active_mode = "holdings"
                    current_holding_class = section_asset_class[clean_sec]
                    pending_desc_parts.clear()
                    continue

                # Skip pure Account # header lines or the account name line directly below it
                if acct_header_re.search(raw) and len(heading_cand) < 4:
                    continue
                if current_acct.get("name") and raw.lower() == str(current_acct["name"]).lower():
                    continue

                # ---- HOLDINGS MODE ----
                if active_mode == "holdings":
                    # Detect column layout from Holdings table header row
                    if "quantity" in low_line and ("price" in low_line or "market value" in low_line or "ending" in low_line):
                        if "beginning" in low_line and low_line.find("beginning") < low_line.find("quantity"):
                            holdings_has_beginning_val = True
                        elif "beginning" not in low_line:
                            holdings_has_beginning_val = False
                        pending_desc_parts.clear()
                        continue

                    if (
                        low_line.startswith("total holdings")
                        or low_line.startswith("total value ")
                        or low_line == "total value"
                        or low_line.startswith("total account value")
                        or low_line.startswith("contribution elections")
                    ):
                        # Capture Total Holdings as fallback ending value if account has none yet
                        if low_line.startswith(("total holdings", "total account value", "total value")):
                            m_th = re.findall(r"\$?([\d,]+\.\d{2})", raw)
                            if m_th and current_acct.get("ending_value") is None:
                                v_th = parse_decimal(m_th[-1])
                                if v_th is not None:
                                    current_acct["ending_value"] = v_th
                        pending_desc_parts.clear()
                        pending_cusip = None
                        continue

                    # Capture CUSIP on continuation line for bond holdings
                    m_cusip = cusip_re.search(raw)
                    if m_cusip:
                        pending_cusip = m_cusip.group(1).upper()
                        if (
                            all_holdings
                            and all_holdings[-1].account_mask == str(current_acct["mask"])
                            and all_holdings[-1].asset_class == "Bonds / Fixed Income"
                            and not ticker_paren_re.search(all_holdings[-1].description)
                        ):
                            all_holdings[-1].symbol = pending_cusip
                            pending_cusip = None
                        continue

                    if any(low_line.startswith(p) for p in holdings_skip_prefixes) or low_line.startswith(("—", "- ")):
                        if low_line.startswith(("total ", "subtotal")):
                            pending_desc_parts.clear()
                        continue

                    if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{2,4}", raw):
                        continue

                    tokens = raw.split()
                    trailing_nums: list[str] = []
                    idx = len(tokens) - 1
                    while idx >= 0 and num_token_re.match(tokens[idx]):
                        trailing_nums.insert(0, tokens[idx])
                        idx -= 1

                    if len(trailing_nums) >= 3:
                        desc_part = " ".join(tokens[: idx + 1]).strip()
                        desc_part = re.sub(r"^M\s+", "", desc_part).strip()
                        desc_part = re.sub(r"\s+\d{1,2}/\d{1,2}/\d{2,4}$", "", desc_part).strip()
                        full_desc = re.sub(
                            r"\s+", " ", " ".join(p for p in (*pending_desc_parts, desc_part) if p)
                        ).strip()
                        pending_desc_parts.clear()
                        if not full_desc:
                            continue
                        if full_desc.lower().startswith(("total ", "subtotal", "beginning ", "ending ")):
                            continue

                        is_bond_row = current_holding_class == "Bonds / Fixed Income" or bool(re.search(r"\b\d+\.\d+%\s+\d{2}/\d{2}/\d{2,4}", raw))
                        qty, price, val, cost_basis, gain_loss = _extract_holding_numbers(
                            trailing_nums,
                            has_beginning_val=holdings_has_beginning_val,
                            is_529=is_529_acct,
                            is_bond=is_bond_row,
                        )
                        if val is None or val == 0:
                            continue
                        if gain_loss is not None and abs(gain_loss) >= Decimal("999999.00"):
                            gain_loss = None
                        if gain_loss is None and cost_basis is not None:
                            gain_loss = (val - cost_basis).quantize(Decimal("0.01"))
                        gain_loss_pct: Decimal | None = None
                        if gain_loss is not None and cost_basis and cost_basis > 0:
                            gain_loss_pct = (gain_loss / cost_basis * Decimal("100")).quantize(Decimal("0.01"))

                        m_tick = ticker_paren_re.search(full_desc)
                        if m_tick:
                            symbol = m_tick.group(1).upper()
                        elif pending_cusip:
                            symbol = pending_cusip
                            pending_cusip = None
                        else:
                            symbol = _make_short_symbol(full_desc)

                        asset_class = _classify_asset_class(symbol, full_desc)
                        if asset_class == "Equity / ETF" and current_holding_class != "Equity / ETF":
                            asset_class = current_holding_class

                        all_holdings.append(
                            ParsedHolding(
                                symbol=symbol,
                                description=full_desc[:200],
                                current_value=val.quantize(Decimal("0.01")),
                                quantity=qty,
                                last_price=price,
                                cost_basis=cost_basis,
                                total_gain_loss=gain_loss,
                                total_gain_loss_pct=gain_loss_pct,
                                asset_class=asset_class,
                                currency="USD",
                                account_mask=str(current_acct["mask"]),
                                account_name=str(current_acct["name"] or f"Fidelity {current_acct['mask']}"),
                            )
                        )
                    else:
                        if len(raw) <= 95 and not raw.endswith(".") and not low_line.startswith("http"):
                            cleaned = re.sub(r"^M\s+", "", raw).strip()
                            if cleaned and not acct_header_re.search(cleaned):
                                pending_desc_parts.append(cleaned)
                                if len(pending_desc_parts) > 3:
                                    pending_desc_parts = pending_desc_parts[-3:]

                # ---- ACTIVITY MODE ----
                elif active_mode == "activity":
                    if current_act_skip:
                        continue
                    # Handle 2-column side-by-side rows (e.g. Deposits on left, Withdrawals on right)
                    m_two = act_two_col_re.match(raw)
                    if m_two:
                        _process_activity_segment(m_two.group("left"))
                        _process_activity_segment(m_two.group("right"))
                    else:
                        _process_activity_segment(raw)

        # 5. Fallback if NO individual accounts were discovered at all
        ending_balance: Decimal | None = None
        if not accounts_meta:
            bal_patterns = [
                r"Ending\s+Account\s+Value\s*\$?\s*([\d,]+\.\d{2})",
                r"Ending\s+Value\s*(?:on\s+[A-Za-z]+\s+\d{1,2},?\s+20\d{2})?\s*\$?\s*([\d,]+\.\d{2})",
                r"Total\s+Account\s+Value\s*\$?\s*([\d,]+\.\d{2})",
                r"Your\s+Portfolio\s+Value\s*\$?\s*([\d,]+\.\d{2})",
            ]
            for pat in bal_patterns:
                m = re.search(pat, first_pages_text, re.IGNORECASE)
                if m:
                    ending_balance = parse_decimal(m.group(1))
                    if ending_balance is not None:
                        break
            mask_match = re.search(r"Account(?:\s+Number|#)?\s*[:\-]?\s*[A-Z0-9\-]*?(\d{4})\b", first_pages_text, re.IGNORECASE)
            single_mask = mask_match.group(1) if mask_match else None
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
                account_mask=single_mask,
                transactions=[],
                holdings=[],
                account_summaries=[],
                ending_balance=ending_balance,
                balance_date=snap_date,
                warnings=warnings,
            )

        # 6. Build authoritative ParsedAccountSummary list (one per discovered account)
        account_summaries: list[ParsedAccountSummary] = []
        seen_masks: set[str] = set()
        for info in accounts_meta.values():
            m_str = str(info["mask"])
            if m_str in seen_masks:
                continue
            seen_masks.add(m_str)
            a_holdings = [h for h in all_holdings if h.account_mask == m_str]
            a_name = str(info["name"] or f"Fidelity {m_str}")
            h_sum = sum((h.current_value for h in a_holdings), Decimal("0.00"))
            auth_val = info.get("ending_value") if isinstance(info.get("ending_value"), Decimal) else None
            final_val = auth_val if auth_val is not None else (h_sum if h_sum > 0 else None)
            account_summaries.append(
                ParsedAccountSummary(
                    account_mask=m_str,
                    account_name=a_name,
                    account_type_hint=_infer_account_type(a_name),
                    ending_balance=final_val.quantize(Decimal("0.01")) if final_val is not None else None,
                    currency="USD",
                )
            )

        # Compute total portfolio ending value
        total_from_summaries = sum(
            (s.ending_balance for s in account_summaries if s.ending_balance is not None),
            Decimal("0.00"),
        )
        total_from_holdings = sum((h.current_value for h in all_holdings), Decimal("0.00"))
        if total_from_summaries > 0:
            ending_balance = total_from_summaries
        elif portfolio_total_val is not None and portfolio_total_val > 0:
            ending_balance = portfolio_total_val
        elif total_from_holdings > 0:
            ending_balance = total_from_holdings
        else:
            ending_balance = None

        if len(account_summaries) > 1:
            per_acct_notes = []
            for s in account_summaries:
                h_cnt = sum(1 for h in all_holdings if h.account_mask == s.account_mask)
                t_cnt = sum(1 for t in all_transactions if t.account_mask == s.account_mask)
                bal_txt = f"${s.ending_balance:,.2f}" if s.ending_balance is not None else "—"
                per_acct_notes.append(f"{s.account_name} (••••{s.account_mask}): {h_cnt} holdings, {t_cnt} txns, {bal_txt}")
            warnings.append(
                f"Detected {len(account_summaries)} Fidelity accounts in consolidated PDF (as of {snap_date.isoformat()}): "
                + "; ".join(per_acct_notes)
                + "."
            )
            warnings.append(
                "Each account's holdings, activity transactions, and ending balance will be saved separately under its matching Fidelity account by last-4."
            )
        else:
            only = account_summaries[0]
            warnings.append(
                f"Fidelity PDF parsed ({only.account_name} ••••{only.account_mask}, as of {snap_date.isoformat()}): "
                f"{len(all_holdings)} holding(s), {len(all_transactions)} transaction(s)."
            )

        if not all_holdings and not all_transactions:
            warnings.append(
                "Account balances were extracted, but no symbol-level holdings or activity rows matched this PDF layout. "
                "Export a Positions or Activity CSV from Fidelity for full detail."
            )

        return ParsedStatement(
            parser_name="fidelity_pdf",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint=account_summaries[0].account_type_hint if len(account_summaries) == 1 else "investment",
            account_mask=account_summaries[0].account_mask if len(account_summaries) == 1 else None,
            transactions=all_transactions,
            holdings=all_holdings,
            account_summaries=account_summaries,
            ending_balance=ending_balance.quantize(Decimal("0.01")) if ending_balance is not None else None,
            balance_date=snap_date,
            warnings=warnings,
        )
