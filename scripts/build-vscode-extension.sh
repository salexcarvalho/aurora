#!/usr/bin/env bash
# Gera o .vsix da extensão Aurora Estúdio localmente (sem publicar, sem instalar nada global).
# Etapas: npm ci -> typecheck -> lint -> testes -> audit -> bundle -> vsce package -> SHA-256.
# O vsce é dependência de desenvolvimento local da extensão (npx --no-install).
# Saída: extensions/vscode/dist/aurora-studio-<versão>.vsix e .sha256 (ignorados pelo Git).
# Variáveis: SKIP_AUDIT=1 pula o npm audit (por exemplo, sem rede).
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly ROOT_DIR
readonly EXT_DIR="$ROOT_DIR/extensions/vscode"

etapa() { printf '\n==> %s\n' "$1"; }

cd "$EXT_DIR"

etapa "Dependências (npm ci, somente em extensions/vscode)"
npm ci --no-audit --no-fund

etapa "Typecheck"
npm run --silent typecheck

etapa "Lint (ESLint + sonarjs)"
npm run --silent lint

etapa "Testes (vitest)"
npm run --silent test

if [[ "${SKIP_AUDIT:-0}" != "1" ]]; then
  etapa "npm audit (alto ou crítico)"
  npm audit --audit-level=high
fi

etapa "Bundle (esbuild)"
npm run --silent build

VERSION="$(node -p "require('./package.json').version")"
NAME="$(node -p "require('./package.json').name")"
readonly VSIX="dist/${NAME}-${VERSION}.vsix"

etapa "Empacotamento (vsce package)"
rm -f dist/*.vsix dist/*.sha256
npx --no-install @vscode/vsce package --no-dependencies --out "$VSIX"

etapa "SHA-256"
(cd dist && sha256sum "$(basename "$VSIX")" | tee "$(basename "$VSIX").sha256")

printf '\nVSIX: %s (%s bytes)\n' "$EXT_DIR/$VSIX" "$(stat -c %s "$VSIX")"
printf 'Instalar: code --install-extension %s\n' "$EXT_DIR/$VSIX"
