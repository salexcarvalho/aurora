#!/usr/bin/env bash
# Instala o host agent como serviço systemd --user (sem sudo). Idempotente.
#
#   scripts/install-host-agent.sh              instala, habilita e inicia
#   scripts/install-host-agent.sh --print      só imprime a unit gerada
#   scripts/install-host-agent.sh --no-enable  grava a unit sem tocar no systemctl
#
# Variáveis:
#   JARVIS_ENV_FILE   .env usado pelo serviço (default: <repo>/.env)
#   SYSTEMD_USER_DIR  destino da unit (default: ~/.config/systemd/user)
set -euo pipefail

# Em bash 5.2 "&" no texto de substituição ${var//a/b} é especial; caminhos
# podem conter "&".
shopt -u patsub_replacement 2>/dev/null || true

UNIT_NAME="jarvis-host-agent.service"
SOURCE="${BASH_SOURCE[0]}"
while [ -h "$SOURCE" ]; do
  DIR="$(cd -P "$(dirname "$SOURCE")" && pwd)"
  SOURCE="$(readlink "$SOURCE")"
  [[ $SOURCE != /* ]] && SOURCE="$DIR/$SOURCE"
done
ROOT="$(cd -P "$(dirname "$SOURCE")/.." && pwd)"
TEMPLATE="$ROOT/scripts/systemd/$UNIT_NAME"
ENV_FILE="${JARVIS_ENV_FILE:-$ROOT/.env}"
UNIT_DIR="${SYSTEMD_USER_DIR:-$HOME/.config/systemd/user}"

MODE="install"
case "${1:-}" in
  "") ;;
  --print) MODE="print" ;;
  --no-enable) MODE="write" ;;
  *) echo "uso: $0 [--print|--no-enable]" >&2; exit 2 ;;
esac

# Escapes do systemd: "%" -> "%%", "$" -> "$$"; dentro de aspas, "\" e '"'.
escape_percent() { local v="${1//%/%%}"; printf '%s' "${v//\$/\$\$}"; }
escape_quoted() {
  local v="${1//\\/\\\\}"
  v="${v//\"/\\\"}"
  escape_percent "$v"
}

[ -f "$TEMPLATE" ] || { echo "template não encontrado: $TEMPLATE" >&2; exit 1; }
[ -x "$ROOT/backend/.venv/bin/python" ] || {
  echo "backend/.venv ausente: crie com 'python3 -m venv backend/.venv && backend/.venv/bin/pip install -e backend'" >&2
  exit 1
}
[ -f "$ENV_FILE" ] || { echo "arquivo .env não encontrado: $ENV_FILE (defina JARVIS_ENV_FILE)" >&2; exit 1; }
ENV_FILE="$(cd -P "$(dirname "$ENV_FILE")" && pwd)/$(basename "$ENV_FILE")"

if ! grep -Eq '^DESKTOP_HOST_AGENT_TOKEN=.{32,}' "$ENV_FILE"; then
  echo "DESKTOP_HOST_AGENT_TOKEN (>= 32 caracteres) ausente em $ENV_FILE" >&2
  exit 1
fi
if ! grep -Eq '^HOST_AGENT_APPROVAL_SECRET=.{32,}' "$ENV_FILE"; then
  echo "aviso: HOST_AGENT_APPROVAL_SECRET ausente em $ENV_FILE — ações de risco serão recusadas (403)." >&2
fi

CONTENT="$(<"$TEMPLATE")"
CONTENT="${CONTENT//@ROOT_URL@/$(escape_percent "${ROOT// /%20}")}"
CONTENT="${CONTENT//@ROOT_DIR@/$(escape_percent "$ROOT")}"
CONTENT="${CONTENT//@ENV_FILE@/$(escape_quoted "$ENV_FILE")}"
CONTENT="${CONTENT//@ROOT@/$(escape_quoted "$ROOT")}"

if [ "$MODE" = "print" ]; then
  printf '%s\n' "$CONTENT"
  exit 0
fi

mkdir -p "$UNIT_DIR"
TARGET="$UNIT_DIR/$UNIT_NAME"
CHANGED=1
if [ -f "$TARGET" ] && [ "$(<"$TARGET")" = "$CONTENT" ]; then
  CHANGED=0
fi
if [ "$CHANGED" = 1 ]; then
  TMP="$(mktemp "$UNIT_DIR/.${UNIT_NAME}.XXXXXX")"
  printf '%s\n' "$CONTENT" >"$TMP"
  chmod 0644 "$TMP"
  mv -f "$TMP" "$TARGET"
  echo "unit gravada em $TARGET"
else
  echo "unit já está atualizada: $TARGET"
fi

if [ "$MODE" = "write" ]; then
  exit 0
fi

systemctl --user daemon-reload
systemctl --user enable --now "$UNIT_NAME"
if [ "$CHANGED" = 1 ]; then
  systemctl --user restart "$UNIT_NAME"
fi
systemctl --user --no-pager --lines=0 status "$UNIT_NAME" || true
echo "dica: 'loginctl enable-linger $USER' mantém o serviço ativo sem sessão aberta."
