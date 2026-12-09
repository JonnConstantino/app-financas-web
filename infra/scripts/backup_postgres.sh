#!/usr/bin/env bash
set -euo pipefail

# Backup consistente e criptografado do PostgreSQL (AES-256-CBC + PBKDF2 SHA-256)
# Uso:
#   BACKUP_PASSPHRASE_FILE=/caminho/seguro/passphrase ./infra/scripts/backup_postgres.sh [diretorio_destino]

DEST_DIR="${1:-./backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
POSTGRES_USER="${POSTGRES_USER:-financas}"
POSTGRES_DB="${POSTGRES_DB:-financas}"

if [[ -z "${BACKUP_PASSPHRASE_FILE:-}" || ! -r "${BACKUP_PASSPHRASE_FILE}" ]]; then
  echo "Erro: defina BACKUP_PASSPHRASE_FILE apontando para um arquivo legível com permissão 600." >&2
  exit 1
fi

mkdir -p "${DEST_DIR}"
umask 077

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${DEST_DIR}/financas-pg-${STAMP}.sql.gz.enc"
SHA_FILE="${OUT_FILE}.sha256"

echo "Gerando dump consistente de ${POSTGRES_DB}..."
docker compose exec -T postgres pg_dump -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" --clean --if-exists --no-owner \
  | gzip -9 \
  | openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -md sha256 -salt -pass "file:${BACKUP_PASSPHRASE_FILE}" -out "${OUT_FILE}"

sha256sum "${OUT_FILE}" > "${SHA_FILE}"
echo "Backup criptografado criado: ${OUT_FILE}"
echo "Checksum SHA-256 gravado em: ${SHA_FILE}"
echo "Lembrete: copie ${OUT_FILE} e ${SHA_FILE} para armazenamento fora do host (sem a senha)."

# Retenção simples de arquivos diários mais antigos que RETENTION_DAYS
find "${DEST_DIR}" -maxdepth 1 -type f -name 'financas-pg-*.sql.gz.enc*' -mtime +"${RETENTION_DAYS}" -delete
