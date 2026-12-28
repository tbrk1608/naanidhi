from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import asc, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Rule, Transaction
from app.routers.auth import require_unlocked
from app.schemas import RuleCreate, RuleOut, RuleUpdate
from app.services.rules_engine import apply_rules_to_transactions, preview_rule_matches

router = APIRouter(prefix="/api/rules", tags=["rules"], dependencies=[Depends(require_unlocked)])


@router.get("", response_model=list[RuleOut])
def list_rules(db: Session = Depends(get_db)) -> list[RuleOut]:
    rows = list(db.scalars(select(Rule).order_by(asc(Rule.priority), asc(Rule.created_at))).all())
    return [RuleOut.model_validate(r) for r in rows]


@router.post("", response_model=RuleOut, status_code=201)
def create_rule(payload: RuleCreate, db: Session = Depends(get_db)) -> RuleOut:
    rule = Rule(**payload.model_dump())
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return RuleOut.model_validate(rule)


@router.patch("/{rule_id}", response_model=RuleOut)
def update_rule(rule_id: uuid.UUID, payload: RuleUpdate, db: Session = Depends(get_db)) -> RuleOut:
    rule = db.get(Rule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found.")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(rule, k, v)
    db.commit()
    db.refresh(rule)
    return RuleOut.model_validate(rule)


@router.delete("/{rule_id}")
def delete_rule(rule_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, bool]:
    rule = db.get(Rule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found.")
    db.delete(rule)
    db.commit()
    return {"deleted": True}


@router.post("/preview")
def preview_rule(conditions: dict[str, Any], db: Session = Depends(get_db)) -> dict[str, Any]:
    return preview_rule_matches(db, conditions)


@router.post("/apply-all")
def apply_all_rules(db: Session = Depends(get_db)) -> dict[str, int]:
    txs = list(db.scalars(select(Transaction)).all())
    updated = apply_rules_to_transactions(db, txs)
    db.commit()
    return {"updated": updated}


@router.post("/{rule_id}/apply")
def apply_single_rule(rule_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, int]:
    rule = db.get(Rule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found.")
    txs = list(db.scalars(select(Transaction)).all())
    updated = apply_rules_to_transactions(db, txs, only_rule=rule)
    db.commit()
    return {"updated": updated}
