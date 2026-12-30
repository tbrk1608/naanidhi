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
from app.services.parsers.base import (
    ParsedAccountSummary,
    ParsedHolding,
    ParsedStatement,
    compute_import_hash,
)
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
    return _compute_hashes_by_account([account_key] * len(stmt.transactions), stmt.transactions)


def _compute_hashes_by_account(account_keys: list[str], transactions: list[Any]) -> list[str]:
    seen_by_acct: dict[str, Counter[tuple[str, str, str, str]]] = defaultdict(Counter)
    hashes: list[str] = []
    for acct_key, tx in zip(account_keys, transactions):
        base_tuple = (
            tx.posted_date.isoformat(),
            f"{tx.amount:.2f}",
            tx.currency.upper(),
            " ".join(tx.raw_description.strip().lower().split()),
        )
        occ = seen_by_acct[acct_key][base_tuple]
        seen_by_acct[acct_key][base_tuple] += 1
        hashes.append(compute_import_hash(acct_key, tx, occurrence_index=occ))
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

    # Summarize distinct accounts detected in consolidated statements (e.g. Fidelity PDF / multi-account Positions CSV)
    all_accts = list(db.scalars(select(Account)).all())
    insts_by_id = {i.id: i for i in db.scalars(select(Institution)).all()}
    detected_accounts: list[dict[str, Any]] = []
    mask_to_existing: dict[str, Account] = {}
    mask_to_name: dict[str, str] = {}

    summaries = list(stmt.account_summaries or [])
    if not summaries:
        # Synthesize summaries if multiple masks appear across holdings/transactions without explicit summaries
        extra_masks = sorted(
            {m for m in [*(h.account_mask for h in stmt.holdings), *(t.account_mask for t in stmt.transactions)] if m}
        )
        if len(extra_masks) > 1:
            for em in extra_masks:
                h_name = next((h.account_name for h in stmt.holdings if h.account_mask == em and h.account_name), None)
                summaries.append(
                    ParsedAccountSummary(
                        account_mask=em,
                        account_name=h_name or f"{stmt.institution_name} ({em})",
                        account_type_hint=stmt.account_type_hint or "investment",
                        ending_balance=None,
                        currency=stmt.currency,
                    )
                )

    for summary in summaries:
        s_mask = summary.account_mask
        mask_to_name[s_mask] = summary.account_name
        h_count = sum(1 for h in stmt.holdings if h.account_mask == s_mask)
        t_count = sum(1 for t in stmt.transactions if t.account_mask == s_mask)
        h_val = sum((h.current_value for h in stmt.holdings if h.account_mask == s_mask), Decimal("0.00"))
        bal = summary.ending_balance if summary.ending_balance is not None else (h_val if h_count > 0 else None)
        existing_match = next(
            (
                a
                for a in all_accts
                if a.mask_last4 == s_mask
                and (
                    not insts_by_id.get(a.institution_id)
                    or insts_by_id[a.institution_id].parser_preset == stmt.institution_preset
                )
            ),
            None,
        )
        if existing_match:
            mask_to_existing[s_mask] = existing_match
        detected_accounts.append(
            {
                "account_mask": s_mask,
                "account_name": summary.account_name,
                "account_type": summary.account_type_hint,
                "ending_balance": str(bal) if bal is not None else None,
                "holdings_count": h_count,
                "transactions_count": t_count,
                "currency": summary.currency,
                "matched_account_name": existing_match.name if existing_match else None,
            }
        )

    matched_account = db.get(Account, account_id) if account_id else match_best_account(db, stmt)
    is_multi_preview = len(detected_accounts) > 1 and account_id is None
    default_acct_key = str(matched_account.id) if matched_account else f"unmatched:{stmt.institution_preset}"

    tx_acct_keys: list[str] = []
    has_any_matched_acct = matched_account is not None or bool(mask_to_existing)
    for tx in stmt.transactions:
        if is_multi_preview and tx.account_mask:
            ex = mask_to_existing.get(tx.account_mask)
            tx_acct_keys.append(str(ex.id) if ex else f"unmatched:{stmt.institution_preset}:{tx.account_mask}")
        else:
            tx_acct_keys.append(default_acct_key)

    hashes = _compute_hashes_by_account(tx_acct_keys, stmt.transactions)

    existing_hashes: set[str] = set()
    if has_any_matched_acct and hashes:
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
        "matched_account_name": (
            f"{len(detected_accounts)} accounts detected"
            if is_multi_preview
            else (matched_account.name if matched_account else None)
        ),
        "detected_accounts": detected_accounts,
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
                "account_mask": tx.account_mask,
                "account_name": mask_to_name.get(tx.account_mask) if tx.account_mask else None,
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

    # Collect per-account summaries when a consolidated statement spans multiple accounts
    summary_by_mask: dict[str, ParsedAccountSummary] = {}
    for s in (stmt.account_summaries or []):
        if s.account_mask and s.account_mask not in summary_by_mask:
            summary_by_mask[s.account_mask] = s
    # Also discover masks appearing in holdings/transactions not already in account_summaries
    extra_masks_ordered: list[str] = list(summary_by_mask.keys())
    for m in [*(h.account_mask for h in stmt.holdings), *(t.account_mask for t in stmt.transactions)]:
        if m and m not in summary_by_mask and m not in extra_masks_ordered:
            extra_masks_ordered.append(m)

    is_multi_acct = len(extra_masks_ordered) > 1 and account_id is None

    acct_objs: dict[uuid.UUID, Account] = {}
    mask_to_acct: dict[str, Account] = {}
    acct_totals: dict[uuid.UUID, Decimal] = defaultdict(lambda: Decimal("0.00"))
    acct_auth_bal: dict[uuid.UUID, Decimal] = {}
    acct_holding_counts: dict[uuid.UUID, int] = defaultdict(int)
    acct_tx_counts: dict[uuid.UUID, int] = defaultdict(int)

    account: Account | None = None
    account_auto_created = False

    if is_multi_acct:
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

        for mask_key in extra_masks_ordered:
            summary = summary_by_mask.get(mask_key)
            existing_acc = db.scalar(
                select(Account).where(
                    and_(
                        Account.institution_id == inst.id,
                        Account.mask_last4 == mask_key,
                    )
                )
            )
            if existing_acc:
                target = existing_acc
            else:
                holding_name = next(
                    (h.account_name for h in stmt.holdings if h.account_mask == mask_key and h.account_name),
                    None,
                )
                raw_name = (
                    (summary.account_name if summary and summary.account_name else None)
                    or holding_name
                    or f"{inst.name} ({mask_key})"
                )
                if not raw_name.lower().startswith(inst.name.lower()):
                    raw_name = f"{inst.name} {raw_name}"
                acct_type = (
                    norm_type
                    or (summary.account_type_hint if summary and summary.account_type_hint else None)
                    or "investment"
                )
                target = Account(
                    institution_id=inst.id,
                    name=raw_name[:140],
                    type=acct_type,
                    mask_last4=mask_key,
                    current_balance=(summary.ending_balance if summary and summary.ending_balance is not None else Decimal("0.00")),
                    currency=(summary.currency if summary and summary.currency else stmt.currency),
                    include_in_net_worth=True,
                )
                db.add(target)
                db.flush()
            mask_to_acct[mask_key] = target
            acct_objs[target.id] = target
            if summary and summary.ending_balance is not None:
                acct_auth_bal[target.id] = summary.ending_balance.quantize(Decimal("0.01"))
            if account is None:
                account = target
    else:
        account = db.get(Account, account_id) if account_id else match_best_account(db, stmt)
        if account is not None and norm_type is not None and account.type != norm_type:
            account.type = norm_type
        if account is None:
            account_auto_created = True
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
            only_summary = next(iter(summary_by_mask.values()), None)
            if only_summary and only_summary.account_name:
                raw_name = only_summary.account_name
                if not raw_name.lower().startswith(inst.name.lower()):
                    raw_name = f"{inst.name} {raw_name}"
                default_name = raw_name[:140]
            else:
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
        if len(summary_by_mask) == 1:
            only_summary = next(iter(summary_by_mask.values()))
            if only_summary.ending_balance is not None and account_id is None:
                acct_objs[account.id] = account
                acct_auth_bal[account.id] = only_summary.ending_balance.quantize(Decimal("0.01"))

    assert account is not None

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

    # Resolve target account for every transaction (routes per account_mask on consolidated statements)
    tx_targets: list[Account] = [
        (mask_to_acct.get(parsed.account_mask, account) if (is_multi_acct and parsed.account_mask) else account)
        for parsed in stmt.transactions
    ]
    tx_acct_keys = [str(t_acct.id) for t_acct in tx_targets]
    hashes = _compute_hashes_by_account(tx_acct_keys, stmt.transactions)
    existing_hashes = (
        set(db.scalars(select(Transaction.import_hash).where(Transaction.import_hash.in_(hashes))).all())
        if hashes
        else set()
    )

    new_txs: list[Transaction] = []
    new_tx_suggested_cats: list[str | None] = []
    skipped = 0
    ext = Path(filename).suffix.lstrip(".").lower() or "csv"

    for idx, parsed in enumerate(stmt.transactions):
        h = hashes[idx]
        if h in existing_hashes:
            skipped += 1
            continue
        existing_hashes.add(h)
        target_acct = tx_targets[idx]
        tx = Transaction(
            account_id=target_acct.id,
            import_batch_id=batch.id,
            posted_date=parsed.posted_date,
            amount=parsed.amount,
            currency=parsed.currency or target_acct.currency,
            raw_description=parsed.raw_description,
            merchant_name=parsed.merchant_name,
            is_pending=parsed.is_pending,
            import_hash=h,
            source=ext,
            tags=[],
        )
        db.add(tx)
        new_txs.append(tx)
        new_tx_suggested_cats.append(parsed.suggested_category)
        acct_tx_counts[target_acct.id] += 1

    db.flush()

    # Apply user rules first, then learned merchant history, then parser/keyword fallback hints
    apply_rules_to_transactions(db, new_txs)
    apply_learned_merchant_history(db, new_txs)
    for idx, tx in enumerate(new_txs):
        apply_fallback_category_hints(db, tx, bank_category=new_tx_suggested_cats[idx])

    # Pair credit-card payments, transfers, and US->India remittances
    transfers_paired = pair_transfers_and_remittances(db, new_txs)

    # Update account balance & snapshot if statement carried an ending balance
    now = datetime.now(timezone.utc)
    account.last_imported_at = now
    inst = db.get(Institution, account.institution_id)
    if inst:
        inst.last_imported_at = now

    holdings_imported = 0
    accounts_imported: list[dict[str, Any]] = []
    snap_date = stmt.balance_date or datetime.now(timezone.utc).date()

    if stmt.holdings:
        distinct_masks = {h.account_mask for h in stmt.holdings if h.account_mask}
        if is_multi_acct:
            distinct_masks |= set(mask_to_acct.keys())
        # Aggregate duplicate symbols within the same account/date (rare multi-lot rows)
        grouped: dict[tuple[uuid.UUID, str], dict[str, Any]] = {}
        for h in stmt.holdings:
            if is_multi_acct and h.account_mask and h.account_mask in mask_to_acct:
                target_acct = mask_to_acct[h.account_mask]
            else:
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
            acct_holding_counts[target_acct_id] += 1

    if acct_objs:
        for aid, a_obj in acct_objs.items():
            # Prefer authoritative Ending Account Value from statement summary when present; else sum of holdings
            bal_to_save = acct_auth_bal.get(aid)
            if bal_to_save is None and aid in acct_totals:
                bal_to_save = acct_totals[aid].quantize(Decimal("0.01"))
            a_obj.last_imported_at = now
            if bal_to_save is not None:
                latest_snap = db.scalar(
                    select(BalanceSnapshot)
                    .where(BalanceSnapshot.account_id == aid)
                    .order_by(BalanceSnapshot.snapshot_date.desc())
                    .limit(1)
                )
                if not latest_snap or snap_date >= latest_snap.snapshot_date:
                    a_obj.current_balance = bal_to_save
                _upsert_balance_snapshot(db, a_obj, snap_date, bal_to_save, source="statement")
            accounts_imported.append(
                {
                    "account_id": str(a_obj.id),
                    "account_name": a_obj.name,
                    "account_mask": a_obj.mask_last4,
                    "account_type": a_obj.type,
                    "balance": str(bal_to_save) if bal_to_save is not None else str(a_obj.current_balance),
                    "holdings_imported": acct_holding_counts.get(aid, 0),
                    "transactions_imported": acct_tx_counts.get(aid, 0),
                }
            )

        # Avoid leaving an empty unmasked placeholder account (e.g. "Fidelity (Investment)")
        if account_auto_created and not new_txs and account.id not in acct_objs:
            first_real_id = next(iter(acct_objs.keys()))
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
        "account_name": (
            f"{len(accounts_imported)} accounts ({', '.join(a['account_name'] for a in accounts_imported)})"
            if len(accounts_imported) > 1
            else account.name
        ),
        "account_type": account.type,
        "accounts_imported": accounts_imported,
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
