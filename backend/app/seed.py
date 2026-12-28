from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Account,
    AppSetting,
    BalanceSnapshot,
    Budget,
    Category,
    FxRate,
    Institution,
    InvestmentHolding,
    RecurringSeries,
    Rule,
    Transaction,
)

DEFAULT_CATEGORIES: list[tuple[str, str, str, str, bool, int]] = [
    # (group_name, name, icon, color, is_system, sort_order)
    ("Income", "Salary & Payroll", "briefcase", "#059669", True, 10),
    ("Income", "Interest & Dividends", "trending-up", "#0D9488", True, 20),
    ("Income", "Refunds & Cashback", "rotate-ccw", "#10B981", False, 30),
    ("Fixed", "Rent & Housing", "home", "#1D4ED8", False, 40),
    ("Fixed", "Utilities & Internet", "zap", "#0284C7", False, 50),
    ("Fixed", "Insurance", "shield", "#0369A1", False, 60),
    ("Fixed", "Subscriptions", "repeat", "#B45309", False, 70),
    ("Flexible", "Groceries", "shopping-cart", "#15803D", False, 80),
    ("Flexible", "Dining & Coffee", "utensils", "#C2410C", False, 90),
    ("Flexible", "Shopping", "shopping-bag", "#D97706", False, 100),
    ("Flexible", "Travel & Flights", "plane", "#0F766E", False, 110),
    ("Flexible", "Transport & Rideshare", "car", "#475569", False, 120),
    ("Flexible", "Health & Fitness", "heart", "#DC2626", False, 130),
    ("Flexible", "Entertainment", "film", "#EA580C", False, 140),
    ("Flexible", "India Local & Family", "globe", "#047857", False, 150),
    ("Savings", "Investments & Contributions", "bar-chart-2", "#0F766E", False, 160),
    ("Transfer", "Credit Card Payment", "credit-card", "#64748B", True, 170),
    ("Transfer", "Internal Transfer", "arrow-left-right", "#64748B", True, 180),
    ("Transfer", "US to India Remittance", "send", "#475569", True, 190),
    ("Transfer", "Internal Trade", "repeat", "#64748B", False, 195),
]

DEFAULT_INSTITUTIONS: list[tuple[str, str, str, str, str]] = [
    # (name, parser_preset, default_currency, country, logo_color)
    ("Chase", "chase", "USD", "US", "#117ACA"),
    ("American Express", "amex", "USD", "US", "#006FCF"),
    ("Capital One", "capital_one", "USD", "US", "#004977"),
    ("Discover", "discover", "USD", "US", "#E55C00"),
    ("Marcus by Goldman Sachs", "marcus", "USD", "US", "#1E293B"),
    ("Wealthfront", "wealthfront", "USD", "US", "#0D9488"),
    ("Fidelity", "fidelity", "USD", "US", "#15803D"),
    ("IDFC First Bank", "idfc_first", "INR", "IN", "#9B1C1C"),
]


def ensure_base_reference_data(db: Session) -> None:
    """Seed core categories, default 8 institutions, and offline USD->INR FX rates."""
    existing_cats = {c.name for c in db.scalars(select(Category)).all()}
    for group_name, name, icon, color, is_system, sort_order in DEFAULT_CATEGORIES:
        if name not in existing_cats:
            db.add(
                Category(
                    group_name=group_name,
                    name=name,
                    icon=icon,
                    color=color,
                    is_system=is_system,
                    sort_order=sort_order,
                )
            )

    existing_insts = {i.name for i in db.scalars(select(Institution)).all()}
    for name, preset, currency, country, color in DEFAULT_INSTITUTIONS:
        if name not in existing_insts:
            db.add(
                Institution(
                    name=name,
                    parser_preset=preset,
                    default_currency=currency,
                    country=country,
                    logo_color=color,
                )
            )

    # Ensure offline FX rates exist across the past 6 months
    existing_fx = db.scalar(select(FxRate).limit(1))
    if not existing_fx:
        today = date.today()
        monthly_rates = [
            (180, Decimal("85.400000")),
            (150, Decimal("85.650000")),
            (120, Decimal("85.900000")),
            (90, Decimal("86.100000")),
            (60, Decimal("86.250000")),
            (30, Decimal("86.400000")),
            (0, settings.default_usd_to_inr_rate),
        ]
        for days_ago, rate in monthly_rates:
            db.add(
                FxRate(
                    rate_date=today - timedelta(days=days_ago),
                    base_currency="USD",
                    quote_currency="INR",
                    rate=rate,
                    source="offline_default",
                )
            )

    if not db.get(AppSetting, "app_config"):
        db.add(
            AppSetting(
                key="app_config",
                value={
                    "display_currency": settings.default_display_currency,
                    "ollama_base_url": settings.ollama_base_url,
                    "ollama_model": settings.ollama_model,
                    "demo_mode": False,
                },
            )
        )
    db.commit()


def _demo_hash(key: str) -> str:
    return hashlib.sha256(f"demo:{key}".encode("utf-8")).hexdigest()


def seed_demo_data(db: Session, force: bool = False) -> bool:
    """Populate a realistic 6-month multi-currency dataset across all 8 institutions."""
    ensure_base_reference_data(db)

    has_accounts = db.scalar(select(Account).limit(1)) is not None
    if has_accounts and not force:
        return False

    if force:
        clear_all_user_data(db)
        ensure_base_reference_data(db)

    inst_map = {i.name: i for i in db.scalars(select(Institution)).all()}
    cat_map = {c.name: c for c in db.scalars(select(Category)).all()}
    now = datetime.now(timezone.utc)
    today = date.today()

    # Set varied import freshness so the Freshness Tracker looks authentic
    freshness_days = {
        "Chase": 2,
        "American Express": 4,
        "Capital One": 6,
        "Discover": 11,
        "Marcus by Goldman Sachs": 18,
        "Wealthfront": 9,
        "Fidelity": 14,
        "IDFC First Bank": 24,
    }
    for inst_name, days in freshness_days.items():
        if inst_name in inst_map:
            inst_map[inst_name].last_imported_at = now - timedelta(days=days)

    accounts_spec = [
        ("Chase", "Chase Total Checking", "checking", "4821", Decimal("14850.42"), "USD"),
        ("Chase", "Chase Sapphire Reserve", "credit", "9014", Decimal("2140.85"), "USD"),
        ("American Express", "Amex Gold Card", "credit", "1008", Decimal("1685.30"), "USD"),
        ("Capital One", "Capital One Venture X", "credit", "3342", Decimal("642.15"), "USD"),
        ("Discover", "Discover It Cash Back", "credit", "7719", Decimal("284.40"), "USD"),
        ("Marcus by Goldman Sachs", "Marcus High-Yield Savings", "savings", "6201", Decimal("32450.00"), "USD"),
        ("Wealthfront", "Wealthfront Cash Account", "savings", "5110", Decimal("18920.00"), "USD"),
        ("Wealthfront", "Wealthfront Automated Index", "investment", "5118", Decimal("64300.00"), "USD"),
        ("Fidelity", "Fidelity Brokerage", "investment", "8840", Decimal("112800.00"), "USD"),
        ("Fidelity", "Fidelity 401(k)", "investment", "4019", Decimal("148500.00"), "USD"),
        ("IDFC First Bank", "IDFC First NRE Savings", "savings", "7741", Decimal("1245000.00"), "INR"),
        ("IDFC First Bank", "IDFC First Wealth Credit", "credit", "3190", Decimal("28450.00"), "INR"),
    ]

    acc_map: dict[str, Account] = {}
    for inst_name, acc_name, acc_type, last4, bal, currency in accounts_spec:
        inst = inst_map[inst_name]
        acc = Account(
            institution_id=inst.id,
            name=acc_name,
            type=acc_type,
            mask_last4=last4,
            current_balance=bal,
            currency=currency,
            include_in_net_worth=True,
            last_imported_at=inst.last_imported_at,
        )
        db.add(acc)
        acc_map[acc_name] = acc

    db.flush()

    # 6 months of monthly balance snapshots for realistic Net Worth growth curve
    for m_offset in range(6, -1, -1):
        snap_date = (today.replace(day=1) - timedelta(days=m_offset * 30))
        if m_offset == 0:
            snap_date = today
        growth_factor = Decimal("1.00") - (Decimal(m_offset) * Decimal("0.018"))
        for acc_name, acc in acc_map.items():
            if acc.is_liability:
                hist_bal = (acc.current_balance * (Decimal("0.92") + Decimal(m_offset % 3) * Decimal("0.07"))).quantize(Decimal("0.01"))
            elif acc.type == "investment":
                hist_bal = (acc.current_balance * (Decimal("1.00") - Decimal(m_offset) * Decimal("0.025"))).quantize(Decimal("0.01"))
            else:
                hist_bal = (acc.current_balance * growth_factor).quantize(Decimal("0.01"))
            db.add(
                BalanceSnapshot(
                    account_id=acc.id,
                    snapshot_date=snap_date,
                    balance=acc.current_balance if m_offset == 0 else hist_bal,
                    currency=acc.currency,
                    source="seed",
                )
            )

    # Seed realistic holdings for Fidelity Brokerage ($112,800), Fidelity 401(k) ($148,500), and Wealthfront Index ($64,300)
    demo_holdings = [
        ("Fidelity Brokerage", "FXAIX", "FIDELITY 500 INDEX", Decimal("320.000000"), Decimal("205.0000"), Decimal("65600.00"), Decimal("52400.00"), "US Equity / Index"),
        ("Fidelity Brokerage", "VXUS", "VANGUARD TOTAL INTL STOCK ETF", Decimal("410.000000"), Decimal("64.0000"), Decimal("26240.00"), Decimal("22900.00"), "International Equity"),
        ("Fidelity Brokerage", "SCHD", "SCHWAB US DIVIDEND EQUITY ETF", Decimal("180.000000"), Decimal("82.0000"), Decimal("14760.00"), Decimal("13100.00"), "US Equity / Index"),
        ("Fidelity Brokerage", "SPAXX", "FIDELITY GOVT MONEY MARKET", Decimal("6200.000000"), Decimal("1.0000"), Decimal("6200.00"), Decimal("6200.00"), "Cash / Money Market"),
        ("Fidelity 401(k)", "FIPFX", "FIDELITY FREEDOM INDEX 2050", Decimal("2950.000000"), Decimal("35.0000"), Decimal("103250.00"), Decimal("82500.00"), "Target Date Fund"),
        ("Fidelity 401(k)", "FSKAX", "FIDELITY TOTAL MARKET INDEX", Decimal("285.000000"), Decimal("130.0000"), Decimal("37050.00"), Decimal("29400.00"), "US Equity / Index"),
        ("Fidelity 401(k)", "FXNAX", "FIDELITY US BOND INDEX", Decimal("788.461538"), Decimal("10.4000"), Decimal("8200.00"), Decimal("8100.00"), "Bonds / Fixed Income"),
        ("Wealthfront Automated Index", "VTI", "VANGUARD TOTAL STOCK MARKET ETF", Decimal("155.000000"), Decimal("290.0000"), Decimal("44950.00"), Decimal("36800.00"), "US Equity / Index"),
        ("Wealthfront Automated Index", "VEA", "VANGUARD FTSE DEVELOPED MARKETS", Decimal("240.000000"), Decimal("52.0000"), Decimal("12480.00"), Decimal("10900.00"), "International Equity"),
        ("Wealthfront Automated Index", "MUB", "ISHARES NATIONAL MUNI BOND ETF", Decimal("64.205607"), Decimal("107.0000"), Decimal("6870.00"), Decimal("6750.00"), "Bonds / Fixed Income"),
    ]
    for acc_name, sym, desc, qty, price, val, basis, asset_cls in demo_holdings:
        if acc_name not in acc_map:
            continue
        gl = (val - basis).quantize(Decimal("0.01"))
        gl_pct = (gl / basis * Decimal("100")).quantize(Decimal("0.01")) if basis > 0 else Decimal("0.00")
        db.add(
            InvestmentHolding(
                account_id=acc_map[acc_name].id,
                snapshot_date=today,
                symbol=sym,
                description=desc,
                quantity=qty,
                last_price=price,
                current_value=val,
                cost_basis=basis,
                total_gain_loss=gl,
                total_gain_loss_pct=gl_pct,
                asset_class=asset_cls,
                currency="USD",
                source="seed",
            )
        )

    # Seed starter categorization rules (without duplicating if user rules already exist)
    existing_rule_names = {r.name for r in db.scalars(select(Rule)).all()}
    starter_rules = [
        ("Trader Joe's -> Groceries", 10, {"merchant_contains": "TRADER JOE"}, {"rename_merchant": "Trader Joe's", "category_id": str(cat_map["Groceries"].id)}),
        ("Whole Foods -> Groceries", 20, {"merchant_contains": "WHOLE FOODS"}, {"rename_merchant": "Whole Foods Market", "category_id": str(cat_map["Groceries"].id)}),
        ("Netflix -> Subscriptions", 30, {"merchant_contains": "NETFLIX"}, {"rename_merchant": "Netflix", "category_id": str(cat_map["Subscriptions"].id)}),
        ("Spotify -> Subscriptions", 40, {"merchant_contains": "SPOTIFY"}, {"rename_merchant": "Spotify", "category_id": str(cat_map["Subscriptions"].id)}),
        ("Swiggy / Zomato -> India Local", 50, {"merchant_contains": "SWIGGY", "currency": "INR"}, {"category_id": str(cat_map["India Local & Family"].id)}),
    ]
    for name, priority, cond, act in starter_rules:
        if name not in existing_rule_names:
            db.add(Rule(name=name, priority=priority, conditions=cond, actions=act, enabled=True))

    # Build 6 months of realistic transactions across USD + INR
    tx_counter = 0

    def add_tx(
        acc_name: str,
        posted: date,
        amount: Decimal,
        merchant: str,
        raw: str,
        cat_name: str | None,
        is_transfer: bool = False,
        tags: list[str] | None = None,
        notes: str | None = None,
    ) -> Transaction:
        nonlocal tx_counter
        tx_counter += 1
        acc = acc_map[acc_name]
        t = Transaction(
            account_id=acc.id,
            category_id=cat_map[cat_name].id if cat_name and cat_name in cat_map else None,
            posted_date=posted,
            amount=amount,
            currency=acc.currency,
            raw_description=raw,
            merchant_name=merchant,
            is_transfer=is_transfer,
            import_hash=_demo_hash(f"{acc_name}:{posted}:{amount}:{merchant}:{tx_counter}"),
            source="seed",
            tags=tags or [],
            notes=notes,
        )
        db.add(t)
        return t

    # Generate for the past 5 full months + current month
    for m_idx in range(5, -1, -1):
        # Compute year/month safely
        year = today.year
        month = today.month - m_idx
        while month <= 0:
            month += 12
            year -= 1
        max_day = today.day if m_idx == 0 else 28

        def d(day: int) -> date | None:
            if day > max_day:
                return None
            return date(year, month, day)

        # Bi-monthly Payroll on Chase Checking
        for pay_day in (1, 15):
            pd = d(pay_day)
            if pd:
                add_tx(
                    "Chase Total Checking",
                    pd,
                    Decimal("4850.00"),
                    "Employer Payroll Direct Deposit",
                    "DIRECT DEP ACME TECH PAYROLL",
                    "Salary & Payroll",
                )

        # Rent on the 2nd
        if d(2):
            add_tx(
                "Chase Total Checking",
                d(2),
                Decimal("-2650.00"),
                "Avalon Apartments",
                "ACH DEBIT AVALON COMMUNITIES RENT",
                "Rent & Housing",
            )

        # Utilities & Internet
        if d(6):
            add_tx("Chase Total Checking", d(6), Decimal("-79.99"), "Xfinity Internet", "COMCAST XFINITY INTERNET", "Utilities & Internet")
        if d(9):
            add_tx("Chase Total Checking", d(9), Decimal("-118.40") - Decimal(m_idx * 4), "PG&E Electric", "PG&E UTILITY AUTOPAY", "Utilities & Internet")

        # Recurring Subscriptions (Netflix price hike in the last 2 months!)
        if d(5):
            netflix_amt = Decimal("-22.99") if m_idx <= 1 else Decimal("-17.99")
            add_tx("Amex Gold Card", d(5), netflix_amt, "Netflix", "NETFLIX.COM LOS GATOS CA", "Subscriptions")
        if d(8):
            add_tx("Chase Sapphire Reserve", d(8), Decimal("-11.99"), "Spotify", "SPOTIFY USA NEW YORK", "Subscriptions")
        if d(12):
            add_tx("Capital One Venture X", d(12), Decimal("-19.99"), "iCloud+ & Apple One", "APPLE.COM/BILL CUPERTINO", "Subscriptions")
        if d(14):
            add_tx("Discover It Cash Back", d(14), Decimal("-54.00"), "Equinox / Gym Membership", "FITNESS CLUB MONTHLY DUES", "Health & Fitness")

        # Groceries on Amex Gold (4x points!)
        grocery_entries = [
            (3, Decimal("-142.35"), "Trader Joe's", "TRADER JOE S #142"),
            (10, Decimal("-186.90"), "Whole Foods Market", "WHOLEFDS MKT 10241"),
            (17, Decimal("-234.18"), "Costco Wholesale", "COSTCO WHSE #0421"),
            (24, Decimal("-129.60"), "Trader Joe's", "TRADER JOE S #142"),
        ]
        for day, amt, merch, raw in grocery_entries:
            if d(day):
                delta = Decimal((m_idx * 7) % 19 - 9)
                add_tx("Amex Gold Card", d(day), (amt + delta).quantize(Decimal("0.01")), merch, raw, "Groceries")

        # Dining & Coffee on Chase Sapphire Reserve & Amex Gold
        dining_entries = [
            ("Amex Gold Card", 4, Decimal("-68.40"), "Sweetgreen & Cafe", "SWEETGREEN #088"),
            ("Chase Sapphire Reserve", 11, Decimal("-124.50"), "Osteria Bella", "TST* OSTERIA BELLA"),
            ("Amex Gold Card", 16, Decimal("-18.75"), "Blue Bottle Coffee", "BLUE BOTTLE COFFEE"),
            ("Chase Sapphire Reserve", 21, Decimal("-92.20") - (Decimal("110.00") if m_idx == 0 else Decimal("0.00")), "Nobu / Sushi Omakase", "OMAKASE SUSHI BAR"),
        ]
        for acc_n, day, amt, merch, raw in dining_entries:
            if d(day):
                add_tx(acc_n, d(day), amt, merch, raw, "Dining & Coffee")

        # Transport & Shopping
        if d(7):
            add_tx("Chase Sapphire Reserve", d(7), Decimal("-42.80"), "Uber", "UBER *TRIP HELP.UBER.COM", "Transport & Rideshare")
        if d(13):
            add_tx("Discover It Cash Back", d(13), Decimal("-114.60") - Decimal(m_idx * 12), "Amazon", "AMAZON.COM*MK92A1", "Shopping")
        if d(19) and m_idx in (0, 2, 4):
            add_tx("Capital One Venture X", d(19), Decimal("-388.00"), "Delta Air Lines", "DELTA AIR 006234189", "Travel & Flights", tags=["travel"])

        # Savings interest & investments
        if d(25):
            add_tx("Marcus High-Yield Savings", d(25), Decimal("112.40"), "Marcus Interest", "INTEREST PAYMENT MARCUS HYS", "Interest & Dividends")
            add_tx("Wealthfront Cash Account", d(25), Decimal("63.15"), "Wealthfront Cash Interest", "INTEREST CREDIT WEALTHFRONT", "Interest & Dividends")
        if d(16):
            inv_out = add_tx("Chase Total Checking", d(16), Decimal("-1500.00"), "Fidelity Auto-Invest", "FIDELITY BKG SVC TRANSFER", "Investments & Contributions", is_transfer=True)
            inv_in = add_tx("Fidelity Brokerage", d(16), Decimal("1500.00"), "Contribution from Chase", "EFT DEPOSIT CHASE CHECKING", "Investments & Contributions", is_transfer=True)
            db.flush()
            inv_out.transfer_pair_id = inv_in.id
            inv_in.transfer_pair_id = inv_out.id

        # Paired Credit Card Payment (Chase Checking -> Amex Gold) so it doesn't double-count!
        if d(22):
            cc_out = add_tx("Chase Total Checking", d(22), Decimal("-1450.00"), "Amex EPayment", "AMERICAN EXPRESS ACH PMT", "Credit Card Payment", is_transfer=True)
            cc_in = add_tx("Amex Gold Card", d(23) or d(22), Decimal("1450.00"), "Payment Thank You", "ONLINE PAYMENT - THANK YOU", "Credit Card Payment", is_transfer=True)
            db.flush()
            cc_out.transfer_pair_id = cc_in.id
            cc_in.transfer_pair_id = cc_out.id

        # Paired US -> India Remittance (Chase USD -> IDFC First INR)
        if d(18) and m_idx in (0, 1, 3, 5):
            rem_out = add_tx("Chase Total Checking", d(18), Decimal("-1000.00"), "Wise US to India", "WISE INC REMITTANCE INR", "US to India Remittance", is_transfer=True, tags=["india-transfer"])
            rem_in = add_tx("IDFC First NRE Savings", d(20) or d(18), Decimal("86250.00"), "Inward Remittance (Wise)", "NEFT/WISE INWARD REMITTANCE USD 1000", "US to India Remittance", is_transfer=True, tags=["india-transfer"])
            db.flush()
            rem_out.transfer_pair_id = rem_in.id
            rem_in.transfer_pair_id = rem_out.id

        # IDFC First India Transactions (INR)
        if d(6):
            add_tx("IDFC First NRE Savings", d(6), Decimal("-1499.00"), "Airtel Fiber India", "UPI/DR/AIRTEL BROADBAND/IDFC", "Utilities & Internet")
        if d(11):
            add_tx("IDFC First Wealth Credit", d(11), Decimal("-3450.00"), "Swiggy & Dining India", "POS SWIGGY BENGALURU IN", "India Local & Family")
        if d(20):
            add_tx("IDFC First NRE Savings", d(20), Decimal("-25000.00"), "Family Support Transfer", "IMPS/P2A/FAMILY SUPPORT", "India Local & Family")
        if d(26):
            add_tx("IDFC First NRE Savings", d(26), Decimal("5420.00"), "IDFC Savings Interest", "MONTHLY SAVINGS INTEREST CREDIT", "Interest & Dividends")

    # Seed Monthly Budgets for current month and previous month
    budget_targets = [
        ("Rent & Housing", Decimal("2650.00"), False),
        ("Groceries", Decimal("750.00"), True),
        ("Dining & Coffee", Decimal("350.00"), False),
        ("Utilities & Internet", Decimal("240.00"), False),
        ("Subscriptions", Decimal("65.00"), False),
        ("Shopping", Decimal("250.00"), True),
        ("Transport & Rideshare", Decimal("120.00"), False),
        ("Travel & Flights", Decimal("400.00"), True),
        ("Health & Fitness", Decimal("100.00"), False),
        ("India Local & Family", Decimal("450.00"), False),
    ]
    for offset in (0, 1):
        y = today.year
        m = today.month - offset
        if m <= 0:
            m += 12
            y -= 1
        m_str = f"{y:04d}-{m:02d}"
        for cat_name, limit_amt, rollover in budget_targets:
            db.add(
                Budget(
                    category_id=cat_map[cat_name].id,
                    month=m_str,
                    limit_amount=limit_amt,
                    currency="USD",
                    rollover_enabled=rollover,
                )
            )

    # Mark demo_mode = True
    cfg = db.get(AppSetting, "app_config")
    if cfg:
        cfg.value = {**cfg.value, "demo_mode": True}

    db.commit()

    # Run recurring detection immediately so Upcoming Bills & Price Hike alerts populate
    from app.services.recurring import detect_recurring_series

    detect_recurring_series(db)
    return True


def clear_all_user_data(db: Session) -> None:
    """Clear transactions, accounts, budgets, import batches, and recurring series while preserving user rules."""
    from app.models import AiConversationMessage, ImportBatch

    db.query(Transaction).delete()
    db.query(RecurringSeries).delete()
    db.query(Budget).delete()
    db.query(InvestmentHolding).delete()
    db.query(BalanceSnapshot).delete()
    db.query(ImportBatch).delete()
    db.query(AiConversationMessage).delete()
    db.query(Account).delete()

    # Keep all user rules intact, removing only dangling account_id filters for deleted accounts
    for rule in db.scalars(select(Rule)).all():
        if rule.conditions and "account_id" in rule.conditions:
            cleaned_cond = dict(rule.conditions)
            cleaned_cond.pop("account_id", None)
            rule.conditions = cleaned_cond

    for inst in db.scalars(select(Institution)).all():
        inst.last_imported_at = None
    cfg = db.get(AppSetting, "app_config")
    if cfg:
        cfg.value = {**cfg.value, "demo_mode": False}
    db.commit()
