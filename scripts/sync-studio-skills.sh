#!/usr/bin/env bash
# Copia a skill usada como rubrica do Estúdio de Prompt (andrej-karpathy-skills:karpathy-guidelines) do cache de
# plugins do Claude Code para storage/studio-skills/, montado SOMENTE LEITURA no container (ADR 0027, opção A).
#
# Cópia (não symlink): o container não enxerga ~/.claude. A versão vem do nome do diretório do cache e vai para o
# arquivo VERSION; o backend registra versão e hash (sem conteúdo) em cada rodada. Rodar de novo após atualizar o
# plugin e reiniciar o backend (a rubrica é relida quando o arquivo muda).
#
# Uso:
#   scripts/sync-studio-skills.sh                       # procura a versão mais nova no cache
#   KARPATHY_SKILL_DIR=/caminho/skills/karpathy-guidelines scripts/sync-studio-skills.sh
#   STUDIO_SKILLS_DIR=/outro/destino scripts/sync-studio-skills.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST_ROOT="${STUDIO_SKILLS_DIR:-$ROOT/storage/studio-skills}"
SKILL="karpathy-guidelines"
CACHE="${CLAUDE_PLUGINS_CACHE:-$HOME/.claude/plugins/cache}"

log() { printf '[studio-skills] %s\n' "$1"; }
fail() { printf '[studio-skills] ERRO: %s\n' "$1" >&2; exit 1; }

src="${KARPATHY_SKILL_DIR:-}"
if [ -z "$src" ]; then
  src="$(find "$CACHE" -type f -path "*/skills/$SKILL/SKILL.md" 2>/dev/null | sort -V | tail -n 1 | xargs -r dirname)"
fi
[ -n "$src" ] && [ -f "$src/SKILL.md" ] || fail "skill $SKILL não encontrada (defina KARPATHY_SKILL_DIR)"

# Versão = diretório logo acima de "skills/" no cache (ex.: .../andrej-karpathy-skills/1.0.0/skills/<skill>).
version="$(basename "$(dirname "$(dirname "$src")")")"
dest="$DEST_ROOT/$SKILL"
mkdir -p "$dest"
install -m 0644 "$src/SKILL.md" "$dest/SKILL.md"
printf '%s\n' "$version" > "$dest/VERSION"
hash="$(sha256sum "$dest/SKILL.md" | cut -c1-16)"
log "copiado $SKILL versão=$version sha256=$hash -> $dest"
