#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
OUTPUT_DIR="${SBOM_OUTPUT_DIR:-$ROOT_DIR/results/sbom}"
MODE="${1:-all}"

if [[ "$MODE" != "audit" && "$MODE" != "sbom" && "$MODE" != "all" ]]; then
  echo "Uso: $0 [audit|sbom|all]" >&2
  exit 2
fi

PYTHON_BIN="${PYTHON_BIN:-}"
if [[ -z "$PYTHON_BIN" ]]; then
  if [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
    PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
  elif command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3)"
  else
    echo "Python 3 não encontrado." >&2
    exit 2
  fi
fi

if ! "$PYTHON_BIN" -m pip_audit --version >/dev/null 2>&1; then
  echo "pip-audit não está instalado no ambiente selecionado." >&2
  exit 2
fi

profiles=(core automation stt dev)
locks=(requirements.lock requirements-automation.lock requirements-stt.lock requirements-dev.lock)

cd "$BACKEND_DIR"
if [[ "$MODE" == "audit" || "$MODE" == "all" ]]; then
  for index in "${!profiles[@]}"; do
    echo "Auditando perfil Python: ${profiles[$index]}"
    "$PYTHON_BIN" -m pip_audit --strict --require-hashes --progress-spinner off -r "${locks[$index]}"
  done
fi

if [[ "$MODE" == "sbom" || "$MODE" == "all" ]]; then
  mkdir -p "$OUTPUT_DIR"
  for index in "${!profiles[@]}"; do
    target="$OUTPUT_DIR/python-${profiles[$index]}.cdx.json"
    temporary="${target}.tmp"
    echo "Gerando SBOM CycloneDX: ${profiles[$index]}"
    "$PYTHON_BIN" -m pip_audit --strict --require-hashes --progress-spinner off \
      -r "${locks[$index]}" --format cyclonedx-json --output "$temporary"
    mv "$temporary" "$target"
  done
fi
