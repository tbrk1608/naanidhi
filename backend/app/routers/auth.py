from __future__ import annotations

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import AppSetting
from app.schemas import AppConfigOut, AppConfigUpdate, AuthStatusOut, PassphraseChangeIn, PassphraseIn
from app.security import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    create_session_token,
    hash_passphrase,
    verify_passphrase,
    verify_session_token,
)
from app.seed import clear_all_user_data, seed_demo_data
from app.services.fx import FxConverter, list_configured_currencies

router = APIRouter(prefix="/api", tags=["auth-settings"])


def _get_stored_passphrase_hash(db: Session) -> str | None:
    row = db.get(AppSetting, "auth_passphrase")
    if row and row.value.get("hash"):
        return str(row.value["hash"])
    return None


def ensure_env_passphrase_initialized(db: Session) -> None:
    if settings.vaultflow_passphrase and not _get_stored_passphrase_hash(db):
        db.add(
            AppSetting(
                key="auth_passphrase",
                value={"hash": hash_passphrase(settings.vaultflow_passphrase)},
            )
        )
        db.commit()


def require_unlocked(
    db: Session = Depends(get_db),
    vaultflow_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> None:
    stored_hash = _get_stored_passphrase_hash(db)
    if not stored_hash:
        return
    if not verify_session_token(vaultflow_session):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Vault is locked. Please unlock with your local passphrase.",
        )


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "vaultflow-backend"}


@router.get("/auth/status", response_model=AuthStatusOut)
def auth_status(
    db: Session = Depends(get_db),
    vaultflow_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> AuthStatusOut:
    stored_hash = _get_stored_passphrase_hash(db)
    cfg = db.get(AppSetting, "app_config")
    demo_mode = bool((cfg.value if cfg else {}).get("demo_mode", False))
    if not stored_hash:
        return AuthStatusOut(passphrase_enabled=False, authenticated=True, demo_mode=demo_mode)
    return AuthStatusOut(
        passphrase_enabled=True,
        authenticated=verify_session_token(vaultflow_session) is not None,
        demo_mode=demo_mode,
    )


@router.post("/auth/unlock")
def unlock(payload: PassphraseIn, response: Response, db: Session = Depends(get_db)) -> dict[str, bool]:
    stored_hash = _get_stored_passphrase_hash(db)
    if not stored_hash:
        return {"authenticated": True}
    if not verify_passphrase(payload.passphrase, stored_hash):
        raise HTTPException(status_code=401, detail="Invalid passphrase.")
    token = create_session_token()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
    )
    return {"authenticated": True}


@router.post("/auth/lock")
def lock(response: Response) -> dict[str, bool]:
    response.delete_cookie(key=SESSION_COOKIE_NAME)
    return {"authenticated": False}


@router.post("/auth/passphrase")
def update_passphrase(
    payload: PassphraseChangeIn,
    response: Response,
    db: Session = Depends(get_db),
    _: None = Depends(require_unlocked),
) -> dict[str, bool]:
    stored_hash = _get_stored_passphrase_hash(db)
    if stored_hash:
        if not payload.current_passphrase or not verify_passphrase(payload.current_passphrase, stored_hash):
            raise HTTPException(status_code=400, detail="Current passphrase is incorrect.")

    row = db.get(AppSetting, "auth_passphrase")
    if not payload.new_passphrase:
        # Disable local passphrase lock
        if row:
            db.delete(row)
        db.commit()
        response.delete_cookie(key=SESSION_COOKIE_NAME)
        return {"passphrase_enabled": False}

    if len(payload.new_passphrase) < 4:
        raise HTTPException(status_code=400, detail="Passphrase must be at least 4 characters.")

    new_hash = hash_passphrase(payload.new_passphrase)
    if row:
        row.value = {"hash": new_hash}
    else:
        db.add(AppSetting(key="auth_passphrase", value={"hash": new_hash}))
    db.commit()

    token = create_session_token()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
    )
    return {"passphrase_enabled": True}


@router.get("/settings/config", response_model=AppConfigOut)
def get_config(db: Session = Depends(get_db), _: None = Depends(require_unlocked)) -> AppConfigOut:
    cfg = db.get(AppSetting, "app_config")
    val = cfg.value if cfg else {}
    fx = FxConverter(db)
    return AppConfigOut(
        display_currency=val.get("display_currency", settings.default_display_currency),
        ollama_base_url=val.get("ollama_base_url", settings.ollama_base_url),
        ollama_model=val.get("ollama_model", settings.ollama_model),
        usd_to_inr_rate=fx.get_usd_to_inr(),
        imports_dir=settings.imports_dir,
        demo_mode=bool(val.get("demo_mode", False)),
        currencies=list_configured_currencies(db),
    )


@router.patch("/settings/config", response_model=AppConfigOut)
def update_config(
    payload: AppConfigUpdate,
    db: Session = Depends(get_db),
    _: None = Depends(require_unlocked),
) -> AppConfigOut:
    cfg = db.get(AppSetting, "app_config")
    val = dict(cfg.value) if cfg else {}
    if payload.display_currency:
        val["display_currency"] = payload.display_currency.upper()
    if payload.ollama_base_url is not None:
        val["ollama_base_url"] = payload.ollama_base_url.strip()
    if payload.ollama_model is not None:
        val["ollama_model"] = payload.ollama_model.strip()

    if cfg:
        cfg.value = val
    else:
        db.add(AppSetting(key="app_config", value=val))
    db.commit()
    return get_config(db=db)


@router.post("/settings/demo/reset")
def reset_demo(db: Session = Depends(get_db), _: None = Depends(require_unlocked)) -> dict[str, str]:
    seed_demo_data(db, force=True)
    return {"status": "demo_seeded"}


@router.post("/settings/demo/clear")
def clear_demo(db: Session = Depends(get_db), _: None = Depends(require_unlocked)) -> dict[str, str]:
    clear_all_user_data(db)
    return {"status": "cleared"}
