from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import asc, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AiConversationMessage
from app.routers.auth import require_unlocked
from app.schemas import (
    AiCategorizeApplyRequest,
    AiCategorizeRequest,
    AiChatIn,
    AiMessageOut,
)
from app.services.ai_ollama import (
    ask_local_ai,
    check_ollama_status,
    detect_spending_anomalies,
    suggest_categories_for_uncategorized,
    suggest_categories_with_ai,
)
from app.services.rules_engine import upsert_learned_merchant_rule

router = APIRouter(prefix="/api/ai", tags=["ai"], dependencies=[Depends(require_unlocked)])


@router.get("/status")
async def ollama_status(db: Session = Depends(get_db)) -> dict:
    return await check_ollama_status(db)


@router.get("/messages", response_model=list[AiMessageOut])
def list_ai_messages(db: Session = Depends(get_db)) -> list[AiMessageOut]:
    rows = list(
        db.scalars(select(AiConversationMessage).order_by(asc(AiConversationMessage.created_at)).limit(60)).all()
    )
    return [AiMessageOut.model_validate(r) for r in rows]


@router.delete("/messages")
def clear_ai_messages(db: Session = Depends(get_db)) -> dict[str, bool]:
    db.query(AiConversationMessage).delete()
    db.commit()
    return {"cleared": True}


@router.post("/chat")
async def chat_with_ai(payload: AiChatIn, db: Session = Depends(get_db)) -> dict:
    return await ask_local_ai(
        db,
        user_message=payload.message,
        display_currency=(payload.display_currency or "USD").upper(),
        model_override=payload.model,
    )


@router.get("/anomalies")
def get_anomalies(
    display_currency: str = Query(default="USD"),
    db: Session = Depends(get_db),
) -> dict:
    return detect_spending_anomalies(db, display_currency=display_currency.upper())


@router.get("/category-suggestions")
def get_category_suggestions(
    limit: int = Query(default=15, ge=1, le=50),
    db: Session = Depends(get_db),
) -> list[dict]:
    return suggest_categories_for_uncategorized(db, limit=limit)


@router.post("/categorize-suggestions")
async def post_ai_categorize_suggestions(
    payload: AiCategorizeRequest,
    db: Session = Depends(get_db),
) -> dict:
    return await suggest_categories_with_ai(
        db,
        limit=payload.page_size or payload.limit,
        page=payload.page,
        use_llm=payload.use_llm,
    )


@router.post("/categorize-apply")
def apply_ai_categorize_suggestions(
    payload: AiCategorizeApplyRequest,
    db: Session = Depends(get_db),
) -> dict:
    if not payload.items:
        return {"applied_merchants": 0, "updated_transactions": 0, "rules_saved": 0}

    applied_merchants = 0
    updated_txs = 0
    rules_saved = 0
    for item in payload.items:
        try:
            res = upsert_learned_merchant_rule(
                db,
                merchant_name=item.merchant_name,
                category_id=item.category_id,
                apply_to_existing=True,
                save_rule=item.save_rule,
                only_uncategorized=not item.apply_to_all_matching,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        applied_merchants += 1
        updated_txs += int(res["updated_count"])
        if res["rule_action"] in ("created", "updated"):
            rules_saved += 1

    db.commit()
    return {
        "applied_merchants": applied_merchants,
        "updated_transactions": updated_txs,
        "rules_saved": rules_saved,
    }
