from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import SessionLocal
from app.routers import (
    accounts,
    ai,
    analytics,
    auth,
    budgets,
    categories,
    fx,
    imports,
    institutions,
    investments,
    recurring,
    rules,
    transactions,
)
from app.seed import ensure_base_reference_data, seed_demo_data


@asynccontextmanager
async def lifespan(app: FastAPI):
    with SessionLocal() as db:
        ensure_base_reference_data(db)
        auth.ensure_env_passphrase_initialized(db)
        if settings.auto_seed_demo:
            seed_demo_data(db, force=False)
    yield


app = FastAPI(
    title="NaaNidhi — Private Local Finance API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:3000",
        "http://localhost:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


app.include_router(auth.router)
app.include_router(institutions.router)
app.include_router(accounts.router)
app.include_router(imports.router)
app.include_router(transactions.router)
app.include_router(categories.router)
app.include_router(rules.router)
app.include_router(budgets.router)
app.include_router(analytics.router)
app.include_router(investments.router)
app.include_router(recurring.router)
app.include_router(fx.router)
app.include_router(ai.router)
