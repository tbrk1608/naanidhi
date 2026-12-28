from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, CsvTemplate, Institution
from app.routers.auth import require_unlocked
from app.schemas import CsvTemplateCreate, CsvTemplateOut, InstitutionCreate, InstitutionOut

router = APIRouter(prefix="/api/institutions", tags=["institutions"], dependencies=[Depends(require_unlocked)])


@router.get("", response_model=list[InstitutionOut])
def list_institutions(db: Session = Depends(get_db)) -> list[InstitutionOut]:
    insts = list(db.scalars(select(Institution).order_by(Institution.name.asc())).all())
    counts = dict(
        db.execute(select(Account.institution_id, func.count(Account.id)).group_by(Account.institution_id)).all()
    )
    now = datetime.now(timezone.utc)
    result = []
    for i in insts:
        days = None
        if i.last_imported_at:
            ts = i.last_imported_at if i.last_imported_at.tzinfo else i.last_imported_at.replace(tzinfo=timezone.utc)
            days = (now - ts).days
        result.append(
            InstitutionOut(
                id=i.id,
                name=i.name,
                parser_preset=i.parser_preset,
                default_currency=i.default_currency,
                country=i.country,
                logo_color=i.logo_color,
                notes=i.notes,
                last_imported_at=i.last_imported_at,
                account_count=int(counts.get(i.id, 0)),
                days_since_import=days,
            )
        )
    return result


@router.post("", response_model=InstitutionOut, status_code=201)
def create_institution(payload: InstitutionCreate, db: Session = Depends(get_db)) -> InstitutionOut:
    existing = db.scalar(select(Institution).where(Institution.name == payload.name))
    if existing:
        raise HTTPException(status_code=409, detail="Institution already exists.")
    inst = Institution(**payload.model_dump())
    db.add(inst)
    db.commit()
    db.refresh(inst)
    return InstitutionOut(
        id=inst.id,
        name=inst.name,
        parser_preset=inst.parser_preset,
        default_currency=inst.default_currency,
        country=inst.country,
        logo_color=inst.logo_color,
        notes=inst.notes,
        last_imported_at=inst.last_imported_at,
        account_count=0,
        days_since_import=None,
    )


@router.get("/templates", response_model=list[CsvTemplateOut])
def list_csv_templates(db: Session = Depends(get_db)) -> list[CsvTemplateOut]:
    rows = list(db.scalars(select(CsvTemplate).order_by(CsvTemplate.name.asc())).all())
    return [CsvTemplateOut.model_validate(r) for r in rows]


@router.post("/templates", response_model=CsvTemplateOut, status_code=201)
def create_csv_template(payload: CsvTemplateCreate, db: Session = Depends(get_db)) -> CsvTemplateOut:
    tpl = db.scalar(select(CsvTemplate).where(CsvTemplate.name == payload.name))
    if tpl:
        tpl.mapping = payload.mapping
        tpl.institution_id = payload.institution_id
    else:
        tpl = CsvTemplate(**payload.model_dump())
        db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return CsvTemplateOut.model_validate(tpl)


@router.delete("/templates/{template_id}")
def delete_csv_template(template_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, bool]:
    tpl = db.get(CsvTemplate, template_id)
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found.")
    db.delete(tpl)
    db.commit()
    return {"deleted": True}
