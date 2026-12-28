#!/usr/bin/env bash
set -euo pipefail

# Restores a VaultFlow AES-256 encrypted PostgreSQL backup created by backup.sh.
# Usage: ./scripts/restore.sh backups/vaultflow_YYYYMMDD_HHMMSS.sql.gz.enc

if [ $# -lt 1 ]; then
  echo "Usage: $0 <path-to-backup.sql.gz.enc>"
  exit 1
fi

BACKUP_FILE="$1"
if [ ! -f "$BACKUP_FILE" ]; then
  echo "Backup file not found: $BACKUP_FILE"
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"

if [ -f "${ROOT_DIR}/.env" ]; then
  # shellcheck disable=SC1091
  source "${ROOT_DIR}/.env"
fi

PG_USER="${POSTGRES_USER:-vaultflow}"
PG_DB="${POSTGRES_DB:-vaultflow}"

echo "Restoring encrypted backup '${BACKUP_FILE}' into local database '${PG_DB}'..."
openssl enc -d -aes-256-cbc -pbkdf2 -in "$BACKUP_FILE" \
  | gunzip \
  | docker compose -f "${ROOT_DIR}/docker-compose.yml" exec -T db \
      psql -U "$PG_USER" -d "$PG_DB"

echo "Restore complete."
