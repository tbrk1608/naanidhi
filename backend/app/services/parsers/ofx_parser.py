from __future__ import annotations

import io
import re
from datetime import date

from ofxtools.Parser import OFXTree

from app.services.parsers.base import (
    BaseStatementParser,
    ParsedStatement,
    ParsedTransaction,
    clean_merchant_name,
    decode_text_bytes,
    parse_decimal,
)


class OfxQfxParser(BaseStatementParser):
    """Generic OFX / QFX parser supporting Chase, Amex, Capital One, Discover, and other banks."""

    name = "ofx_qfx"
    institution_preset = "custom"
    institution_name = "OFX / QFX Statement"
    default_currency = "USD"

    def can_parse(self, filename: str, content: bytes, headers: list[str] | None = None) -> float:
        lower = filename.lower()
        if lower.endswith((".ofx", ".qfx")):
            return 0.99
        head = decode_text_bytes(content[:500]).upper()
        if "<OFX>" in head or "OFXHEADER:" in head:
            return 0.96
        return 0.0

    def _parse_regex_fallback(self, content: bytes) -> ParsedStatement:
        text = decode_text_bytes(content)
        currency_m = re.search(r"<CURDEF>([A-Z]{3})", text)
        currency = currency_m.group(1) if currency_m else "USD"
        is_cc = "<CREDITCARDMSGSRSV1>" in text.upper() or "<CCSTMTRS>" in text.upper()

        stmt = ParsedStatement(
            parser_name="ofx_qfx_fallback",
            institution_preset="custom",
            institution_name="OFX / QFX Statement",
            currency=currency,
            account_type_hint="credit" if is_cc else "checking",
        )

        acct_m = re.search(r"<ACCTID>([^<\r\n]+)", text)
        if acct_m:
            acct_id = acct_m.group(1).strip()
            if len(acct_id) >= 4:
                stmt.account_mask = acct_id[-4:]

        bal_m = re.search(r"<LEDGERBAL>.*?<BALAMT>([^<\r\n]+)", text, re.DOTALL)
        if bal_m:
            bal = parse_decimal(bal_m.group(1))
            if bal is not None:
                stmt.ending_balance = abs(bal) if is_cc else bal
                stmt.balance_date = date.today()

        for block in re.findall(r"<STMTTRN>(.*?)</STMTTRN>", text, re.DOTALL | re.IGNORECASE):
            dt_m = re.search(r"<DTPOSTED>(\d{8})", block)
            amt_m = re.search(r"<TRNAMT>([^<\r\n]+)", block)
            name_m = re.search(r"<NAME>([^<\r\n]+)", block)
            memo_m = re.search(r"<MEMO>([^<\r\n]+)", block)
            fitid_m = re.search(r"<FITID>([^<\r\n]+)", block)
            if not dt_m or not amt_m:
                continue
            ymd = dt_m.group(1)
            posted = date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))
            amt = parse_decimal(amt_m.group(1))
            if amt is None:
                continue
            raw_desc = " ".join(
                p.strip() for p in (name_m.group(1) if name_m else "", memo_m.group(1) if memo_m else "") if p.strip()
            ) or "OFX Transaction"
            stmt.transactions.append(
                ParsedTransaction(
                    posted_date=posted,
                    amount=amt,
                    raw_description=raw_desc,
                    merchant_name=clean_merchant_name(raw_desc),
                    currency=currency,
                    external_id=fitid_m.group(1).strip() if fitid_m else None,
                    account_mask=stmt.account_mask,
                )
            )
        return stmt

    def parse(self, filename: str, content: bytes) -> ParsedStatement:
        try:
            tree = OFXTree()
            tree.parse(io.BytesIO(content))
            ofx = tree.convert()
            stmts = getattr(ofx, "statements", [])
            if not stmts:
                return self._parse_regex_fallback(content)
            s = stmts[0]
            currency = getattr(s, "curdef", None) or "USD"
            acct = getattr(s, "account", None)
            acct_id = getattr(acct, "acctid", None)
            mask = str(acct_id)[-4:] if acct_id and len(str(acct_id)) >= 4 else None
            acct_type_raw = str(getattr(acct, "accttype", "") or "").lower()
            is_cc = "credit" in s.__class__.__name__.lower() or "cc" in s.__class__.__name__.lower()
            acct_type = "credit" if is_cc else ("savings" if "sav" in acct_type_raw else "checking")

            parsed = ParsedStatement(
                parser_name="ofx_qfx",
                institution_preset="custom",
                institution_name="OFX / QFX Statement",
                currency=currency,
                account_type_hint=acct_type,
                account_mask=mask,
            )

            ledgerbal = getattr(s, "ledgerbal", None)
            if ledgerbal is not None and getattr(ledgerbal, "balamt", None) is not None:
                bal = parse_decimal(ledgerbal.balamt)
                if bal is not None:
                    parsed.ending_balance = abs(bal) if is_cc else bal
                    dtasof = getattr(ledgerbal, "dtasof", None)
                    parsed.balance_date = dtasof.date() if dtasof else date.today()

            for tx in getattr(s, "transactions", []) or []:
                dtposted = getattr(tx, "dtposted", None)
                amt = parse_decimal(getattr(tx, "trnamt", None))
                if not dtposted or amt is None:
                    continue
                name = getattr(tx, "name", "") or ""
                memo = getattr(tx, "memo", "") or ""
                raw_desc = " ".join(p.strip() for p in (name, memo) if p and p.strip()) or "OFX Transaction"
                parsed.transactions.append(
                    ParsedTransaction(
                        posted_date=dtposted.date(),
                        amount=amt,
                        raw_description=raw_desc,
                        merchant_name=clean_merchant_name(raw_desc),
                        currency=currency,
                        external_id=str(getattr(tx, "fitid", "") or "") or None,
                        account_mask=mask,
                    )
                )
            return parsed
        except Exception:
            return self._parse_regex_fallback(content)
