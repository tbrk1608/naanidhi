from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ORMBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Auth & Settings ---
class AuthStatusOut(BaseModel):
    passphrase_enabled: bool
    authenticated: bool
    demo_mode: bool


class PassphraseIn(BaseModel):
    passphrase: str = Field(min_length=4, max_length=128)


class PassphraseChangeIn(BaseModel):
    current_passphrase: str | None = None
    new_passphrase: str | None = Field(default=None, max_length=128)


class CurrencyItem(BaseModel):
    code: str = Field(min_length=3, max_length=3)
    name: str = ""
    symbol: str = ""
    is_default: bool = False
    latest_rate_from_usd: Decimal | None = None
    latest_rate_date: date | None = None


class CurrencyUpsert(BaseModel):
    code: str = Field(min_length=3, max_length=3)
    name: str = Field(default="", max_length=60)
    symbol: str = Field(default="", max_length=8)
    rate_from_usd: Decimal | None = Field(default=None, gt=0)
    rate_date: date | None = None


class AppConfigOut(BaseModel):
    display_currency: str
    ollama_base_url: str
    ollama_model: str
    usd_to_inr_rate: Decimal
    imports_dir: str
    demo_mode: bool
    currencies: list[CurrencyItem] = Field(default_factory=list)


class AppConfigUpdate(BaseModel):
    display_currency: str | None = None
    ollama_base_url: str | None = None
    ollama_model: str | None = None


# --- Institutions & Accounts ---
class InstitutionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    parser_preset: str = "custom"
    default_currency: str = "USD"
    country: str = "US"
    logo_color: str = "#0F766E"
    notes: str | None = None


class InstitutionOut(ORMBase):
    id: uuid.UUID
    name: str
    parser_preset: str
    default_currency: str
    country: str
    logo_color: str
    notes: str | None
    last_imported_at: datetime | None
    account_count: int = 0
    days_since_import: int | None = None


class AccountCreate(BaseModel):
    institution_id: uuid.UUID
    name: str = Field(min_length=1, max_length=140)
    type: str = "checking"
    mask_last4: str | None = None
    current_balance: Decimal = Decimal("0.00")
    currency: str = "USD"
    include_in_net_worth: bool = True
    effective_date: date | None = None


class AccountUpdate(BaseModel):
    name: str | None = None
    type: str | None = None
    mask_last4: str | None = None
    current_balance: Decimal | None = None
    currency: str | None = None
    include_in_net_worth: bool | None = None
    is_hidden: bool | None = None


class BalanceSnapshotCreate(BaseModel):
    snapshot_date: date
    balance: Decimal
    source: str = "manual"


class AccountMergeRequest(BaseModel):
    target_account_id: uuid.UUID


class AccountOut(ORMBase):
    id: uuid.UUID
    institution_id: uuid.UUID
    institution_name: str = ""
    institution_color: str = "#0F766E"
    parser_preset: str = "custom"
    name: str
    type: str
    is_liability: bool = False
    mask_last4: str | None
    current_balance: Decimal
    display_balance: Decimal = Decimal("0.00")
    display_currency: str = "USD"
    currency: str
    include_in_net_worth: bool
    is_hidden: bool
    last_imported_at: datetime | None
    days_since_import: int | None = None
    transaction_count: int = 0


# --- Categories ---
class CategoryCreate(BaseModel):
    group_name: str
    name: str = Field(min_length=1, max_length=80)
    parent_id: uuid.UUID | None = None
    icon: str = "tag"
    color: str = "#475569"
    sort_order: int = 100


class CategoryUpdate(BaseModel):
    group_name: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)
    parent_id: uuid.UUID | None = None
    clear_parent: bool = False
    icon: str | None = None
    color: str | None = None
    sort_order: int | None = None


class CategoryOut(ORMBase):
    id: uuid.UUID
    parent_id: uuid.UUID | None = None
    parent_name: str | None = None
    group_name: str
    name: str
    icon: str
    color: str
    is_system: bool
    sort_order: int


# --- Transactions & Splits ---
class TransactionSplitIn(BaseModel):
    category_id: uuid.UUID | None = None
    amount: Decimal
    notes: str | None = None


class TransactionSplitOut(ORMBase):
    id: uuid.UUID
    category_id: uuid.UUID | None
    category_name: str | None = None
    amount: Decimal
    notes: str | None


class TransactionCreate(BaseModel):
    account_id: uuid.UUID
    posted_date: date
    amount: Decimal
    merchant_name: str = Field(min_length=1, max_length=160)
    raw_description: str | None = None
    category_id: uuid.UUID | None = None
    is_transfer: bool = False
    is_excluded: bool = False
    tags: list[str] = Field(default_factory=list)
    notes: str | None = None


class TransactionUpdate(BaseModel):
    merchant_name: str | None = None
    category_id: uuid.UUID | None = None
    clear_category: bool = False
    posted_date: date | None = None
    amount: Decimal | None = None
    is_transfer: bool | None = None
    is_excluded: bool | None = None
    tags: list[str] | None = None
    notes: str | None = None


class TransactionBulkUpdate(BaseModel):
    transaction_ids: list[uuid.UUID]
    category_id: uuid.UUID | None = None
    is_transfer: bool | None = None
    is_excluded: bool | None = None
    add_tag: str | None = None


class TransactionOut(ORMBase):
    id: uuid.UUID
    account_id: uuid.UUID
    account_name: str = ""
    institution_name: str = ""
    import_batch_id: uuid.UUID | None
    category_id: uuid.UUID | None
    category_name: str | None = None
    category_group: str | None = None
    category_color: str | None = None
    transfer_pair_id: uuid.UUID | None
    recurring_series_id: uuid.UUID | None
    posted_date: date
    amount: Decimal
    display_amount: Decimal = Decimal("0.00")
    currency: str
    display_currency: str = "USD"
    raw_description: str
    merchant_name: str
    is_pending: bool
    is_transfer: bool
    is_excluded: bool
    source: str
    tags: list[str]
    notes: str | None
    splits: list[TransactionSplitOut] = Field(default_factory=list)


class TransactionPageOut(BaseModel):
    items: list[TransactionOut]
    total: int
    page: int
    page_size: int
    total_inflow: Decimal
    total_outflow: Decimal
    display_currency: str


# --- Rules ---
class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    priority: int = 100
    conditions: dict[str, Any]
    actions: dict[str, Any]
    enabled: bool = True


class RuleUpdate(BaseModel):
    name: str | None = None
    priority: int | None = None
    conditions: dict[str, Any] | None = None
    actions: dict[str, Any] | None = None
    enabled: bool | None = None


class RuleOut(ORMBase):
    id: uuid.UUID
    name: str
    priority: int
    conditions: dict[str, Any]
    actions: dict[str, Any]
    enabled: bool
    created_at: datetime


# --- Budgets ---
class BudgetUpsert(BaseModel):
    category_id: uuid.UUID
    month: str = Field(pattern=r"^\d{4}(-\d{2})?$")
    limit_amount: Decimal = Field(ge=0)
    currency: str = "USD"
    rollover_enabled: bool = False


class BudgetItemOut(BaseModel):
    budget_id: uuid.UUID | None
    category_id: uuid.UUID
    category_name: str
    category_group: str
    category_color: str
    month: str
    limit_amount: Decimal
    rollover_carry: Decimal
    effective_limit: Decimal
    spent_amount: Decimal
    remaining_amount: Decimal
    percent_used: float
    pace_expected_pct: float
    pace_status: str  # on_track | watch | over_budget
    rollover_enabled: bool
    currency: str


# --- Recurring ---
class RecurringSeriesOut(ORMBase):
    id: uuid.UUID
    account_id: uuid.UUID | None
    account_name: str | None = None
    category_id: uuid.UUID | None
    category_name: str | None = None
    merchant_name: str
    merchant_pattern: str
    cadence: str
    expected_amount: Decimal
    previous_amount: Decimal | None
    display_amount: Decimal = Decimal("0.00")
    currency: str
    display_currency: str = "USD"
    last_seen_date: date
    next_expected_date: date
    status: str
    confidence: float
    price_delta: Decimal | None = None


class RecurringUpdate(BaseModel):
    status: str | None = None
    expected_amount: Decimal | None = None
    cadence: str | None = None
    category_id: uuid.UUID | None = None


# --- FX Rates ---
class FxRateUpsert(BaseModel):
    rate_date: date
    base_currency: str = "USD"
    quote_currency: str = "INR"
    rate: Decimal = Field(gt=0)
    source: str = "manual"


class FxRateOut(ORMBase):
    id: uuid.UUID
    rate_date: date
    base_currency: str
    quote_currency: str
    rate: Decimal
    source: str


# --- Imports ---
class CsvTemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    institution_id: uuid.UUID | None = None
    mapping: dict[str, Any]


class CsvTemplateOut(ORMBase):
    id: uuid.UUID
    name: str
    institution_id: uuid.UUID | None
    mapping: dict[str, Any]
    created_at: datetime


class ImportBatchOut(ORMBase):
    id: uuid.UUID
    institution_id: uuid.UUID | None
    account_id: uuid.UUID | None
    account_name: str | None = None
    institution_name: str | None = None
    filename: str
    file_sha256: str
    parser_used: str
    rows_total: int
    rows_imported: int
    rows_skipped_duplicate: int
    transfers_paired: int
    balance_extracted: Decimal | None
    status: str
    imported_at: datetime


# --- AI & Auto-Learning ---
class LearnMerchantRequest(BaseModel):
    merchant_name: str = Field(min_length=1, max_length=160)
    category_id: uuid.UUID
    apply_to_existing: bool = True
    save_rule: bool = True
    only_uncategorized: bool = False


class AiCategorizeRequest(BaseModel):
    limit: int = Field(default=25, ge=1, le=50)
    page: int = Field(default=1, ge=1)
    page_size: int | None = Field(default=None, ge=1, le=50)
    use_llm: bool = True


class AiCategorizeApplyItem(BaseModel):
    merchant_name: str = Field(min_length=1, max_length=160)
    category_id: uuid.UUID
    save_rule: bool = True
    apply_to_all_matching: bool = False


class AiCategorizeApplyRequest(BaseModel):
    items: list[AiCategorizeApplyItem] = Field(default_factory=list)


class AiChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    display_currency: str | None = None
    model: str | None = None


class AiMessageOut(ORMBase):
    id: uuid.UUID
    role: str
    content: str
    tool_calls: list[dict[str, Any]] | None = None
    created_at: datetime
