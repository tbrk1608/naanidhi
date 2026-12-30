from __future__ import annotations

import hashlib
import os
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Account,
    BalanceSnapshot,
    Category,
    CsvTemplate,
    ImportBatch,
    Institution,
    InvestmentHolding,
    Transaction,
)
from app.services.fx import FxConverter, ensure_currency_registered
from app.services.parsers import detect_and_parse
from app.services.parsers.base import ParsedHolding, ParsedStatement, compute_import_hash
from app.services.recurring import detect_recurring_series
from app.services.rules_engine import (
    apply_fallback_category_hints,
    apply_learned_merchant_history,
    apply_rules_to_transactions,
)

SUPPORTED_EXTENSIONS = {".csv", ".tsv", ".xlsx", ".xlsm", ".ofx", ".qfx", ".pdf"}
VALID_ACCOUNT_TYPES = {"checking", "savings", "credit", "investment", "loan", "asset"}
REMITTANCE_KEYWORDS = ("wise", "remitly", "xoom", "remittance", "swift", "wire", "nre", "nro")


def _normalize_account_type(account_type: str | None) -> str | None:
    if not account_type:
        return None
    val = account_type.strip().lower()
    if val in ("investments", "brokerage"):
        val = "investment"
    elif val in ("credit card", "credit_card", "card"):
        val = "credit"
    return val if val in VALID_ACCOUNT_TYPES else None


def match_best_account(db: Session, stmt: ParsedStatement) -> Account | None:
    accounts = list(db.scalars(select(Account)).all())
    if not accounts:
        return None

    insts = {i.id: i for i in db.scalars(select(Institution)).all()}

    # 1. Exact mask_last4 + institution preset (and compatible type) match
    if stmt.account_mask:
        for acc in accounts:
            inst = insts.get(acc.institution_id)
            if (
                acc.mask_last4 == stmt.account_mask
                and acc.type == stmt.account_type_hint
                and (not inst or inst.parser_preset == stmt.institution_preset or stmt.institution_preset == "custom")
            ):
                return acc
        # Allow mask match across same institution even if user renamed/changed account type
        for acc in accounts:
            inst = insts.get(acc.institution_id)
            if acc.mask_last4 == stmt.account_mask and (
                not inst or inst.parser_preset == stmt.institution_preset or stmt.institution_preset == "custom"
            ):
                return acc
        # Do NOT fall back to an account with a different or missing last-4 mask!
        return None

    # 2. Match institution preset + same account type + same currency (only when no mask is present)
    candidates: list[tuple[int, Account]] = []
    for acc in accounts:
        if acc.type != stmt.account_type_hint:
            continue
        inst = insts.get(acc.institution_id)
        score = 0
        if inst and inst.parser_preset == stmt.institution_preset:
            score += 50
        elif inst and stmt.institution_name.lower() in inst.name.lower():
            score += 35
        if acc.currency.upper() == stmt.currency.upper():
            score += 20
        score += 15  # type matched
        if score >= 70:
            candidates.append((score, acc))

    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]
    return None


def _compute_hashes_for_statement(account_key: str, stmt: ParsedStatement) -> list[str]:
    seen_keys: Counter[tuple[str, str, str, str]] = Counter()
    hashes: list[str] = []
    for tx in stmt.transactions:
        base_tuple = (
            tx.posted_date.isoformat(),
            f"{tx.amount:.2f}",
            tx.currency.upper(),
            " ".join(tx.raw_description.strip().lower().split()),
        )
        occ = seen_keys[base_tuple]
        seen_keys[base_tuple] += 1
        hashes.append(compute_import_hash(account_key, tx, occurrence_index=occ))
    return hashes


def preview_statement(
    db: Session,
    filename: str,
    content: bytes,
    account_id: uuid.UUID | None = None,
    forced_preset: str | None = None,
    custom_mapping: dict[str, Any] | None = None,
    snapshot_date_override: date | None = None,
    account_type_override: str | None = None,
) -> dict[str, Any]:
    file_sha = hashlib.sha256(content).hexdigest()
    prior_batch = db.scalar(
        select(ImportBatch).where(
            and_(ImportBatch.file_sha256 == file_sha, ImportBatch.status == "committed")
        )
    )

    saved_templates = list(db.scalars(select(CsvTemplate)).all())
    stmt, confidence, csv_headers = detect_and_parse(
        filename=filename,
        content=content,
        forced_preset=forced_preset,
        custom_mapping=custom_mapping,
        saved_templates=saved_templates,
    )
    if snapshot_date_override is not None:
        stmt.balance_date = snapshot_date_override
    norm_type = _normalize_account_type(account_type_override)
    if norm_type is not None:
        stmt.account_type_hint = norm_type

    matched_account = db.get(Account, account_id) if account_id else match_best_account(db, stmt)
    acct_key = str(matched_account.id) if matched_account else f"unmatched:{stmt.institution_preset}"
    hashes = _compute_hashes_for_statement(acct_key, stmt)

    existing_hashes: set[str] = set()
    if matched_account and hashes:
        existing_hashes = set(
            db.scalars(select(Transaction.import_hash).where(Transaction.import_hash.in_(hashes))).all()
        )

    new_count = sum(1 for h in hashes if h not in existing_hashes)
    dup_count = len(hashes) - new_count

    return {
        "filename": filename,
        "file_sha256": file_sha,
        "already_imported_file": prior_batch is not None,
        "parser_used": stmt.parser_name,
        "institution_preset": stmt.institution_preset,
        "institution_name": stmt.institution_name,
        "confidence": round(confidence, 2),
        "currency": stmt.currency,
        "account_type_hint": stmt.account_type_hint,
        "account_mask": stmt.account_mask,
        "matched_account_id": str(matched_account.id) if matched_account else None,
        "matched_account_name": matched_account.name if matched_account else None,
        "rows_total": len(stmt.transactions),
        "rows_new": new_count,
        "rows_duplicate": dup_count,
        "holdings_count": len(stmt.holdings),
        "sample_holdings": [
            {
                "symbol": h.symbol,
                "description": h.description,
                "quantity": str(h.quantity) if h.quantity is not None else None,
                "current_value": str(h.current_value),
                "cost_basis": str(h.cost_basis) if h.cost_basis is not None else None,
                "total_gain_loss": str(h.total_gain_loss) if h.total_gain_loss is not None else None,
                "asset_class": h.asset_class,
                "account_mask": h.account_mask,
                "account_name": h.account_name,
            }
            for h in stmt.holdings[:40]
        ],
        "ending_balance": str(stmt.ending_balance) if stmt.ending_balance is not None else None,
        "balance_date": stmt.balance_date.isoformat() if stmt.balance_date else None,
        "warnings": stmt.warnings,
        "csv_headers": csv_headers,
        "sample_transactions": [
            {
                "posted_date": tx.posted_date.isoformat(),
                "merchant_name": tx.merchant_name,
                "raw_description": tx.raw_description,
                "amount": str(tx.amount),
                "currency": tx.currency,
                "suggested_category": tx.suggested_category,
                "is_duplicate": hashes[idx] in existing_hashes,
            }
            for idx, tx in enumerate(stmt.transactions[:30])
        ],
    }


def pair_transfers_and_remittances(db: Session, candidate_txs: list[Transaction]) -> int:
    """Automatically pair cross-account transfers, credit card payments, and US->India remittances."""
    if not candidate_txs:
        return 0

    fx = FxConverter(db)
    cat_cc = db.scalar(select(Category).where(Category.name == "Credit Card Payment"))
    cat_xfer = db.scalar(select(Category).where(Category.name == "Internal Transfer"))
    cat_remit = db.scalar(select(Category).where(Category.name == "US to India Remittance"))

    acct_cache = {a.id: a for a in db.scalars(select(Account)).all()}
    paired = 0

    for tx in candidate_txs:
        if tx.transfer_pair_id is not None or tx.amount == 0:
            continue

        min_date = tx.posted_date - timedelta(days=4)
        max_date = tx.posted_date + timedelta(days=4)

        others = list(
            db.scalars(
                select(Transaction).where(
                    and_(
                        Transaction.account_id != tx.account_id,
                        Transaction.transfer_pair_id.is_(None),
                        Transaction.posted_date >= min_date,
                        Transaction.posted_date <= max_date,
                    )
                )
            ).all()
        )

        tx_acct = acct_cache.get(tx.account_id)
        for other in others:
            # Must have opposite sign (one outflow, one inflow)
            if (tx.amount < 0 and other.amount <= 0) or (tx.amount > 0 and other.amount >= 0):
                continue

            matched = False
            is_cross_currency = tx.currency.upper() != other.currency.upper()

            if not is_cross_currency:
                # Exact opposite amount in same currency
                if abs(tx.amount + other.amount) <= Decimal("0.01"):
                    matched = True
            else:
                # Cross-currency US <-> India remittance check within 5% FX tolerance + keyword hint
                converted = fx.convert(abs(tx.amount), tx.currency, other.currency, tx.posted_date)
                other_abs = abs(other.amount)
                if converted > 0:
                    pct_diff = abs(converted - other_abs) / converted
                    combined_text = f"{tx.raw_description} {other.raw_description}".lower()
                    if pct_diff <= Decimal("0.05") and any(k in combined_text for k in REMITTANCE_KEYWORDS):
                        matched = True

            if matched:
                tx.transfer_pair_id = other.id
                other.transfer_pair_id = tx.id
                tx.is_transfer = True
                other.is_transfer = True

                other_acct = acct_cache.get(other.account_id)
                if is_cross_currency and cat_remit:
                    tx.category_id = tx.category_id or cat_remit.id
                    other.category_id = other.category_id or cat_remit.id
                elif ((tx_acct and tx_acct.type == "credit") or (other_acct and other_acct.type == "credit")) and cat_cc:
                    tx.category_id = cat_cc.id
                    other.category_id = cat_cc.id
                elif cat_xfer:
                    tx.category_id = tx.category_id or cat_xfer.id
                    other.category_id = other.category_id or cat_xfer.id

                paired += 1
                break

    return paired


def _upsert_balance_snapshot(
    db: Session,
    account: Account,
    snap_date: date,
    bal_val: Decimal,
    source: str = "statement",
) -> None:
    existing_snap = db.scalar(
        select(BalanceSnapshot).where(
            and_(
                BalanceSnapshot.account_id == account.id,
                BalanceSnapshot.snapshot_date == snap_date,
            )
        )
    )
    if existing_snap:
        existing_snap.balance = bal_val
        existing_snap.source = source
    else:
        db.add(
            BalanceSnapshot(
                account_id=account.id,
                snapshot_date=snap_date,
                balance=bal_val,
                currency=account.currency,
                source=source,
            )
        )


def _resolve_holding_account(
    db: Session,
    stmt: ParsedStatement,
    default_account: Account,
    explicit_account_id: uuid.UUID | None,
    holding: ParsedHolding,
    distinct_masks: set[str],
) -> Account:
    if explicit_account_id is not None or len(distinct_masks) <= 1 or not holding.account_mask:
        return default_account

    inst = db.get(Institution, default_account.institution_id)
    existing = db.scalar(
        select(Account).where(
            and_(
                Account.institution_id == default_account.institution_id,
                Account.mask_last4 == holding.account_mask,
            )
        )
    )
    if existing:
        return existing

    # Create a matching investment account under the same institution
    inst_name = inst.name if inst else stmt.institution_name
    new_name = holding.account_name or f"{inst_name} ({holding.account_mask})"
    if not new_name.lower().startswith(inst_name.lower()):
        new_name = f"{inst_name} {new_name}"
    created = Account(
        institution_id=default_account.institution_id,
        name=new_name[:140],
        type="investment",
        mask_last4=holding.account_mask,
        current_balance=Decimal("0.00"),
        currency=holding.currency or stmt.currency,
        include_in_net_worth=True,
    )
    db.add(created)
    db.flush()
    return created


def commit_statement(
    db: Session,
    filename: str,
    content: bytes,
    account_id: uuid.UUID | None = None,
    forced_preset: str | None = None,
    custom_mapping: dict[str, Any] | None = None,
    create_account_name: str | None = None,
    snapshot_date_override: date | None = None,
    account_type_override: str | None = None,
) -> dict[str, Any]:
    file_sha = hashlib.sha256(content).hexdigest()
    saved_templates = list(db.scalars(select(CsvTemplate)).all())
    stmt, _, _ = detect_and_parse(
        filename=filename,
        content=content,
        forced_preset=forced_preset,
        custom_mapping=custom_mapping,
        saved_templates=saved_templates,
    )
    try:
        ensure_currency_registered(db, stmt.currency)
    except ValueError:
        pass
    if snapshot_date_override is not None:
        stmt.balance_date = snapshot_date_override
    norm_type = _normalize_account_type(account_type_override)
    if norm_type is not None:
        stmt.account_type_hint = norm_type

    account = db.get(Account, account_id) if account_id else match_best_account(db, stmt)
    account_auto_created = False
    if account is not None and norm_type is not None and account.type != norm_type:
        account.type = norm_type
    if account is None:
        account_auto_created = True
        # Auto-create institution & account if requested or unmatched
        inst = db.scalar(select(Institution).where(Institution.parser_preset == stmt.institution_preset))
        if inst is None:
            inst = Institution(
                name=stmt.institution_name,
                parser_preset=stmt.institution_preset,
                default_currency=stmt.currency,
                country="IN" if stmt.currency == "INR" else "US",
            )
            db.add(inst)
            db.flush()
        type_label = stmt.account_type_hint.replace("_", " ").title()
        default_name = (
            f"{inst.name} {type_label} ({stmt.account_mask})"
            if stmt.account_mask
            else f"{inst.name} ({type_label})"
        )
        account = Account(
            institution_id=inst.id,
            name=create_account_name or default_name,
            type=stmt.account_type_hint,
            mask_last4=stmt.account_mask,
            current_balance=stmt.ending_balance or Decimal("0.00"),
            currency=stmt.currency,
            include_in_net_worth=True,
        )
        db.add(account)
        db.flush()

    batch = ImportBatch(
        institution_id=account.institution_id,
        account_id=account.id,
        filename=filename,
        file_sha256=file_sha,
        parser_used=stmt.parser_name,
        rows_total=len(stmt.transactions),
        balance_extracted=stmt.ending_balance,
        status="committed",
    )
    db.add(batch)
    db.flush()

    hashes = _compute_hashes_for_statement(str(account.id), stmt)
    existing_hashes = (
        set(db.scalars(select(Transaction.import_hash).where(Transaction.import_hash.in_(hashes))).all())
        if hashes
        else set()
    )

    new_txs: list[Transaction] = []
    skipped = 0
    ext = Path(filename).suffix.lstrip(".").lower() or "csv"

    for idx, parsed in enumerate(stmt.transactions):
        h = hashes[idx]
        if h in existing_hashes:
            skipped += 1
            continue
        existing_hashes.add(h)
        tx = Transaction(
            account_id=account.id,
            import_batch_id=batch.id,
            posted_date=parsed.posted_date,
            amount=parsed.amount,
            currency=parsed.currency or account.currency,
            raw_description=parsed.raw_description,
            merchant_name=parsed.merchant_name,
            is_pending=parsed.is_pending,
            import_hash=h,
            source=ext,
            tags=[],
        )
        db.add(tx)
        new_txs.append(tx)

    db.flush()

    # Apply user rules first, then learned merchant history, then fallback keyword hints
    apply_rules_to_transactions(db, new_txs)
    apply_learned_merchant_history(db, new_txs)
    for idx, tx in enumerate(new_txs):
        # Find original suggested category if any
        apply_fallback_category_hints(db, tx)

    # Pair credit-card payments, transfers, and US->India remittances
    transfers_paired = pair_transfers_and_remittances(db, new_txs)

    # Update account balance & snapshot if statement carried an ending balance
    now = datetime.now(timezone.utc)
    account.last_imported_at = now
    inst = db.get(Institution, account.institution_id)
    if inst:
        inst.last_imported_at = now

    holdings_imported = 0
    if stmt.holdings:
        snap_date = stmt.balance_date or datetime.now(timezone.utc).date()
        distinct_masks = {h.account_mask for h in stmt.holdings if h.account_mask}
        acct_totals: dict[uuid.UUID, Decimal] = defaultdict(lambda: Decimal("0.00"))
        acct_objs: dict[uuid.UUID, Account] = {}
        # Aggregate duplicate symbols within the same account/date (rare multi-lot rows)
        grouped: dict[tuple[uuid.UUID, str], dict[str, Any]] = {}
        for h in stmt.holdings:
            target_acct = _resolve_holding_account(db, stmt, account, account_id, h, distinct_masks)
            acct_objs[target_acct.id] = target_acct
            acct_totals[target_acct.id] += h.current_value
            key = (target_acct.id, h.symbol.upper())
            if key not in grouped:
                grouped[key] = {
                    "account": target_acct,
                    "symbol": h.symbol.upper(),
                    "description": h.description,
                    "quantity": h.quantity,
                    "last_price": h.last_price,
                    "current_value": h.current_value,
                    "cost_basis": h.cost_basis,
                    "total_gain_loss": h.total_gain_loss,
                    "total_gain_loss_pct": h.total_gain_loss_pct,
                    "asset_class": h.asset_class,
                    "currency": h.currency or target_acct.currency,
                }
            else:
                g = grouped[key]
                g["current_value"] += h.current_value
                if h.quantity is not None:
                    g["quantity"] = (g["quantity"] or Decimal("0")) + h.quantity
                if h.cost_basis is not None:
                    g["cost_basis"] = (g["cost_basis"] or Decimal("0")) + h.cost_basis
                if g["cost_basis"] is not None:
                    g["total_gain_loss"] = (g["current_value"] - g["cost_basis"]).quantize(Decimal("0.01"))
                    if g["cost_basis"] > 0:
                        g["total_gain_loss_pct"] = (g["total_gain_loss"] / g["cost_basis"] * Decimal("100")).quantize(Decimal("0.01"))

        for (target_acct_id, sym), g in grouped.items():
            existing_h = db.scalar(
                select(InvestmentHolding).where(
                    and_(
                        InvestmentHolding.account_id == target_acct_id,
                        InvestmentHolding.snapshot_date == snap_date,
                        InvestmentHolding.symbol == sym,
                    )
                )
            )
            if existing_h:
                existing_h.import_batch_id = batch.id
                existing_h.description = g["description"]
                existing_h.quantity = g["quantity"]
                existing_h.last_price = g["last_price"]
                existing_h.current_value = g["current_value"]
                existing_h.cost_basis = g["cost_basis"]
                existing_h.total_gain_loss = g["total_gain_loss"]
                existing_h.total_gain_loss_pct = g["total_gain_loss_pct"]
                existing_h.asset_class = g["asset_class"]
                existing_h.currency = g["currency"]
                existing_h.source = "statement"
            else:
                db.add(
                    InvestmentHolding(
                        account_id=target_acct_id,
                        import_batch_id=batch.id,
                        snapshot_date=snap_date,
                        symbol=sym,
                        description=g["description"],
                        quantity=g["quantity"],
                        last_price=g["last_price"],
                        current_value=g["current_value"],
                        cost_basis=g["cost_basis"],
                        total_gain_loss=g["total_gain_loss"],
                        total_gain_loss_pct=g["total_gain_loss_pct"],
                        asset_class=g["asset_class"],
                        currency=g["currency"],
                        source="statement",
                    )
                )
            holdings_imported += 1

        for aid, total_val in acct_totals.items():
            a_obj = acct_objs[aid]
            a_obj.last_imported_at = now
            latest_snap = db.scalar(
                select(BalanceSnapshot)
                .where(BalanceSnapshot.account_id == aid)
                .order_by(BalanceSnapshot.snapshot_date.desc())
                .limit(1)
            )
            if not latest_snap or snap_date >= latest_snap.snapshot_date:
                a_obj.current_balance = total_val.quantize(Decimal("0.01"))
            _upsert_balance_snapshot(db, a_obj, snap_date, total_val.quantize(Decimal("0.01")), source="statement")

        # Avoid leaving an empty unmasked placeholder account (e.g. "Fidelity (Investment)")
        if account_auto_created and not new_txs and account.id not in acct_totals and acct_totals:
            first_real_id = next(iter(acct_totals.keys()))
            batch.account_id = first_real_id
            old_placeholder = account
            account = acct_objs[first_real_id]
            db.delete(old_placeholder)
            db.flush()

    elif stmt.ending_balance is not None:
        bal_val = abs(stmt.ending_balance) if account.is_liability else stmt.ending_balance
        snap_date = stmt.balance_date or (
            max((t.posted_date for t in new_txs), default=datetime.now(timezone.utc).date())
        )
        latest_snap = db.scalar(
            select(BalanceSnapshot)
            .where(BalanceSnapshot.account_id == account.id)
            .order_by(BalanceSnapshot.snapshot_date.desc())
            .limit(1)
        )
        if not latest_snap or snap_date >= latest_snap.snapshot_date:
            account.current_balance = bal_val
        _upsert_balance_snapshot(db, account, snap_date, bal_val, source="statement")

    batch.rows_imported = len(new_txs)
    batch.rows_skipped_duplicate = skipped
    batch.transfers_paired = transfers_paired

    db.commit()

    # Refresh recurring bill detection after commit
    if new_txs:
        detect_recurring_series(db)

    return {
        "batch_id": str(batch.id),
        "account_id": str(account.id),
        "account_name": account.name,
        "account_type": account.type,
        "filename": filename,
        "parser_used": stmt.parser_name,
        "rows_total": len(stmt.transactions),
        "rows_imported": len(new_txs),
        "rows_skipped_duplicate": skipped,
        "holdings_imported": holdings_imported,
        "transfers_paired": transfers_paired,
        "balance_extracted": str(stmt.ending_balance) if stmt.ending_balance is not None else None,
        "balance_date": stmt.balance_date.isoformat() if stmt.balance_date else None,
        "warnings": stmt.warnings,
    }


def rollback_import_batch(db: Session, batch_id: uuid.UUID) -> dict[str, Any]:
    from sqlalchemy import func

    batch = db.get(ImportBatch, batch_id)
    if not batch:
        raise ValueError("Import batch not found.")
    if batch.status == "rolled_back":
        return {
            "batch_id": str(batch.id),
            "deleted_transactions": 0,
            "deleted_holdings": 0,
            "deleted_snapshots": 0,
            "deleted_accounts": 0,
            "status": "rolled_back",
        }

    txs = list(db.scalars(select(Transaction).where(Transaction.import_batch_id == batch.id)).all())
    holdings = list(
        db.scalars(select(InvestmentHolding).where(InvestmentHolding.import_batch_id == batch.id)).all()
    )
    tx_ids = {t.id for t in txs}

    affected_acct_ids: set[uuid.UUID] = set()
    if batch.account_id:
        affected_acct_ids.add(batch.account_id)
    for t in txs:
        affected_acct_ids.add(t.account_id)
    holding_dates_by_acct: dict[uuid.UUID, set[date]] = defaultdict(set)
    for h in holdings:
        affected_acct_ids.add(h.account_id)
        holding_dates_by_acct[h.account_id].add(h.snapshot_date)

    # Unlink transfer partners outside this batch
    if tx_ids:
        partners = list(
            db.scalars(select(Transaction).where(Transaction.transfer_pair_id.in_(tx_ids))).all()
        )
        for p in partners:
            p.transfer_pair_id = None
            if p.id not in tx_ids:
                p.is_transfer = False

    for t in txs:
        db.delete(t)
    for h in holdings:
        db.delete(h)

    batch.status = "rolled_back"
    db.flush()

    deleted_snapshots = 0
    deleted_accounts = 0

    for aid in list(affected_acct_ids):
        acc = db.get(Account, aid)
        if not acc:
            continue

        # Remove statement BalanceSnapshots created by this rolled-back batch's holdings
        for snap_dt in holding_dates_by_acct.get(aid, set()):
            rem_h_on_date = int(
                db.scalar(
                    select(func.count(InvestmentHolding.id)).where(
                        and_(
                            InvestmentHolding.account_id == aid,
                            InvestmentHolding.snapshot_date == snap_dt,
                        )
                    )
                )
                or 0
            )
            if rem_h_on_date == 0:
                snaps = list(
                    db.scalars(
                        select(BalanceSnapshot).where(
                            and_(
                                BalanceSnapshot.account_id == aid,
                                BalanceSnapshot.snapshot_date == snap_dt,
                                BalanceSnapshot.source == "statement",
                            )
                        )
                    ).all()
                )
                for s in snaps:
                    db.delete(s)
                    deleted_snapshots += 1

        # Remove statement BalanceSnapshot matching this batch's extracted balance (for non-holdings statements)
        if batch.balance_extracted is not None:
            target_bal = abs(batch.balance_extracted) if acc.is_liability else batch.balance_extracted
            matching_snaps = list(
                db.scalars(
                    select(BalanceSnapshot).where(
                        and_(
                            BalanceSnapshot.account_id == aid,
                            BalanceSnapshot.source == "statement",
                            BalanceSnapshot.balance == target_bal,
                        )
                    )
                ).all()
            )
            for s in matching_snaps:
                db.delete(s)
                deleted_snapshots += 1

        db.flush()

        rem_txs = int(
            db.scalar(select(func.count(Transaction.id)).where(Transaction.account_id == aid)) or 0
        )
        rem_holdings = int(
            db.scalar(select(func.count(InvestmentHolding.id)).where(InvestmentHolding.account_id == aid)) or 0
        )
        rem_batches = int(
            db.scalar(
                select(func.count(ImportBatch.id)).where(
                    and_(ImportBatch.account_id == aid, ImportBatch.status == "committed")
                )
            )
            or 0
        )
        has_manual_snap = int(
            db.scalar(
                select(func.count(BalanceSnapshot.id)).where(
                    and_(BalanceSnapshot.account_id == aid, BalanceSnapshot.source == "manual")
                )
            )
            or 0
        ) > 0

        if rem_txs == 0 and rem_holdings == 0 and rem_batches == 0:
            # Drop any leftover statement snapshots for this completely rolled-back account
            leftover_snaps = list(
                db.scalars(
                    select(BalanceSnapshot).where(
                        and_(BalanceSnapshot.account_id == aid, BalanceSnapshot.source == "statement")
                    )
                ).all()
            )
            for s in leftover_snaps:
                db.delete(s)
                deleted_snapshots += 1
            db.flush()

            if not has_manual_snap:
                db.delete(acc)
                deleted_accounts += 1
                continue

        # Refresh surviving account balance & last_imported_at from remaining data
        latest_snap = db.scalar(
            select(BalanceSnapshot)
            .where(BalanceSnapshot.account_id == aid)
            .order_by(BalanceSnapshot.snapshot_date.desc())
            .limit(1)
        )
        acc.current_balance = latest_snap.balance if latest_snap else Decimal("0.00")

        latest_batch = db.scalar(
            select(ImportBatch.imported_at)
            .where(and_(ImportBatch.account_id == aid, ImportBatch.status == "committed"))
            .order_by(ImportBatch.imported_at.desc())
            .limit(1)
        )
        acc.last_imported_at = latest_batch

    db.commit()
    if txs:
        detect_recurring_series(db)
    return {
        "batch_id": str(batch.id),
        "deleted_transactions": len(txs),
        "deleted_holdings": len(holdings),
        "deleted_snapshots": deleted_snapshots,
        "deleted_accounts": deleted_accounts,
        "status": "rolled_back",
    }


def list_watched_folder_files(db: Session) -> list[dict[str, Any]]:
    folder = Path(settings.imports_dir)
    if not folder.exists() or not folder.is_dir():
        return []

    committed_shas = set(
        db.scalars(select(ImportBatch.file_sha256).where(ImportBatch.status == "committed")).all()
    )
    items: list[dict[str, Any]] = []
    for entry in sorted(folder.iterdir()):
        if not entry.is_file() or entry.name.startswith("."):
            continue
        if entry.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        raw = entry.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        items.append(
            {
                "filename": entry.name,
                "size_bytes": len(raw),
                "modified_at": datetime.fromtimestamp(os.path.getmtime(entry), tz=timezone.utc).isoformat(),
                "file_sha256": sha,
                "already_imported": sha in committed_shas,
            }
        )
    return items
