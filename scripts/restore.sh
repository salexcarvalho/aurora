#!/usr/bin/env bash
# Restaura um snapshot criado por scripts/backup.sh.
#
# Uso:
#   scripts/restore.sh storage/backups/20260823T170000Z            # restaura no banco real
#   RESTORE_DB=jarvis_teste scripts/restore.sh <snapshot>          # restaura num banco alternativo
#   RESTORE_FILES=1 scripts/restore.sh <snapshot>                  # também restaura obsidian/reports
#
# DESTRUTIVO no banco de destino: `--clean` derruba os objetos antes de recriar.
# Por isso exige confirmação explícita quando o destino é o banco de produção.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

SNAPSHOT="${1:-}"
DB_SERVICE="${DB_SERVICE:-db}"
DB_USER="${DB_USER:-jarvis}"
DB_NAME="${DB_NAME:-jarvis}"
RESTORE_DB="${RESTORE_DB:-$DB_NAME}"
RESTORE_FILES="${RESTORE_FILES:-0}"

log() { printf '[restore] %s\n' "$1"; }
fail() { printf '[restore] ERRO: %s\n' "$1" >&2; exit 1; }

[ -n "$SNAPSHOT" ] || fail "informe o snapshot. Ex.: scripts/restore.sh storage/backups/20260823T170000Z"
[ -d "$SNAPSHOT" ] || fail "snapshot não encontrado: $SNAPSHOT"
[ -f "$SNAPSHOT/db.dump" ] || fail "db.dump ausente em $SNAPSHOT"
[ "$(head -c 5 "$SNAPSHOT/db.dump")" = "PGDMP" ] || fail "db.dump não é um dump custom-format válido"

if [ -f "$SNAPSHOT/manifest.txt" ]; then
  log "manifesto:"
  sed 's/^/  /' "$SNAPSHOT/manifest.txt"
fi

docker compose ps --status running --services 2>/dev/null | grep -qx "$DB_SERVICE" \
  || fail "serviço '$DB_SERVICE' não está rodando"

# Guarda: sobrescrever o banco real exige confirmação por variável, para que um
# restore de teste jamais apague o estado atual por engano.
if [ "$RESTORE_DB" = "$DB_NAME" ] && [ "${CONFIRM_OVERWRITE:-}" != "yes" ]; then
  cat >&2 <<EOF
[restore] ERRO: isto SOBRESCREVE o banco '$DB_NAME' (dados atuais perdidos).

  Para restaurar num banco de teste (recomendado, não destrutivo):
    RESTORE_DB=jarvis_restore_test scripts/restore.sh $SNAPSHOT

  Para sobrescrever o banco real de propósito:
    CONFIRM_OVERWRITE=yes scripts/restore.sh $SNAPSHOT
EOF
  exit 1
fi

if [ "$RESTORE_DB" != "$DB_NAME" ]; then
  log "criando banco de destino '$RESTORE_DB'…"
  docker compose exec -T "$DB_SERVICE" psql -U "$DB_USER" -d postgres \
    -c "DROP DATABASE IF EXISTS \"$RESTORE_DB\";" >/dev/null
  docker compose exec -T "$DB_SERVICE" psql -U "$DB_USER" -d postgres \
    -c "CREATE DATABASE \"$RESTORE_DB\";" >/dev/null
fi

log "restaurando em '$RESTORE_DB'…"
# pg_restore devolve exit != 0 por avisos benignos (ex.: DROP de objeto ausente
# num banco novo). O que importa é a verificação de conteúdo logo abaixo.
docker compose exec -T "$DB_SERVICE" \
  pg_restore -U "$DB_USER" -d "$RESTORE_DB" --clean --if-exists --no-owner --no-acl \
  < "$SNAPSHOT/db.dump" 2>/tmp/jarvis-restore.err || true

tables=$(docker compose exec -T "$DB_SERVICE" psql -U "$DB_USER" -d "$RESTORE_DB" -tAc \
  "select count(*) from information_schema.tables where table_schema='public';" | tr -d '[:space:]')
[ "${tables:-0}" -gt 0 ] || fail "nenhuma tabela restaurada. Detalhe: $(tail -3 /tmp/jarvis-restore.err)"
log "tabelas restauradas: $tables"

for t in agents projects tasks agent_memories briefings; do
  n=$(docker compose exec -T "$DB_SERVICE" psql -U "$DB_USER" -d "$RESTORE_DB" -tAc \
    "select count(*) from $t;" 2>/dev/null | tr -d '[:space:]' || echo "-")
  printf '[restore]   %-16s %s\n' "$t" "$n"
done

if [ "$RESTORE_FILES" = "1" ]; then
  for dir in obsidian reports exports; do
    if [ -f "$SNAPSHOT/$dir.tar.gz" ]; then
      tar -xzf "$SNAPSHOT/$dir.tar.gz" -C storage
      log "$dir restaurado"
    fi
  done
fi

log "concluído."
