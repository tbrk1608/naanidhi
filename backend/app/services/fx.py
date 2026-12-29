from __future__ import annotations

from collections import deque
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from sqlalchemy import and_, desc, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Account, AppSetting, FxRate
from app.schemas import CurrencyItem

KNOWN_CURRENCY_META: dict[str, tuple[str, str]] = {
    "USD": ("US Dollar", "$"),
    "INR": ("Indian Rupee", "₹"),
    "EUR": ("Euro", "€"),
    "GBP": ("British Pound", "£"),
    "CAD": ("Canadian Dollar", "CA$"),
    "AUD": ("Australian Dollar", "A$"),
    "JPY": ("Japanese Yen", "¥"),
    "SGD": ("Singapore Dollar", "S$"),
    "AED": ("UAE Dirham", "د.إ"),
    "CHF": ("Swiss Franc", "CHF"),
    "MXN": ("Mexican Peso", "MX$"),
    "NZD": ("New Zealand Dollar", "NZ$"),
    "HKD": ("Hong Kong Dollar", "HK$"),
    "CNY": ("Chinese Yuan", "¥"),
    "SEK": ("Swedish Krona", "kr"),
    "NOK": ("Norwegian Krone", "kr"),
    "BRL": ("Brazilian Real", "R$"),
    "ZAR": ("South African Rand", "R"),
    "KRW": ("South Korean Won", "₩"),
    "PHP": ("Philippine Peso", "₱"),
}

DEFAULT_CURRENCIES: list[dict[str, str]] = [
    {"code": "USD", "name": "US Dollar", "symbol": "$"},
    {"code": "INR", "name": "Indian Rupee", "symbol": "₹"},
]


def _normalize_code(code: str) -> str:
    cleaned = (code or "").strip().upper()
    if len(cleaned) != 3 or not cleaned.isalpha():
        raise ValueError("Currency code must be exactly 3 letters (e.g. USD, EUR, GBP, CAD).")
    return cleaned


def _load_stored_currency_map(db: Session) -> dict[str, dict[str, str]]:
    row = db.get(AppSetting, "currencies")
    items = (row.value or {}).get("items") if row and isinstance(row.value, dict) else None
    result: dict[str, dict[str, str]] = {}
    if isinstance(items, list) and items:
        for item in items:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or "").strip().upper()
            if len(code) == 3 and code.isalpha():
                default_name, default_sym = KNOWN_CURRENCY_META.get(code, (code, code))
                result[code] = {
                    "code": code,
                    "name": str(item.get("name") or default_name).strip() or default_name,
                    "symbol": str(item.get("symbol") or default_sym).strip() or default_sym,
                }
    else:
        for d in DEFAULT_CURRENCIES:
            result[d["code"]] = dict(d)

    # Always guarantee USD exists as the base anchor currency
    if "USD" not in result:
        result = {"USD": {"code": "USD", "name": "US Dollar", "symbol": "$"}, **result}

    # Auto-include any currencies already referenced by accounts or fx_rates
    seen_codes: set[str] = set()
    for acc_curr in db.scalars(select(Account.currency).distinct()).all():
        if acc_curr:
            seen_codes.add(acc_curr.strip().upper())
    for base_c, quote_c in db.execute(select(FxRate.base_currency, FxRate.quote_currency).distinct()).all():
        if base_c:
            seen_codes.add(base_c.strip().upper())
        if quote_c:
            seen_codes.add(quote_c.strip().upper())

    for code in sorted(seen_codes):
        if len(code) == 3 and code.isalpha() and code not in result:
            default_name, default_sym = KNOWN_CURRENCY_META.get(code, (code, code))
            result[code] = {"code": code, "name": default_name, "symbol": default_sym}

    return result


def _save_stored_currency_map(db: Session, cmap: dict[str, dict[str, str]]) -> None:
    items = list(cmap.values())
    row = db.get(AppSetting, "currencies")
    if row:
        row.value = {"items": items}
    else:
        db.add(AppSetting(key="currencies", value={"items": items}))


def ensure_currency_registered(db: Session, code: str) -> None:
    norm = _normalize_code(code)
    cmap = _load_stored_currency_map(db)
    if norm not in cmap:
        default_name, default_sym = KNOWN_CURRENCY_META.get(norm, (norm, norm))
        cmap[norm] = {"code": norm, "name": default_name, "symbol": default_sym}
        _save_stored_currency_map(db, cmap)


def list_configured_currencies(db: Session) -> list[CurrencyItem]:
    cmap = _load_stored_currency_map(db)
    fx = FxConverter(db)
    out: list[CurrencyItem] = []
    for code, info in cmap.items():
        if code == "USD":
            latest_rate: Decimal | None = Decimal("1.000000")
            latest_dt: date | None = None
        else:
            latest_rate, latest_dt = fx.get_rate_with_date("USD", code)
        out.append(
            CurrencyItem(
                code=code,
                name=info["name"],
                symbol=info["symbol"],
                is_default=(code == "USD"),
                latest_rate_from_usd=latest_rate,
                latest_rate_date=latest_dt,
            )
        )
    return out


def upsert_configured_currency(
    db: Session,
    *,
    code: str,
    name: str = "",
    symbol: str = "",
    rate_from_usd: Decimal | None = None,
    rate_date: date | None = None,
) -> CurrencyItem:
    norm = _normalize_code(code)
    default_name, default_sym = KNOWN_CURRENCY_META.get(norm, (norm, norm))
    cmap = _load_stored_currency_map(db)
    existing = cmap.get(norm)
    final_name = name.strip() or (existing["name"] if existing else default_name)
    final_symbol = symbol.strip() or (existing["symbol"] if existing else default_sym)
    cmap[norm] = {"code": norm, "name": final_name, "symbol": final_symbol}
    _save_stored_currency_map(db, cmap)

    if rate_from_usd is not None and norm != "USD":
        eff_date = rate_date or date.today()
        fx_row = db.scalar(
            select(FxRate).where(
                and_(
                    FxRate.rate_date == eff_date,
                    FxRate.base_currency == "USD",
                    FxRate.quote_currency == norm,
                )
            )
        )
        if fx_row:
            fx_row.rate = rate_from_usd
            fx_row.source = "manual"
        else:
            db.add(
                FxRate(
                    rate_date=eff_date,
                    base_currency="USD",
                    quote_currency=norm,
                    rate=rate_from_usd,
                    source="manual",
                )
            )

    db.commit()
    for item in list_configured_currencies(db):
        if item.code == norm:
            return item
    return CurrencyItem(code=norm, name=final_name, symbol=final_symbol, is_default=(norm == "USD"))


def delete_configured_currency(db: Session, code: str) -> None:
    norm = _normalize_code(code)
    if norm == "USD":
        raise ValueError("USD is the base currency and cannot be removed.")

    in_use_account = db.scalar(select(Account).where(Account.currency == norm))
    if in_use_account:
        raise ValueError(
            f"Cannot remove {norm} because account '{in_use_account.name}' still uses it. "
            "Change or delete accounts using this currency first."
        )

    cmap = _load_stored_currency_map(db)
    if norm not in cmap:
        raise KeyError(f"Currency {norm} not found.")
    del cmap[norm]
    _save_stored_currency_map(db, cmap)

    # Also clear FX rates referencing the removed currency so it isn't auto-readded
    for r in db.scalars(
        select(FxRate).where((FxRate.base_currency == norm) | (FxRate.quote_currency == norm))
    ).all():
        db.delete(r)

    db.commit()


class FxConverter:
    """Offline universal currency converter backed by the local `fx_rates` table.

    Supports direct pairs, automatic inverse rates (1 / rate), and multi-hop
    cross-currency triangulation (e.g. EUR -> USD -> INR).
    """

    def __init__(self, db: Session):
        self.db = db
        self._rates: list[FxRate] = list(
            db.scalars(select(FxRate).order_by(desc(FxRate.rate_date))).all()
        )
        self._pair_rows: dict[tuple[str, str], list[FxRate]] = {}
        for row in self._rates:
            key = (row.base_currency.upper(), row.quote_currency.upper())
            self._pair_rows.setdefault(key, []).append(row)
        self._graph_cache: dict[date, dict[str, list[tuple[str, Decimal, date | None]]]] = {}

    def _pair_rate_on_date(self, base: str, quote: str, target: date) -> tuple[Decimal, date | None] | None:
        rows = self._pair_rows.get((base, quote))
        if rows:
            # Rows are ordered descending by rate_date
            for row in rows:
                if row.rate_date <= target:
                    return Decimal(row.rate), row.rate_date
            # Otherwise fall back to earliest recorded rate for this pair
            return Decimal(rows[-1].rate), rows[-1].rate_date
        if base == "USD" and quote == "INR":
            return Decimal(settings.default_usd_to_inr_rate), None
        return None

    def _build_graph(self, target: date) -> dict[str, list[tuple[str, Decimal, date | None]]]:
        cached = self._graph_cache.get(target)
        if cached is not None:
            return cached

        adj: dict[str, list[tuple[str, Decimal, date | None]]] = {}
        pairs = set(self._pair_rows.keys())
        pairs.add(("USD", "INR"))

        for base, quote in pairs:
            resolved = self._pair_rate_on_date(base, quote, target)
            if not resolved:
                continue
            rate, rdate = resolved
            if rate <= 0:
                continue
            adj.setdefault(base, []).append((quote, rate, rdate))
            adj.setdefault(quote, []).append((base, Decimal("1") / rate, rdate))

        self._graph_cache[target] = adj
        return adj

    def get_rate_with_date(
        self,
        from_currency: str,
        to_currency: str,
        on_date: date | None = None,
    ) -> tuple[Decimal | None, date | None]:
        src = (from_currency or "USD").upper()
        dst = (to_currency or "USD").upper()
        if src == dst:
            return Decimal("1"), on_date

        target = on_date or date.today()
        adj = self._build_graph(target)
        if src not in adj:
            return None, None

        visited: set[str] = {src}
        queue: deque[tuple[str, Decimal, date | None]] = deque([(src, Decimal("1"), None)])
        while queue:
            curr, mult, latest_dt = queue.popleft()
            for nxt, edge_rate, edge_dt in adj.get(curr, []):
                if nxt in visited:
                    continue
                next_mult = mult * edge_rate
                next_dt = edge_dt if (latest_dt is None or (edge_dt and edge_dt > latest_dt)) else latest_dt
                if nxt == dst:
                    return next_mult, next_dt
                visited.add(nxt)
                queue.append((nxt, next_mult, next_dt))

        return None, None

    def get_rate(
        self,
        from_currency: str,
        to_currency: str,
        on_date: date | None = None,
    ) -> Decimal | None:
        rate, _ = self.get_rate_with_date(from_currency, to_currency, on_date)
        return rate

    def get_usd_to_inr(self, on_date: date | None = None) -> Decimal:
        rate = self.get_rate("USD", "INR", on_date)
        if rate is not None:
            return rate.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP).normalize()
        return Decimal(settings.default_usd_to_inr_rate)

    def convert(
        self,
        amount: Decimal | float | int,
        from_currency: str,
        to_currency: str,
        on_date: date | None = None,
    ) -> Decimal:
        amt = Decimal(str(amount))
        src = (from_currency or "USD").upper()
        dst = (to_currency or "USD").upper()
        if src == dst:
            return amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        rate = self.get_rate(src, dst, on_date)
        if rate is not None:
            return (amt * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        return amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
