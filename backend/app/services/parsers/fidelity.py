from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.services.parsers.base import (
    BaseStatementParser,
    ParsedStatement,
    ParsedTransaction,
    clean_merchant_name,
    parse_date_flexible,
    parse_decimal,
    read_csv_rows,
)


class FidelityParser(BaseStatementParser):
    """Parses Fidelity Activity/History CSV exports AND Fidelity Positions CSV exports.

    - Activity/History CSV: extracts transactions (deposits, dividends, card/cash-mgmt spend, buys/sells).
    - Positions CSV: sums Current Value across holdings to extract an accurate investment BalanceSnapshot.
    """

    name = "fidelity_csv"
    institution_preset = "fidelity"
    institution_name = "Fidelity"
    default_currency = "USD"

    def can_parse(self, filename: str, content: bytes, headers: list[str] | None = None) -> float:
        if not filename.lower().endswith(".csv"):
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
        if "fidelity" in filename.lower() and ({"run date", "action"}.issubset(hdrs) or "current value" in hdrs):
            return 0.94
        return 0.0

    def parse(self, filename: str, content: bytes) -> ParsedStatement:
        headers, rows = read_csv_rows(content)
        hdr_lower = {h.lower(): h for h in headers}

        # Handle Fidelity Positions CSV (balance snapshot only)
        if "current value" in hdr_lower and "run date" not in hdr_lower:
            total_value = Decimal("0.00")
            mask = None
            val_col = hdr_lower["current value"]
            acct_col = hdr_lower.get("account number")
            for row in rows:
                val = parse_decimal(row.get(val_col))
                if val is not None:
                    total_value += val
                if acct_col and row.get(acct_col) and not mask:
                    cleaned = row[acct_col].strip()
                    if len(cleaned) >= 4:
                        mask = cleaned[-4:]
            return ParsedStatement(
                parser_name="fidelity_positions_csv",
                institution_preset=self.institution_preset,
                institution_name=self.institution_name,
                currency="USD",
                account_type_hint="investment",
                account_mask=mask,
                transactions=[],
                ending_balance=total_value.quantize(Decimal("0.01")),
                balance_date=date.today(),
                warnings=["Fidelity Positions CSV parsed as an investment balance snapshot (0 ledger transactions)."],
            )

        # Handle Fidelity Activity / History CSV
        stmt = ParsedStatement(
            parser_name="fidelity_activity_csv",
            institution_preset=self.institution_preset,
            institution_name=self.institution_name,
            currency="USD",
            account_type_hint="investment",
        )
        date_col = hdr_lower.get("run date") or hdr_lower.get("date")
        action_col = hdr_lower.get("action")
        desc_col = hdr_lower.get("security description") or hdr_lower.get("description")
        sym_col = hdr_lower.get("symbol")
        amt_col = hdr_lower.get("amount ($)") or hdr_lower.get("amount")
        bal_col = hdr_lower.get("cash balance ($)") or hdr_lower.get("balance")
        acct_col = hdr_lower.get("account number") or hdr_lower.get("account")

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
            if "dividend" in low or "interest" in low:
                suggested = "Interest & Dividends"
            elif "electronic funds transfer" in low or "direct deposit" in low:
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
            stmt.ending_balance = latest_bal
            stmt.balance_date = latest_date
        return stmt
