from __future__ import annotations

import hashlib
import os
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Account, BalanceSnapshot, Category, ImportBatch, Institution, Transaction
from app.services.fx import FxConverter
from app.services.parsers import detect_and_parse
from app.services.parsers.base import ParsedStatement, compute_import_hash
from app.services.recurring import detect_recurring_series
from app.services.rules_engine import apply_fallback_category_hints, apply_rules_to_transactions

SUPPORTED_EXTENSIONS = {".csv", ".xlsx", ".ofx", ".qfx", ".pdf"}
REMITTANCE_KEYWORDS = ("wise", "remitly", "xoom", "remittance", "swift", "wire", "nre", "nro")


def match_best_account(db: Session, stmt: ParsedStatement) -> Account | None:
    accounts = list(db.scalars(select(Account)).all())
    if not accounts:
        return None

    insts = {i.id: i for i in db.scalars(select(Institution)).all()}

    # 1. Exact mask_last4 + institution preset match
    if stmt.account_mask:
        for acc in accounts:
            inst = insts.get(acc.institution_id)
            if acc.mask_last4 == stmt.account_mask and (
                not inst or inst.parser_preset == stmt.institution_preset or stmt.institution_preset == "custom"
            ):
                return acc

    # 2. Match institution preset + account type + currency
    candidates: list[tuple[int, Account]] = []
    for acc in accounts:
        inst = insts.get(acc.institution_id)
        score = 0
        if inst and inst.parser_preset == stmt.institution_preset:
            score += 50
        elif inst and stmt.institution_name.lower() in inst.name.lower():
            score += 35
        if acc.currency.upper() == stmt.currency.upper():
            score += 20
        if acc.type == stmt.account_type_hint:
            score += 15
        if score >= 50:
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
) -> dict[str, Any]:
    file_sha = hashlib.sha256(content).hexdigest()
    prior_batch = db.scalar(
        select(ImportBatch).where(
            and_(ImportBatch.file_sha256 == file_sha, ImportBatch.status == "committed")
        )
    )

    stmt, confidence, csv_headers = detect_and_parse(
        filename=filename,
        content=content,
        forced_preset=forced_preset,
        custom_mapping=custom_mapping,
    )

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


def commit_statement(
    db: Session,
    filename: str,
    content: bytes,
    account_id: uuid.UUID | None = None,
    forced_preset: str | None = None,
    custom_mapping: dict[str, Any] | None = None,
    create_account_name: str | None = None,
) -> dict[str, Any]:
    file_sha = hashlib.sha256(content).hexdigest()
    stmt, _, _ = detect_and_parse(
        filename=filename,
        content=content,
        forced_preset=forced_preset,
        custom_mapping=custom_mapping,
    )

    account = db.get(Account, account_id) if account_id else match_best_account(db, stmt)
    if account is None:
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
        account = Account(
            institution_id=inst.id,
            name=create_account_name or f"{inst.name} ({stmt.account_type_hint.title()})",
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

    # Apply user rules first, then fallback keyword/bank-category hints
    apply_rules_to_transactions(db, new_txs)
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

    if stmt.ending_balance is not None:
        bal_val = abs(stmt.ending_balance) if account.is_liability else stmt.ending_balance
        account.current_balance = bal_val
        snap_date = stmt.balance_date or (
            max((t.posted_date for t in new_txs), default=datetime.now(timezone.utc).date())
        )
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
            existing_snap.source = "statement"
        else:
            db.add(
                BalanceSnapshot(
                    account_id=account.id,
                    snapshot_date=snap_date,
                    balance=bal_val,
                    currency=account.currency,
                    source="statement",
                )
            )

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
        "filename": filename,
        "parser_used": stmt.parser_name,
        "rows_total": len(stmt.transactions),
        "rows_imported": len(new_txs),
        "rows_skipped_duplicate": skipped,
        "transfers_paired": transfers_paired,
        "balance_extracted": str(stmt.ending_balance) if stmt.ending_balance is not None else None,
        "warnings": stmt.warnings,
    }


def rollback_import_batch(db: Session, batch_id: uuid.UUID) -> dict[str, Any]:
    batch = db.get(ImportBatch, batch_id)
    if not batch:
        raise ValueError("Import batch not found.")
    if batch.status == "rolled_back":
        return {"batch_id": str(batch.id), "deleted_transactions": 0, "status": "rolled_back"}

    txs = list(db.scalars(select(Transaction).where(Transaction.import_batch_id == batch.id)).all())
    tx_ids = {t.id for t in txs}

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

    batch.status = "rolled_back"
    db.commit()
    return {
        "batch_id": str(batch.id),
        "deleted_transactions": len(txs),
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
