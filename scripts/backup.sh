#!/usr/bin/env bash
# Snapshot completo do "segundo cérebro": banco + vault Obsidian + relatórios.
#
# O banco vive só no volume Docker `jarvis_pgdata`. Perder o volume apaga
# memórias de agente, briefings, workspace do Instagram e integrações.
#
# Uso:
#   scripts/backup.sh                 # cria snapshot em storage/backups/
#   BACKUP_RETENTION_DAYS=30 ...      # muda a retenção (padrão: 14 dias)
#   BACKUP_DIR=/outro/lugar ...       # muda o destino
#
# Restauração: scripts/restore.sh <caminho-do-snapshot>
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

BACKUP_DIR="${BACKUP_DIR:-$ROOT/storage/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
DB_SERVICE="${DB_SERVICE:-db}"
DB_USER="${DB_USER:-jarvis}"
DB_NAME="${DB_NAME:-jarvis}"

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
dest="$BACKUP_DIR/$stamp"
mkdir -p "$dest"

log() { printf '[backup] %s\n' "$1"; }
fail() { printf '[backup] ERRO: %s\n' "$1" >&2; rm -rf "$dest"; exit 1; }

# --- Banco -----------------------------------------------------------------
# `pg_dump -Fc` (custom format) permite restauração seletiva e já vem
# comprimido. Sai por stdout do container para não depender de volume extra.
if ! docker compose ps --status running --services 2>/dev/null | grep -qx "$DB_SERVICE"; then
  fail "serviço '$DB_SERVICE' não está rodando. Suba com: docker compose up -d $DB_SERVICE"
fi

log "dump do banco '$DB_NAME'…"
if ! docker compose exec -T "$DB_SERVICE" \
    pg_dump -U "$DB_USER" -d "$DB_NAME" -Fc --no-owner --no-acl > "$dest/db.dump" 2>"$dest/db.err"; then
  fail "pg_dump falhou: $(head -3 "$dest/db.err")"
fi
rm -f "$dest/db.err"

db_bytes=$(stat -c%s "$dest/db.dump")
# Um dump custom-format válido começa com a assinatura "PGDMP".
if [ "$db_bytes" -lt 1024 ] || [ "$(head -c 5 "$dest/db.dump")" != "PGDMP" ]; then
  fail "dump inválido ou vazio (${db_bytes} bytes)"
fi
log "banco: $(numfmt --to=iec "$db_bytes" 2>/dev/null || echo "${db_bytes}B")"

# --- Conteúdo em disco -----------------------------------------------------
# O vault e os relatórios são markdown fora do banco; sem eles o snapshot não
# reconstrói o estado. Whisper fica de fora: são modelos rebaixáveis.
for dir in obsidian reports exports; do
  if [ -d "storage/$dir" ] && [ -n "$(ls -A "storage/$dir" 2>/dev/null)" ]; then
    tar -czf "$dest/$dir.tar.gz" -C storage "$dir"
    log "$dir: $(numfmt --to=iec "$(stat -c%s "$dest/$dir.tar.gz")" 2>/dev/null || echo ok)"
  fi
done

# --- Manifesto -------------------------------------------------------------
# Registra o head do Alembic: um dump só restaura limpo num schema compatível.
alembic_head="$(docker compose exec -T backend alembic current 2>/dev/null | tail -1 || echo "desconhecido")"
cat > "$dest/manifest.txt" <<EOF
criado_em=$stamp
db_name=$DB_NAME
db_dump_bytes=$db_bytes
alembic_current=$alembic_head
git_commit=$(git rev-parse --short HEAD 2>/dev/null || echo "sem-git")
conteudo=$(ls "$dest" | tr '\n' ' ')
EOF

# --- Retenção --------------------------------------------------------------
# Remove snapshots antigos. `-maxdepth 1 -type d` só pega diretórios de nível 1.
removed=0
while IFS= read -r old; do
  [ "$old" = "$BACKUP_DIR" ] && continue
  rm -rf "$old"
  removed=$((removed + 1))
done < <(find "$BACKUP_DIR" -maxdepth 1 -type d -mtime +"$RETENTION_DAYS" 2>/dev/null)
[ "$removed" -gt 0 ] && log "retenção: $removed snapshot(s) com mais de ${RETENTION_DAYS}d removido(s)"

log "snapshot pronto: $dest"
echo "$dest"
