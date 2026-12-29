<p align="center">
  <img src="frontend/public/logo.png" alt="NaaNidhi logo" width="96" height="96" />
</p>

<h1 align="center">NaaNidhi — Private, 100% Offline Personal Finance</h1>

A **\$0, zero-aggregator, Docker-hosted** personal finance platform (*NaaNidhi* = "My Wealth") that runs strictly on your own computer (`127.0.0.1`). No Plaid, no cloud SaaS, no email credentials, and no outbound financial traffic.

Track **any bank, brokerage, or credit card worldwide** in **any currency** — using universal CSV/Excel/OFX/PDF imports with reusable column-mapping templates, plus built-in specialized presets for **Chase, American Express, Capital One, Discover, Marcus by Goldman Sachs, Wealthfront, Fidelity, and IDFC First Bank**.

---

## Key Features

* **Multi-Currency & Offline FX:** Add any 3-letter currency (quick presets for `EUR`, `GBP`, `CAD`, `AUD`, `JPY`, `SGD`, `AED`, `CHF`, `MXN`, or custom codes/symbols) and define historical exchange rates in **Settings**. Conversions automatically support direct, inverse, and multi-hop cross-currency pairs with zero external API calls.
* **Universal Bank Statement Imports:** Drop CSV, semicolon/TSV, Excel (`.xlsx`/`.xlsm`), OFX/QFX, or text-based PDF statements from any bank. Map unfamiliar CSV/Excel columns once and save them as reusable templates that auto-match future uploads.
* **Smart Ledger & Automation:** Deterministic duplicate fingerprinting, cross-account transfer & credit-card payment pairing (including cross-currency remittances), custom categorization **Rules** (create/edit/preview/apply), **Categories & Subcategories**, and recurring bill detection.
* **Accounts, Net Worth & Investments:** Group checking, savings, credit cards, loans, brokerages, and **manual assets** (gold, silver, land, free cash, etc.). Edit account details/currencies, merge duplicate accounts (e.g., holdings + activity exports), and inspect portfolio holdings with period growth & net contributions.
* **Cash Flow, Budgets & Year over Year:** Monthly budgets with rollover, interactive Cash Flow plots by category and stacked by account, multi-select account/category filters, custom date ranges across tabs, and a dedicated **Year over Year** overview.
* **Local AI Insights:** Optional Ollama integration with deterministic SQL tool-calling and an offline fallback engine.

---

## Quick Start

```bash
# 1. Copy environment config and set a local secret key
cp .env.example .env
# Optional: generate a random secret key
# openssl rand -hex 32

# 2. Build and start PostgreSQL, FastAPI backend, and Next.js frontend
docker compose up --build -d

# 3. Open the app locally
# http://127.0.0.1:3000
```

By default, NaaNidhi loads a realistic **6-month multi-bank demo dataset (`USD` + `INR`)** so you can explore every screen right away. When you're ready for your real accounts, go to **Settings → Clear Demo Data & Start Fresh** — your institutions, categories, saved rules, and offline FX rates stay preserved.

---

## Importing Statements (Any Bank)

Drop multiple files at once onto the **Import** page, or place exports into `./imports/` on your computer and click the top-bar **Refresh** button (or **Import Now** in the Watched Local Folder panel).

### Universal Formats (Any Institution)
* **CSV / TSV / Semicolon CSV:** Auto-detects delimiters, global currency symbols (`$`, `₹`, `€`, `£`, `¥`, `CA$`, `AED`, `Rs.`, `DR`/`CR`), and US/European decimal formats (`1.234,56`).
* **Excel (`.xlsx` / `.xlsm`):** Auto-locates the header row and maps columns automatically or via the **Custom CSV / Excel Mapper**.
* **OFX / QFX:** Supported across most banks worldwide.
* **Text-Based PDFs:** Extracts structured tables and multi-format dated lines via the **Universal Generic PDF Parser** as a fallback for any bank not listed below.
* **Saved Mapping Templates:** Map any bank's CSV or Excel columns once, enter a template name, and click **Save Template**. Future uploads with matching column headers auto-parse automatically.

### Built-In Specialized Presets
Optional institution presets handle bank-specific quirks (such as credit-card sign normalization, mortgage PDFs, and brokerage holdings vs. internal trades):

| Institution | Currency | Supported Formats | Notes / Where to Download |
| :--- | :--- | :--- | :--- |
| **Chase** | `USD` | CSV, QFX, PDF | Account Activity → Download `.csv` or `.qfx`, or monthly Checking/Card/Mortgage PDF statements |
| **American Express** | `USD` | CSV, Excel (`.xlsx`), PDF | Statements & Activity → Download → CSV / Excel *(sign convention normalized automatically)* |
| **Capital One** | `USD` | CSV, QFX, PDF | View Account → Download Transactions *(card last-4 auto-matched)* |
| **Discover** | `USD` | CSV, QFX, PDF | Activity & Statements → Export *(sign normalized automatically)* |
| **Marcus by Goldman Sachs** | `USD` | CSV, PDF | Savings Account → Activity CSV or monthly PDF statement |
| **Wealthfront** | `USD` | CSV, PDF | Cash / Investment Account → Activity CSV or monthly PDF statement |
| **Fidelity** | `USD` | Activity/History CSV **+** Positions CSV | Activity & Orders CSV *(separates internal trades/reinvestments from deposits)* + Positions CSV *(updates holdings & snapshot balance)* |
| **IDFC First Bank (India)** | `INR` | Excel (`.xlsx`), CSV, PDF | NetBanking / Mobile App → Account Statement *(handles Indian dates, ₹ grouping, UPI/NEFT/IMPS cleanup & ending balance)* |

Overlapping statement exports are deduplicated via deterministic `import_hash` fingerprints. You can override the target account per file on multi-file imports, and roll back any import batch in one click (automatically refreshing balances and removing accounts left completely empty).

---

## Local AI Insights (Ollama — 100% Private, \$0)

NaaNidhi's **Ask AI** tab uses deterministic backend SQL tool-calling so the LLM **never invents or hallucinates your numbers** — and works even offline without Ollama via its deterministic local fallback engine.

### Option A: Use Ollama on Your Host Computer (Recommended for Mac Apple Silicon / GPU)
```bash
# Install Ollama from https://ollama.com, then pull a tool-capable local model:
ollama pull qwen2.5:7b
```
The Docker backend connects automatically via `http://host.docker.internal:11434`.

### Option B: Run Ollama Inside Docker
```bash
docker compose --profile ollama-docker up -d
docker compose exec ollama ollama pull qwen2.5:7b
```
Then set **Ollama Base URL** to `http://ollama:11434` in **Settings**.

---

## Encrypted Local Backups & Tests

```bash
# Create an AES-256 encrypted local backup in ./backups/
chmod +x scripts/backup.sh scripts/restore.sh
./scripts/backup.sh

# Restore from an encrypted backup
./scripts/restore.sh backups/vaultflow_YYYYMMDD_HHMMSS.sql.gz.enc

# Run the backend unit & parser test suite inside Docker
docker compose run --rm --no-deps backend pytest -v
```
