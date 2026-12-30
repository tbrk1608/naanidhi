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

        first_pages_text = "\n".join(page_texts[:3])

        # 1. Extract statement ending date (supports e.g. "July 1 – July 31, 2015", "Ending Value on ...")
        snap_date: date | None = None
        range_match = re.search(
            r"([A-Za-z]+\s+\d{1,2})\s*[–\-—to]+\s*([A-Za-z]+\s+\d{1,2},?\s+20\d{2})",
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

        # 2. Discover all accounts from "Accounts Included in This Report" (page 2+) and page headers
        acct_num_re = re.compile(r"\b([A-Z]\d{2}-\d{6}|\d{3}-\d{6}|[A-Z]\d{8})\b")
        accounts_meta: dict[str, dict[str, object]] = {}

        def _register_account(acct_num: str, raw_name: str = "", ending_val: Decimal | None = None) -> dict[str, object]:
            norm_num = acct_num.upper().strip()
            mask = re.sub(r"\D", "", norm_num)[-4:] or norm_num[-4:]
            entry = accounts_meta.get(norm_num)
            if not entry:
                entry = {
                    "account_num": norm_num,
                    "mask": mask,
                    "name": "",
                    "ending_value": None,
                }
                accounts_meta[norm_num] = entry
            clean_name = re.sub(r"\s+", " ", raw_name or "").strip(" -–—")
            if clean_name and (not entry["name"] or len(clean_name) > len(str(entry["name"]))):
                # Strip owner prefix like "John W. Doe - Individual TOD" -> "Individual TOD"
                if " - " in clean_name:
                    parts = [p.strip() for p in clean_name.split(" - ") if p.strip()]
                    entry["name"] = " - ".join(parts[1:]) if len(parts) >= 2 else clean_name
                else:
                    entry["name"] = clean_name
            if ending_val is not None:
                entry["ending_value"] = ending_val
            return entry

        # Parse "Accounts Included in This Report" summary lines
        for txt in page_texts[:4]:
            if "accounts included in this report" not in txt.lower():
                continue
            for line in txt.splitlines():
                m = acct_num_re.search(line)
                if not m:
                    continue
                acct_num = m.group(1)
                prefix = re.sub(r"^\d+\s+", "", line[: m.start()]).strip()
                money_vals = re.findall(r"\$?([\d,]+\.\d{2})", line[m.end() :])
                end_val = parse_decimal(money_vals[-1]) if money_vals else None
                _register_account(acct_num, prefix, end_val)

        # 3. Walk ALL pages to track owning account, ending account value, and extract holdings
        section_asset_class = {
            "core account": "Cash / Money Market",
            "mutual funds": "Equity / ETF",
            "bond funds": "Bonds / Fixed Income",
            "short-term funds": "Cash / Money Market",
            "exchange traded products": "US Equity / Index",
            "stocks": "Equity / ETF",
            "common stock": "Equity / ETF",
            "common stocks": "Equity / ETF",
            "preferred stock": "Equity / ETF",
            "preferred stocks": "Equity / ETF",
            "bonds": "Bonds / Fixed Income",
            "asset backed securities": "Bonds / Fixed Income",
            "corporate bonds": "Bonds / Fixed Income",
            "municipal bonds": "Bonds / Fixed Income",
            "other bonds": "Bonds / Fixed Income",
            "us treasury/agency securities": "Bonds / Fixed Income",
            "other": "Equity / ETF",
        }

        skip_line_prefixes = (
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
        )

        # Regex for a numeric token that may have Fidelity footnote superscripts (e.g. $7,536.91c, 203.15A, $10,000.00B)
        num_token_re = re.compile(r"^(?:[-+]?\$?[\d,]+\.\d+[%A-Za-z]?|unknown[A-Za-z]?|n/?a[A-Za-z]?|[—–\-])$", re.IGNORECASE)
        ticker_paren_re = re.compile(r"\(([A-Z]{2,6})\)")
        cusip_re = re.compile(r"CUSIP:\s*([A-Z0-9]{7,9})", re.IGNORECASE)

        def _strip_num_token(tok: str) -> str:
            t = tok.strip()
            if t.lower().startswith("unknown") or t.lower().startswith("n/a") or t.lower() == "na" or t in ("—", "–", "-"):
                return ""
            return re.sub(r"[A-Za-z%]+$", "", t).strip()

        def _make_short_symbol(desc: str) -> str:
            words = re.findall(r"[A-Za-z0-9]+", desc.upper())
            if not words:
                return "HOLDING"
            if len(words[0]) <= 6 and len(words) >= 2 and words[1].isdigit():
                return f"{words[0]}{words[1]}"[:12]
            return "".join(w[:3] for w in words[:3])[:10]

        def _parse_holdings_block(
            lines: list[str],
            acct_info: dict[str, object],
            is_529: bool = False,
        ) -> list[ParsedHolding]:
            parsed_rows: list[ParsedHolding] = []
            current_class = "Equity / ETF"
            pending_desc_parts: list[str] = []
            pending_cusip: str | None = None
            seen_holdings_header = False

            def _flush_pending_desc(row_text: str) -> str:
                combined = " ".join(p for p in (*pending_desc_parts, row_text) if p).strip()
                pending_desc_parts.clear()
                return re.sub(r"\s+", " ", combined)

            i = 0
            while i < len(lines):
                raw = lines[i].strip()
                low = raw.lower()
                i += 1
                if not raw:
                    continue

                # Stop at endnotes / grand totals / page footer
                if (
                    low.startswith("total holdings")
                    or low.startswith("total value ")
                    or low == "total value"
                    or low.startswith("a investments such as")
                    or low.startswith("estimated cash flow")
                    or low.startswith("additional information")
                    or low.startswith("contribution elections")
                ):
                    pending_desc_parts.clear()
                    pending_cusip = None
                    if low.startswith("a investments such as") or low.startswith("total holdings"):
                        break
                    continue

                # Capture CUSIP on continuation lines for the most recently parsed bond holding
                m_cusip = cusip_re.search(raw)
                if m_cusip:
                    pending_cusip = m_cusip.group(1).upper()
                    if parsed_rows and (
                        parsed_rows[-1].asset_class == "Bonds / Fixed Income"
                        and not ticker_paren_re.search(parsed_rows[-1].description)
                    ):
                        parsed_rows[-1].symbol = pending_cusip
                        pending_cusip = None
                    continue

                # Track holdings sub-sections
                clean_sec = re.sub(r"\s*\(.*?\)\s*$", "", low).strip()
                if clean_sec in section_asset_class:
                    current_class = section_asset_class[clean_sec]
                    pending_desc_parts.clear()
                    seen_holdings_header = True
                    continue

                if low.startswith("holdings"):
                    seen_holdings_header = True
                    pending_desc_parts.clear()
                    continue

                if any(low.startswith(p) for p in skip_line_prefixes) or low.startswith("—") or low.startswith("- "):
                    # Keep continuation of description? No, these are headers/totals/footnotes
                    if low.startswith("total ") or low.startswith("subtotal"):
                        pending_desc_parts.clear()
                    continue

                if not seen_holdings_header:
                    continue

                # Skip pure date/yield lines
                if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{2,4}", raw):
                    continue

                # Split line tokens to see if it ends with numeric holding columns
                tokens = raw.split()
                trailing_nums: list[str] = []
                idx = len(tokens) - 1
                while idx >= 0 and num_token_re.match(tokens[idx]):
                    trailing_nums.insert(0, tokens[idx])
                    idx -= 1

                # Need at least 3 trailing numeric columns (qty, price, ending_value) for a holding row
                if len(trailing_nums) >= 3:
                    desc_part = " ".join(tokens[: idx + 1]).strip()
                    # Strip leading single-letter margin flag "M "
                    desc_part = re.sub(r"^M\s+", "", desc_part).strip()
                    # Strip trailing maturity date MM/DD/YY(YY) before qty
                    desc_part = re.sub(r"\s+\d{1,2}/\d{1,2}/\d{2,4}$", "", desc_part).strip()
                    full_desc = _flush_pending_desc(desc_part)
                    if not full_desc:
                        continue
                    # Ignore bond/cash summary lines that slipped through
                    if full_desc.lower().startswith("total "):
                        continue

                    if is_529 and len(trailing_nums) >= 4:
                        # 529 table: Description | Percent% | Quantity | Unit Price | Ending Value
                        qty = _parse_precise_decimal(_strip_num_token(trailing_nums[1]), places=6)
                        price = _parse_precise_decimal(_strip_num_token(trailing_nums[2]), places=4)
                        val = parse_decimal(_strip_num_token(trailing_nums[3]))
                        cost_basis = None
                        gain_loss = None
                    else:
                        qty = _parse_precise_decimal(_strip_num_token(trailing_nums[0]), places=6)
                        price = _parse_precise_decimal(_strip_num_token(trailing_nums[1]), places=4)
                        val = parse_decimal(_strip_num_token(trailing_nums[2]))
                        cost_basis = (
                            parse_decimal(_strip_num_token(trailing_nums[3]))
                            if len(trailing_nums) >= 4
                            else None
                        )
                        gain_loss = (
                            parse_decimal(_strip_num_token(trailing_nums[4]))
                            if len(trailing_nums) >= 5
                            else None
                        )

                    if val is None or val == 0:
                        continue
                    # Guard against sanity-broken placeholder values like 999,999.99 on sample bonds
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
                    if asset_class == "Equity / ETF" and current_class != "Equity / ETF":
                        asset_class = current_class

                    parsed_rows.append(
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
                            account_mask=str(acct_info["mask"]),
                            account_name=str(acct_info["name"] or f"Fidelity {acct_info['mask']}"),
                        )
                    )
                else:
                    # Likely a wrapped security description line; buffer it (skip obvious prose)
                    if len(raw) <= 95 and not raw.endswith(".") and not low.startswith("http"):
                        cleaned = re.sub(r"^M\s+", "", raw).strip()
                        # Ignore standalone owner name header lines echoed in body
                        if not re.match(r"^(?:account\s+\d|john w\. doe)", cleaned, re.IGNORECASE):
                            pending_desc_parts.append(cleaned)
                            if len(pending_desc_parts) > 3:
                                pending_desc_parts = pending_desc_parts[-3:]

            return parsed_rows

        all_holdings: list[ParsedHolding] = []
        current_acct: dict[str, object] | None = None

        for p_idx, txt in enumerate(page_texts):
            if not txt.strip():
                continue
            low = txt.lower()

            # Skip portfolio-wide summary and legal endnote pages
            if (
                "portfolio summary" in low
                or "additional information and endnotes" in low
                or "information about your fidelity statement" in low
                or "estimated cash flow" in low
                or "welcome to your new fidelity statement" in low
            ):
                continue

            # Detect owning account from page header
            lines = txt.splitlines()
            page_acct: dict[str, object] | None = None
            for l_i, line in enumerate(lines[:15]):
                m = re.search(r"Account\s+([A-Z]\d{2}-\d{6}|\d{3}-\d{6}|[A-Z]\d{8})\b", line, re.IGNORECASE)
                if m:
                    acct_num = m.group(1)
                    next_line = lines[l_i + 1].strip() if l_i + 1 < len(lines) else ""
                    if next_line.lower().startswith(("account ", "holdings", "activity", "investment report")):
                        next_line = ""
                    page_acct = _register_account(acct_num, next_line)
                    break

            if page_acct is not None:
                current_acct = page_acct

            if current_acct is None:
                continue

            # Capture per-account Ending Account Value / Account Value
            m_val = re.search(
                r"(?:Ending Account Value|Account Value:)\s*\$?\s*([\d,]+\.\d{2})",
                txt,
                re.IGNORECASE,
            )
            if m_val:
                val = parse_decimal(m_val.group(1))
                if val is not None:
                    current_acct["ending_value"] = val

            # Skip Activity pages (transactions/trades/dividends)
            if re.search(r"(?m)^\s*Activity\b", txt):
                continue

            # Parse Holdings pages (and combined 529 Education Account summary+holdings page)
            has_holdings_section = bool(re.search(r"(?m)^\s*Holdings\b", txt))
            if has_holdings_section:
                is_529 = "education" in str(current_acct.get("name", "")).lower() or "percent of total value" in low
                page_holdings = _parse_holdings_block(lines, current_acct, is_529=is_529)
                all_holdings.extend(page_holdings)

        # Fallback: single-account PDF without "Account XXX-XXXXXX" headers
        ending_balance: Decimal | None = None
        if not accounts_meta:
            bal_patterns = [
                r"Ending Account Value\s*\$?\s*([\d,]+\.\d{2})",
                r"Ending Value\s*(?:on\s+[A-Za-z]+\s+\d{1,2},?\s+20\d{2})?\s*\$?\s*([\d,]+\.\d{2})",
                r"Total Account Value\s*\$?\s*([\d,]+\.\d{2})",
                r"Your Portfolio Value\s*\$?\s*([\d,]+\.\d{2})",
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
                ending_balance=ending_balance,
                balance_date=snap_date,
                warnings=warnings,
            )

        # Multi-account (or single-account with full header) result
        distinct_masks = sorted({h.account_mask for h in all_holdings if h.account_mask})
        all_acct_masks = sorted({str(info["mask"]) for info in accounts_meta.values()})
        effective_masks = distinct_masks or all_acct_masks

        # Compute total portfolio ending value
        total_from_meta = sum(
            (info["ending_value"] for info in accounts_meta.values() if isinstance(info.get("ending_value"), Decimal)),
            Decimal("0.00"),
        )
        total_from_holdings = sum((h.current_value for h in all_holdings), Decimal("0.00"))
        ending_balance = total_from_holdings if total_from_holdings > 0 else (total_from_meta if total_from_meta > 0 else None)

        if len(effective_masks) > 1:
            per_acct_summaries = []
            for info in accounts_meta.values():
                m_str = str(info["mask"])
                a_holdings = [h for h in all_holdings if h.account_mask == m_str]
                a_name = str(info["name"] or f"Fidelity {m_str}")
                a_val = sum((h.current_value for h in a_holdings), Decimal("0.00"))
                if a_val == 0 and isinstance(info.get("ending_value"), Decimal):
                    a_val = info["ending_value"]
                per_acct_summaries.append(f"{a_name} (••••{m_str}): {len(a_holdings)} holdings / ${a_val:,.2f}")
            warnings.append(
                f"Detected {len(effective_masks)} Fidelity accounts in consolidated PDF (as of {snap_date.isoformat()}): "
                + "; ".join(per_acct_summaries)
                + "."
            )
            warnings.append(
                "Holdings and balance snapshots will be created/updated separately under each matching Fidelity account by last-4."
            )
        else:
            only_mask = effective_masks[0]
            warnings.append(
                f"Fidelity PDF parsed: {len(all_holdings)} holding(s) for account ••••{only_mask} as of {snap_date.isoformat()}."
            )

        if not all_holdings:
            warnings.append(
                "No symbol-level holdings rows could be extracted from this PDF layout. "
                "Export a Positions CSV from Fidelity for full holdings."
            )

        return ParsedStatement(
            parser_name="fidelity_pdf",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint="investment",
            account_mask=effective_masks[0] if len(effective_masks) == 1 else None,
            transactions=[],
            holdings=all_holdings,
            ending_balance=ending_balance.quantize(Decimal("0.01")) if ending_balance is not None else None,
            balance_date=snap_date,
            warnings=warnings,
        )
