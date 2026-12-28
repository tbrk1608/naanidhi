# VaultFlow — Private, 100% Offline Monarch Money Alternative

A **\$0, zero-aggregator, Docker-hosted** personal finance platform that runs strictly on your own computer (`127.0.0.1`). No Plaid, no cloud SaaS, no email credentials, and no outbound financial traffic.

Built specifically for multi-currency **US (`USD`) + India (`INR`)** finances across **Chase, American Express, Capital One, Discover, Marcus by Goldman Sachs, Wealthfront, Fidelity, and IDFC First Bank**.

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

By default, VaultFlow loads a realistic **6-month 8-institution USD + INR demo dataset** so you can explore every screen right away. When you're ready for your real accounts, go to **Settings → Clear Demo Data & Start Fresh** (your 8 institutions, categories, and offline FX rates stay pre-configured).

---

## Exporting Statements From Your 8 Institutions

Drop all files at once onto the **Import** page (or save them into `./imports/` on your computer and click **Import Now** in the Watched Local Folder panel):

| Institution | Currency | Recommended Export Format | Where to Download |
| :--- | :--- | :--- | :--- |
| **Chase** | `USD` | CSV or QFX (Checking & Credit Cards) | Account Activity → Download account activity → `.csv` or Quicken `.qfx` |
| **American Express** | `USD` | CSV or Excel (`.xlsx`) | Statements & Activity → Download → CSV / Excel *(VaultFlow automatically normalizes Amex's sign convention)* |
| **Capital One** | `USD` | CSV or QFX | View Account → Download Transactions → CSV *(card last-4 auto-matched)* |
| **Discover** | `USD` | CSV or QFX | Activity & Statements → Export → CSV *(sign normalized automatically)* |
| **Marcus by Goldman Sachs** | `USD` | CSV or PDF Statement | Savings Account → Statements / Activity → CSV or monthly PDF |
| **Wealthfront** | `USD` | CSV or PDF Statement | Cash / Investment Account → Activity Export CSV or monthly PDF |
| **Fidelity** | `USD` | Activity/History CSV **+** Positions CSV | Activity & Orders → Download CSV; Positions → Download CSV *(auto-updates investment balance snapshot!)* |
| **IDFC First Bank (India)** | `INR` | Excel (`.xlsx`), CSV, or PDF | NetBanking / Mobile App → Account Statement → Download Excel `.xlsx` *(handles Indian dates, ₹ lakh/crore numbers, UPI/NEFT/IMPS cleanup & ending balance)* |

Any overlapping statement exports are automatically deduplicated via deterministic `import_hash` fingerprints, credit-card payments & US→India Wise/Remitly transfers are paired so they don't double-count as spending, and every batch can be rolled back in one click.

---

## Local AI Insights (Ollama — 100% Private, \$0)

VaultFlow's **Ask AI** tab uses deterministic backend SQL tool-calling so the LLM **never invents or hallucinates dollar/rupee math**—and works even offline without Ollama via its deterministic local fallback engine.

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
