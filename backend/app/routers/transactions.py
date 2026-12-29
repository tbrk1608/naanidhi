from __future__ import annotations

import hashlib
import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Account, Category, Transaction, TransactionSplit
from app.routers.auth import require_unlocked
from app.schemas import (
    LearnMerchantRequest,
    TransactionBulkUpdate,
    TransactionCreate,
    TransactionOut,
    TransactionPageOut,
    TransactionSplitIn,
    TransactionSplitOut,
    TransactionUpdate,
)
from app.services.fx import FxConverter
from app.services.ingestion import pair_transfers_and_remittances
from app.services.rules_engine import (
    apply_learned_merchant_history,
    apply_rules_to_transactions,
    upsert_learned_merchant_rule,
)

router = APIRouter(prefix="/api/transactions", tags=["transactions"], dependencies=[Depends(require_unlocked)])


def _serialize_tx(tx: Transaction, fx: FxConverter, display_currency: str) -> TransactionOut:
    return TransactionOut(
        id=tx.id,
        account_id=tx.account_id,
        account_name=tx.account.name if tx.account else "",
        institution_name=tx.account.institution.name if tx.account and tx.account.institution else "",
        import_batch_id=tx.import_batch_id,
        category_id=tx.category_id,
        category_name=tx.category.name if tx.category else None,
        category_group=tx.category.group_name if tx.category else None,
        category_color=tx.category.color if tx.category else None,
        transfer_pair_id=tx.transfer_pair_id,
        recurring_series_id=tx.recurring_series_id,
        posted_date=tx.posted_date,
        amount=tx.amount,
        display_amount=fx.convert(tx.amount, tx.currency, display_currency, tx.posted_date),
        currency=tx.currency,
        display_currency=display_currency,
        raw_description=tx.raw_description,
        merchant_name=tx.merchant_name,
        is_pending=tx.is_pending,
        is_transfer=tx.is_transfer,
        is_excluded=tx.is_excluded,
        source=tx.source,
        tags=list(tx.tags or []),
        notes=tx.notes,
        splits=[
            TransactionSplitOut(
                id=s.id,
                category_id=s.category_id,
                category_name=s.category.name if s.category else None,
                amount=s.amount,
                notes=s.notes,
            )
            for s in (tx.splits or [])
        ],
    )


@router.get("", response_model=TransactionPageOut)
def list_transactions(
    search: str | None = Query(default=None),
    account_id: uuid.UUID | None = Query(default=None),
    category_id: uuid.UUID | None = Query(default=None),
    uncategorized_only: bool = Query(default=False),
    transfers_only: bool = Query(default=False),
    hide_transfers: bool = Query(default=False),
    currency_filter: str | None = Query(default=None),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    min_amount: Decimal | None = Query(default=None),
    max_amount: Decimal | None = Query(default=None),
    tag: str | None = Query(default=None),
    display_currency: str = Query(default="USD"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=250),
    db: Session = Depends(get_db),
) -> TransactionPageOut:
    fx = FxConverter(db)
    stmt = (
        select(Transaction)
        .options(
            selectinload(Transaction.account).selectinload(Account.institution),
            selectinload(Transaction.category),
            selectinload(Transaction.splits).selectinload(TransactionSplit.category),
        )
        .order_by(desc(Transaction.posted_date), desc(Transaction.created_at))
    )

    if account_id:
        stmt = stmt.where(Transaction.account_id == account_id)
    if category_id:
        stmt = stmt.where(Transaction.category_id == category_id)
    if uncategorized_only:
        stmt = stmt.where(Transaction.category_id.is_(None), Transaction.is_transfer.is_(False))
    if transfers_only:
        stmt = stmt.where(Transaction.is_transfer.is_(True))
    elif hide_transfers:
        stmt = stmt.where(Transaction.is_transfer.is_(False))
    if start_date:
        stmt = stmt.where(Transaction.posted_date >= start_date)
    if end_date:
        stmt = stmt.where(Transaction.posted_date <= end_date)
    if currency_filter and currency_filter.upper() != "ALL":
        stmt = stmt.where(Transaction.currency == currency_filter.upper())

    all_rows = list(db.scalars(stmt).all())

    # Apply text, tag, and absolute amount filters cleanly across SQLite/Postgres
    if search:
        s_low = search.strip().lower()
        all_rows = [
            t
            for t in all_rows
            if s_low in f"{t.merchant_name} {t.raw_description} {t.notes or ''} {t.account.name if t.account else ''}".lower()
        ]
    if tag:
        t_low = tag.strip().lower()
        all_rows = [t for t in all_rows if any(t_low == tg.lower() for tg in (t.tags or []))]
    if min_amount is not None:
        all_rows = [t for t in all_rows if abs(t.amount) >= min_amount]
    if max_amount is not None:
        all_rows = [t for t in all_rows if abs(t.amount) <= max_amount]

    disp_curr = display_currency.upper()
    total_inflow = Decimal("0.00")
    total_outflow = Decimal("0.00")
    for t in all_rows:
        if t.is_transfer or t.is_excluded:
            continue
        disp = fx.convert(t.amount, t.currency, disp_curr, t.posted_date)
        if disp > 0:
            total_inflow += disp
        elif disp < 0:
            total_outflow += abs(disp)

    total = len(all_rows)
    start_idx = (page - 1) * page_size
    page_rows = all_rows[start_idx : start_idx + page_size]

    return TransactionPageOut(
        items=[_serialize_tx(t, fx, disp_curr) for t in page_rows],
        total=total,
        page=page,
        page_size=page_size,
        total_inflow=total_inflow.quantize(Decimal("0.01")),
        total_outflow=total_outflow.quantize(Decimal("0.01")),
        display_currency=disp_curr,
    )


@router.post("", response_model=TransactionOut, status_code=201)
def create_transaction(
    payload: TransactionCreate,
    display_currency: str = Query(default="USD"),
    db: Session = Depends(get_db),
) -> TransactionOut:
    acc = db.scalar(select(Account).where(Account.id == payload.account_id).options(selectinload(Account.institution)))
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found.")
    raw_desc = payload.raw_description or payload.merchant_name
    uniq = hashlib.sha256(f"manual|{acc.id}|{payload.posted_date}|{payload.amount}|{raw_desc}|{uuid.uuid4()}".encode()).hexdigest()
    tx = Transaction(
        account_id=acc.id,
        category_id=payload.category_id,
        posted_date=payload.posted_date,
        amount=payload.amount,
        currency=acc.currency,
        raw_description=raw_desc,
        merchant_name=payload.merchant_name,
        is_transfer=payload.is_transfer,
        is_excluded=payload.is_excluded,
        import_hash=uniq,
        source="manual",
        tags=payload.tags,
        notes=payload.notes,
    )
    db.add(tx)
    db.flush()
    if payload.category_id is None:
        apply_rules_to_transactions(db, [tx])
        apply_learned_merchant_history(db, [tx])
    pair_transfers_and_remittances(db, [tx])
    db.commit()
    tx = db.scalar(
        select(Transaction)
        .where(Transaction.id == tx.id)
        .options(
            selectinload(Transaction.account).selectinload(Account.institution),
            selectinload(Transaction.category),
            selectinload(Transaction.splits).selectinload(TransactionSplit.category),
        )
    )
    return _serialize_tx(tx, FxConverter(db), display_currency.upper())


@router.get("/merchant-count")
def count_matching_merchant(
    merchant_name: str = Query(..., min_length=1),
    exclude_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    stmt = select(func.count(Transaction.id)).where(
        func.lower(Transaction.merchant_name) == merchant_name.strip().lower()
    )
    if exclude_id:
        stmt = stmt.where(Transaction.id != exclude_id)
    count = int(db.scalar(stmt) or 0)
    return {"count": count}


@router.post("/learn-merchant")
def learn_merchant_category(
    payload: LearnMerchantRequest,
    db: Session = Depends(get_db),
) -> dict:
    try:
        result = upsert_learned_merchant_rule(
            db,
            merchant_name=payload.merchant_name,
            category_id=payload.category_id,
            apply_to_existing=payload.apply_to_existing,
            save_rule=payload.save_rule,
            only_uncategorized=payload.only_uncategorized,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    return result


@router.patch("/{transaction_id}", response_model=TransactionOut)
def update_transaction(
    transaction_id: uuid.UUID,
    payload: TransactionUpdate,
    display_currency: str = Query(default="USD"),
    db: Session = Depends(get_db),
) -> TransactionOut:
    tx = db.scalar(
        select(Transaction)
        .where(Transaction.id == transaction_id)
        .options(
            selectinload(Transaction.account).selectinload(Account.institution),
            selectinload(Transaction.category),
            selectinload(Transaction.splits).selectinload(TransactionSplit.category),
        )
    )
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found.")

    data = payload.model_dump(exclude_unset=True)
    clear_cat = data.pop("clear_category", False)
    if clear_cat:
        tx.category_id = None
    for k, v in data.items():
        setattr(tx, k, v)
    db.commit()
    db.refresh(tx)
    tx = db.scalar(
        select(Transaction)
        .where(Transaction.id == tx.id)
        .options(
            selectinload(Transaction.account).selectinload(Account.institution),
            selectinload(Transaction.category),
            selectinload(Transaction.splits).selectinload(TransactionSplit.category),
        )
    )
    return _serialize_tx(tx, FxConverter(db), display_currency.upper())


@router.post("/bulk-update")
def bulk_update_transactions(
    payload: TransactionBulkUpdate,
    db: Session = Depends(get_db),
) -> dict[str, int]:
    txs = list(db.scalars(select(Transaction).where(Transaction.id.in_(payload.transaction_ids))).all())
    for tx in txs:
        if payload.category_id is not None:
            tx.category_id = payload.category_id
        if payload.is_transfer is not None:
            tx.is_transfer = payload.is_transfer
        if payload.is_excluded is not None:
            tx.is_excluded = payload.is_excluded
        if payload.add_tag:
            tags = list(tx.tags or [])
            if payload.add_tag not in tags:
                tags.append(payload.add_tag)
                tx.tags = tags
    db.commit()
    return {"updated": len(txs)}


@router.put("/{transaction_id}/splits", response_model=TransactionOut)
def set_transaction_splits(
    transaction_id: uuid.UUID,
    splits: list[TransactionSplitIn],
    display_currency: str = Query(default="USD"),
    db: Session = Depends(get_db),
) -> TransactionOut:
    tx = db.scalar(
        select(Transaction)
        .where(Transaction.id == transaction_id)
        .options(
            selectinload(Transaction.account).selectinload(Account.institution),
            selectinload(Transaction.category),
            selectinload(Transaction.splits),
        )
    )
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found.")

    if splits:
        split_sum = sum((s.amount for s in splits), Decimal("0.00"))
        if abs(split_sum - tx.amount) > Decimal("0.01"):
            raise HTTPException(
                status_code=400,
                detail=f"Split amounts ({split_sum}) must sum to transaction amount ({tx.amount}).",
            )

    for existing in list(tx.splits):
        db.delete(existing)
    db.flush()

    for sp in splits:
        db.add(
            TransactionSplit(
                transaction_id=tx.id,
                category_id=sp.category_id,
                amount=sp.amount,
                notes=sp.notes,
            )
        )
    db.commit()
    tx = db.scalar(
        select(Transaction)
        .where(Transaction.id == tx.id)
        .options(
            selectinload(Transaction.account).selectinload(Account.institution),
            selectinload(Transaction.category),
            selectinload(Transaction.splits).selectinload(TransactionSplit.category),
        )
    )
    return _serialize_tx(tx, FxConverter(db), display_currency.upper())


@router.post("/pair-transfers")
def run_transfer_pairing(db: Session = Depends(get_db)) -> dict[str, int]:
    txs = list(db.scalars(select(Transaction).where(Transaction.transfer_pair_id.is_(None))).all())
    paired = pair_transfers_and_remittances(db, txs)
    db.commit()
    return {"transfers_paired": paired}


@router.delete("/{transaction_id}")
def delete_transaction(transaction_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, bool]:
    tx = db.get(Transaction, transaction_id)
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    if tx.transfer_pair_id:
        partner = db.get(Transaction, tx.transfer_pair_id)
        if partner:
            partner.transfer_pair_id = None
    db.delete(tx)
    db.commit()
    return {"deleted": True}
