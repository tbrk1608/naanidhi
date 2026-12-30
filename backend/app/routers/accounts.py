from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, func, select, update
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import (
    Account,
    BalanceSnapshot,
    ImportBatch,
    Institution,
    InvestmentHolding,
    RecurringSeries,
    Rule,
    Transaction,
)
from app.routers.auth import require_unlocked
from app.schemas import AccountCreate, AccountMergeRequest, AccountOut, AccountUpdate, BalanceSnapshotCreate
from app.services.analytics import compute_net_worth
from app.services.fx import FxConverter

router = APIRouter(prefix="/api/accounts", tags=["accounts"], dependencies=[Depends(require_unlocked)])


def _serialize_account(
    acc: Account, fx: FxConverter, display_currency: str, tx_count: int = 0
) -> AccountOut:
    now = datetime.now(timezone.utc)
    days = None
    if acc.last_imported_at:
        ts = acc.last_imported_at if acc.last_imported_at.tzinfo else acc.last_imported_at.replace(tzinfo=timezone.utc)
        days = (now - ts).days
    return AccountOut(
        id=acc.id,
        institution_id=acc.institution_id,
        institution_name=acc.institution.name if acc.institution else "",
        institution_color=acc.institution.logo_color if acc.institution else "#0F766E",
        parser_preset=acc.institution.parser_preset if acc.institution else "custom",
        name=acc.name,
        type=acc.type,
        is_liability=acc.is_liability,
        mask_last4=acc.mask_last4,
        current_balance=acc.current_balance,
        display_balance=fx.convert(acc.current_balance, acc.currency, display_currency),
        display_currency=display_currency,
        currency=acc.currency,
        include_in_net_worth=acc.include_in_net_worth,
        is_hidden=acc.is_hidden,
        last_imported_at=acc.last_imported_at,
        days_since_import=days,
        transaction_count=tx_count,
    )


@router.get("", response_model=list[AccountOut])
def list_accounts(
    display_currency: str = Query(default="USD"),
    currency_filter: str | None = Query(default=None),
    include_hidden: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[AccountOut]:
    fx = FxConverter(db)
    stmt = select(Account).options(selectinload(Account.institution)).order_by(Account.type.asc(), Account.name.asc())
    if not include_hidden:
        stmt = stmt.where(Account.is_hidden.is_(False))
    accounts = list(db.scalars(stmt).all())
    if currency_filter and currency_filter.upper() != "ALL":
        accounts = [a for a in accounts if a.currency.upper() == currency_filter.upper()]

    tx_counts = dict(
        db.execute(select(Transaction.account_id, func.count(Transaction.id)).group_by(Transaction.account_id)).all()
    )
    return [_serialize_account(a, fx, display_currency.upper(), int(tx_counts.get(a.id, 0))) for a in accounts]


@router.get("/net-worth")
def get_net_worth(
    display_currency: str = Query(default="USD"),
    currency_filter: str | None = Query(default=None),
    months: int = Query(default=6, ge=1, le=60),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    return compute_net_worth(
        db,
        display_currency=display_currency.upper(),
        currency_filter=currency_filter,
        months=months,
        start_date=start_date,
        end_date=end_date,
    )


@router.post("", response_model=AccountOut, status_code=201)
def create_account(
    payload: AccountCreate,
    display_currency: str = Query(default="USD"),
    db: Session = Depends(get_db),
) -> AccountOut:
    inst = db.get(Institution, payload.institution_id)
    if not inst:
        raise HTTPException(status_code=404, detail="Institution not found.")
    data = payload.model_dump()
    effective_date = data.pop("effective_date", None) or date.today()
    acc = Account(**data)
    db.add(acc)
    db.flush()
    db.add(
        BalanceSnapshot(
            account_id=acc.id,
            snapshot_date=effective_date,
            balance=acc.current_balance,
            currency=acc.currency,
            source="manual",
        )
    )
    db.commit()
    db.refresh(acc)
    acc.institution = inst
    return _serialize_account(acc, FxConverter(db), display_currency.upper(), 0)


@router.patch("/{account_id}", response_model=AccountOut)
def update_account(
    account_id: uuid.UUID,
    payload: AccountUpdate,
    display_currency: str = Query(default="USD"),
    db: Session = Depends(get_db),
) -> AccountOut:
    acc = db.scalar(
        select(Account).where(Account.id == account_id).options(selectinload(Account.institution))
    )
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found.")
    data = payload.model_dump(exclude_unset=True)
    old_currency = (acc.currency or "USD").upper()
    if "currency" in data and data["currency"]:
        data["currency"] = data["currency"].upper()
    balance_changed = "current_balance" in data and data["current_balance"] != acc.current_balance
    currency_changed = "currency" in data and data["currency"] and data["currency"] != old_currency
    for k, v in data.items():
        setattr(acc, k, v)
    if currency_changed:
        db.execute(
            update(Transaction).where(Transaction.account_id == acc.id).values(currency=acc.currency)
        )
        db.execute(
            update(BalanceSnapshot).where(BalanceSnapshot.account_id == acc.id).values(currency=acc.currency)
        )
    if balance_changed:
        today = date.today()
        snap = db.scalar(
            select(BalanceSnapshot).where(
                and_(BalanceSnapshot.account_id == acc.id, BalanceSnapshot.snapshot_date == today)
            )
        )
        if snap:
            snap.balance = acc.current_balance
            snap.currency = acc.currency
            snap.source = "manual"
        else:
            db.add(
                BalanceSnapshot(
                    account_id=acc.id,
                    snapshot_date=today,
                    balance=acc.current_balance,
                    currency=acc.currency,
                    source="manual",
                )
            )
    db.commit()
    db.refresh(acc)
    tx_count = int(db.scalar(select(func.count(Transaction.id)).where(Transaction.account_id == acc.id)) or 0)
    return _serialize_account(acc, FxConverter(db), display_currency.upper(), tx_count)


@router.post("/{account_id}/snapshots", status_code=201)
def record_balance_snapshot(
    account_id: uuid.UUID,
    payload: BalanceSnapshotCreate,
    db: Session = Depends(get_db),
) -> dict:
    acc = db.get(Account, account_id)
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found.")
    existing = db.scalar(
        select(BalanceSnapshot).where(
            and_(
                BalanceSnapshot.account_id == acc.id,
                BalanceSnapshot.snapshot_date == payload.snapshot_date,
            )
        )
    )
    if existing:
        existing.balance = payload.balance
        existing.source = payload.source
    else:
        db.add(
            BalanceSnapshot(
                account_id=acc.id,
                snapshot_date=payload.snapshot_date,
                balance=payload.balance,
                currency=acc.currency,
                source=payload.source,
            )
        )
    # Update current balance if this snapshot is the latest
    latest_date = db.scalar(
        select(func.max(BalanceSnapshot.snapshot_date)).where(BalanceSnapshot.account_id == acc.id)
    )
    if latest_date is None or payload.snapshot_date >= latest_date:
        acc.current_balance = payload.balance
    db.commit()
    return {"account_id": str(acc.id), "snapshot_date": payload.snapshot_date.isoformat(), "balance": float(payload.balance)}


@router.get("/{account_id}/snapshots")
def list_account_snapshots(account_id: uuid.UUID, db: Session = Depends(get_db)) -> list[dict]:
    rows = list(
        db.scalars(
            select(BalanceSnapshot)
            .where(BalanceSnapshot.account_id == account_id)
            .order_by(BalanceSnapshot.snapshot_date.asc())
        ).all()
    )
    return [
        {
            "id": str(r.id),
            "snapshot_date": r.snapshot_date.isoformat(),
            "balance": float(r.balance),
            "currency": r.currency,
            "source": r.source,
        }
        for r in rows
    ]


@router.delete("/{account_id}/snapshots/{snapshot_id}")
def delete_account_snapshot(
    account_id: uuid.UUID,
    snapshot_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> dict:
    acc = db.get(Account, account_id)
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found.")
    snap = db.scalar(
        select(BalanceSnapshot).where(
            and_(BalanceSnapshot.id == snapshot_id, BalanceSnapshot.account_id == account_id)
        )
    )
    if not snap:
        raise HTTPException(status_code=404, detail="Snapshot not found.")
    db.delete(snap)
    db.flush()
    latest = db.scalar(
        select(BalanceSnapshot)
        .where(BalanceSnapshot.account_id == account_id)
        .order_by(BalanceSnapshot.snapshot_date.desc())
        .limit(1)
    )
    if latest is not None:
        acc.current_balance = latest.balance
    db.commit()
    return {"deleted": True, "current_balance": float(acc.current_balance)}


@router.post("/{account_id}/merge")
def merge_account(
    account_id: uuid.UUID,
    payload: AccountMergeRequest,
    db: Session = Depends(get_db),
) -> dict:
    source = db.get(Account, account_id)
    if not source:
        raise HTTPException(status_code=404, detail="Source account not found.")
    if payload.target_account_id == account_id:
        raise HTTPException(status_code=400, detail="Cannot merge an account into itself.")
    target = db.get(Account, payload.target_account_id)
    if not target:
        raise HTTPException(status_code=404, detail="Target account not found.")

    source_name = source.name
    target_name = target.name
    source_id_str = str(source.id)
    target_id_str = str(target.id)

    # 1. Move transactions from source -> target
    tx_count = int(
        db.scalar(select(func.count(Transaction.id)).where(Transaction.account_id == source.id)) or 0
    )
    if tx_count:
        db.execute(
            update(Transaction)
            .where(Transaction.account_id == source.id)
            .values(account_id=target.id)
        )

    # 2. Move investment holdings (keep target's row on exact (snapshot_date, symbol) conflicts)
    target_holding_keys = set(
        db.execute(
            select(InvestmentHolding.snapshot_date, InvestmentHolding.symbol).where(
                InvestmentHolding.account_id == target.id
            )
        ).all()
    )
    source_holdings = list(
        db.scalars(select(InvestmentHolding).where(InvestmentHolding.account_id == source.id)).all()
    )
    holdings_moved = 0
    for h in source_holdings:
        if (h.snapshot_date, h.symbol) in target_holding_keys:
            db.delete(h)
        else:
            h.account_id = target.id
            holdings_moved += 1

    # 3. Move balance snapshots (keep target's row on same snapshot_date conflicts)
    target_snap_dates = set(
        db.scalars(
            select(BalanceSnapshot.snapshot_date).where(BalanceSnapshot.account_id == target.id)
        ).all()
    )
    source_snaps = list(
        db.scalars(select(BalanceSnapshot).where(BalanceSnapshot.account_id == source.id)).all()
    )
    snapshots_moved = 0
    for s in source_snaps:
        if s.snapshot_date in target_snap_dates:
            db.delete(s)
        else:
            s.account_id = target.id
            snapshots_moved += 1

    # 4. Reassign import batches & recurring series
    batches_moved = int(
        db.scalar(select(func.count(ImportBatch.id)).where(ImportBatch.account_id == source.id)) or 0
    )
    if batches_moved:
        db.execute(
            update(ImportBatch)
            .where(ImportBatch.account_id == source.id)
            .values(account_id=target.id)
        )
    db.execute(
        update(RecurringSeries)
        .where(RecurringSeries.account_id == source.id)
        .values(account_id=target.id)
    )

    # 5. Update any rules filtering by the merged account_id
    all_rules = list(db.scalars(select(Rule)).all())
    for rule in all_rules:
        if isinstance(rule.conditions, dict) and rule.conditions.get("account_id") == source_id_str:
            updated_cond = dict(rule.conditions)
            updated_cond["account_id"] = target_id_str
            rule.conditions = updated_cond

    # 6. Merge helpful target metadata
    if not target.mask_last4 and source.mask_last4:
        target.mask_last4 = source.mask_last4
    if source.last_imported_at and (
        not target.last_imported_at or source.last_imported_at > target.last_imported_at
    ):
        target.last_imported_at = source.last_imported_at

    # Flush moves/deletes before deleting source account and recalculating balance
    db.flush()

    latest_snap = db.scalar(
        select(BalanceSnapshot)
        .where(BalanceSnapshot.account_id == target.id)
        .order_by(BalanceSnapshot.snapshot_date.desc())
    )
    if latest_snap:
        target.current_balance = latest_snap.balance

    db.delete(source)
    db.commit()

    from app.services.recurring import detect_recurring_series

    detect_recurring_series(db)
    return {
        "merged": True,
        "source_name": source_name,
        "target_id": target_id_str,
        "target_name": target_name,
        "transactions_moved": tx_count,
        "holdings_moved": holdings_moved,
        "snapshots_moved": snapshots_moved,
        "batches_moved": batches_moved,
    }


@router.delete("/{account_id}")
def delete_account(account_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, bool]:
    acc = db.get(Account, account_id)
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found.")

    # Unlink transfer partners on surviving accounts before cascade deletion
    acct_tx_ids = list(
        db.scalars(select(Transaction.id).where(Transaction.account_id == account_id)).all()
    )
    if acct_tx_ids:
        partners = list(
            db.scalars(select(Transaction).where(Transaction.transfer_pair_id.in_(acct_tx_ids))).all()
        )
        acct_tx_id_set = set(acct_tx_ids)
        for p in partners:
            p.transfer_pair_id = None
            if p.id not in acct_tx_id_set:
                p.is_transfer = False

    db.delete(acc)
    db.commit()

    # Clean up any recurring series whose transactions belonged to the deleted account
    from app.services.recurring import detect_recurring_series

    detect_recurring_series(db)
    return {"deleted": True}
