from __future__ import annotations

import json
import uuid
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Account, ImportBatch, Institution
from app.routers.auth import require_unlocked
from app.schemas import ImportBatchOut
from app.services.ingestion import (
    commit_statement,
    list_watched_folder_files,
    preview_statement,
    rollback_import_batch,
)
from app.services.parsers import inspect_tabular_headers

router = APIRouter(prefix="/api/imports", tags=["imports"], dependencies=[Depends(require_unlocked)])


def _parse_json_mapping(mapping_json: str | None) -> dict[str, Any] | None:
    if not mapping_json:
        return None
    try:
        data = json.loads(mapping_json)
        return data if isinstance(data, dict) else None
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid custom_mapping JSON: {exc}")


@router.post("/inspect-headers")
async def inspect_upload_headers(file: UploadFile = File(...)) -> dict[str, Any]:
    content = await file.read()
    fname = file.filename or "statement.csv"
    headers = inspect_tabular_headers(fname, content)
    return {"filename": fname, "headers": headers}


@router.post("/preview")
async def preview_upload(
    files: list[UploadFile] = File(...),
    account_id: uuid.UUID | None = Form(default=None),
    account_ids_json: str | None = Form(default=None),
    forced_preset: str | None = Form(default=None),
    custom_mapping_json: str | None = Form(default=None),
    snapshot_date: date | None = Form(default=None),
    account_type: str | None = Form(default=None),
    account_types_json: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    mapping = _parse_json_mapping(custom_mapping_json)
    types_map = _parse_json_mapping(account_types_json) or {}
    ids_map = _parse_json_mapping(account_ids_json) or {}
    previews = []
    errors = []
    for f in files:
        content = await f.read()
        fname = f.filename or "statement.csv"
        acct_type_override = types_map.get(fname) or (account_type if len(files) == 1 else None)
        raw_acct_id = ids_map.get(fname)
        try:
            resolved_acct_id = uuid.UUID(str(raw_acct_id)) if raw_acct_id else (account_id if len(files) == 1 else None)
            previews.append(
                preview_statement(
                    db=db,
                    filename=fname,
                    content=content,
                    account_id=resolved_acct_id,
                    forced_preset=forced_preset if len(files) == 1 else None,
                    custom_mapping=mapping if len(files) == 1 else None,
                    snapshot_date_override=snapshot_date if len(files) == 1 else None,
                    account_type_override=str(acct_type_override) if acct_type_override else None,
                )
            )
        except Exception as exc:
            errors.append({"filename": fname, "error": str(exc)})
    return {"previews": previews, "errors": errors}


@router.post("/commit")
async def commit_upload(
    files: list[UploadFile] = File(...),
    account_id: uuid.UUID | None = Form(default=None),
    account_ids_json: str | None = Form(default=None),
    forced_preset: str | None = Form(default=None),
    custom_mapping_json: str | None = Form(default=None),
    create_account_name: str | None = Form(default=None),
    snapshot_date: date | None = Form(default=None),
    account_type: str | None = Form(default=None),
    account_types_json: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    mapping = _parse_json_mapping(custom_mapping_json)
    types_map = _parse_json_mapping(account_types_json) or {}
    ids_map = _parse_json_mapping(account_ids_json) or {}
    results = []
    errors = []
    for f in files:
        content = await f.read()
        fname = f.filename or "statement.csv"
        acct_type_override = types_map.get(fname) or (account_type if len(files) == 1 else None)
        raw_acct_id = ids_map.get(fname)
        try:
            resolved_acct_id = uuid.UUID(str(raw_acct_id)) if raw_acct_id else (account_id if len(files) == 1 else None)
            results.append(
                commit_statement(
                    db=db,
                    filename=fname,
                    content=content,
                    account_id=resolved_acct_id,
                    forced_preset=forced_preset if len(files) == 1 else None,
                    custom_mapping=mapping if len(files) == 1 else None,
                    create_account_name=create_account_name if len(files) == 1 else None,
                    snapshot_date_override=snapshot_date if len(files) == 1 else None,
                    account_type_override=str(acct_type_override) if acct_type_override else None,
                )
            )
        except Exception as exc:
            errors.append({"filename": fname, "error": str(exc)})
    return {"results": results, "errors": errors}


@router.get("/watched-folder")
def scan_watched_folder(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {
        "imports_dir": settings.imports_dir,
        "files": list_watched_folder_files(db),
    }


@router.get("/watched-folder/file")
def get_watched_folder_file(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    target = Path(settings.imports_dir) / safe_name
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail=f"File '{safe_name}' not found in watched imports folder.")
    return FileResponse(path=str(target), filename=safe_name)


@router.post("/watched-folder/ingest")
def ingest_watched_folder_file(
    filename: str = Form(...),
    account_id: uuid.UUID | None = Form(default=None),
    forced_preset: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    safe_name = Path(filename).name
    target = Path(settings.imports_dir) / safe_name
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail=f"File '{safe_name}' not found in watched imports folder.")
    try:
        return commit_statement(
            db=db,
            filename=safe_name,
            content=target.read_bytes(),
            account_id=account_id,
            forced_preset=forced_preset,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/watched-folder/ingest-all")
def ingest_all_watched_folder_files(db: Session = Depends(get_db)) -> dict[str, Any]:
    files = list_watched_folder_files(db)
    imported: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    skipped = 0
    for f in files:
        if f["already_imported"]:
            skipped += 1
            continue
        target = Path(settings.imports_dir) / Path(f["filename"]).name
        try:
            imported.append(
                commit_statement(
                    db=db,
                    filename=target.name,
                    content=target.read_bytes(),
                )
            )
        except Exception as exc:
            errors.append({"filename": target.name, "error": str(exc)})
    return {"imported": imported, "skipped": skipped, "errors": errors}


@router.get("/batches", response_model=list[ImportBatchOut])
def list_batches(db: Session = Depends(get_db)) -> list[ImportBatchOut]:
    rows = list(db.scalars(select(ImportBatch).order_by(desc(ImportBatch.imported_at)).limit(200)).all())
    accts = {a.id: a.name for a in db.scalars(select(Account)).all()}
    insts = {i.id: i.name for i in db.scalars(select(Institution)).all()}
    return [
        ImportBatchOut(
            id=r.id,
            institution_id=r.institution_id,
            account_id=r.account_id,
            account_name=accts.get(r.account_id) if r.account_id else None,
            institution_name=insts.get(r.institution_id) if r.institution_id else None,
            filename=r.filename,
            file_sha256=r.file_sha256,
            parser_used=r.parser_used,
            rows_total=r.rows_total,
            rows_imported=r.rows_imported,
            rows_skipped_duplicate=r.rows_skipped_duplicate,
            transfers_paired=r.transfers_paired,
            balance_extracted=r.balance_extracted,
            status=r.status,
            imported_at=r.imported_at,
        )
        for r in rows
    ]


@router.post("/batches/{batch_id}/rollback")
def rollback_batch(batch_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return rollback_import_batch(db, batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
