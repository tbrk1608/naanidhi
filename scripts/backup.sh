#!/usr/bin/env bash
set -euo pipefail

# Creates an AES-256 encrypted local backup of your VaultFlow PostgreSQL database.
# Usage: ./scripts/backup.sh

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
BACKUP_DIR="${ROOT_DIR}/backups"
mkdir -p "$BACKUP_DIR"

if [ -f "${ROOT_DIR}/.env" ]; then
  # shellcheck disable=SC1091
  source "${ROOT_DIR}/.env"
fi

PG_USER="${POSTGRES_USER:-vaultflow}"
PG_DB="${POSTGRES_DB:-vaultflow}"
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT_FILE="${BACKUP_DIR}/vaultflow_${STAMP}.sql.gz.enc"

echo "Creating encrypted local backup at: ${OUT_FILE}"
echo "You will be prompted to choose an encryption passphrase."

docker compose -f "${ROOT_DIR}/docker-compose.yml" exec -T db \
  pg_dump -U "$PG_USER" -d "$PG_DB" --clean --if-exists \
  | gzip -9 \
  | openssl enc -aes-256-cbc -pbkdf2 -salt -out "$OUT_FILE"

chmod 600 "$OUT_FILE"
echo "Backup saved securely to: ${OUT_FILE}"
