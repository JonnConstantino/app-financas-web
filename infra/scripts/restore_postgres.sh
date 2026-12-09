#!/usr/bin/env bash
set -euo pipefail

# Restauração controlada do PostgreSQL + rotação obrigatória de epoch (CONTRATO_SYNC_V1.md)
# Uso:
#   BACKUP_PASSPHRASE_FILE=/caminho/seguro/passphrase ./infra/scripts/restore_postgres.sh ./backups/financas-pg-YYYYMMDDTHHMMSSZ.sql.gz.enc

BACKUP_FILE="${1:-}"
POSTGRES_USER="${POSTGRES_USER:-financas}"
POSTGRES_DB="${POSTGRES_DB:-financas}"

if [[ -z "${BACKUP_FILE}" || ! -r "${BACKUP_FILE}" ]]; then
  echo "Erro: informe o caminho de um backup .sql.gz.enc legível." >&2
  exit 1
fi

if [[ -z "${BACKUP_PASSPHRASE_FILE:-}" || ! -r "${BACKUP_PASSPHRASE_FILE}" ]]; then
  echo "Erro: defina BACKUP_PASSPHRASE_FILE apontando para o arquivo da senha." >&2
  exit 1
fi

if [[ -r "${BACKUP_FILE}.sha256" ]]; then
  echo "Verificando integridade SHA-256..."
  sha256sum -c "${BACKUP_FILE}.sha256"
fi

echo "ATENÇÃO: esta operação substituirá integralmente o banco ${POSTGRES_DB} e rotacionará o epoch de sincronização."
read -r -p "Digite RESTAURAR para confirmar: " CONFIRM
if [[ "${CONFIRM}" != "RESTAURAR" ]]; then
  echo "Restauração cancelada."
  exit 1
fi

echo "Pausando serviço api durante a restauração..."
docker compose stop api

echo "Restaurando dump descriptografado em ${POSTGRES_DB}..."
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -md sha256 -pass "file:${BACKUP_PASSPHRASE_FILE}" -in "${BACKUP_FILE}" \
  | gunzip -c \
  | docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U "${POSTGRES_USER}" -d "${POSTGRES_DB}"

echo "Aplicando migrations pendentes (se houver)..."
docker compose run --rm api alembic upgrade head

echo "Rotacionando epoch do dataset para impedir propagação de deleções antigas..."
docker compose run --rm api python -m app.cli rotate-epoch

echo "Reiniciando serviço api..."
docker compose start api
echo "Restauração concluída. Dispositivos Android pareados deverão realizar rejoin explícito."
