#!/usr/bin/env bash
# T0.1 (manual assistido): detecta se o texto do prompt aparece no argv de algum processo NOVO
# enquanto voce roda E1/E2 no VS Code. Procura o marcador sintetico "[PoC Aurora]" (puro ou
# codificado) e a URI do Claude Code em /proc/*/cmdline e imprime SO pid, nome do processo e se
# casou; nunca imprime o argv. Shells (bash/sh) e este proprio script sao ignorados.
# Uso: ./observar-argv.sh [segundos=30]   (rode, va ao VS Code e execute E1 e depois E2)
set -uo pipefail

duracao="${1:-30}"
marcadores=("[PoC Aurora]" "%5BPoC%20Aurora%5D" "PoC%20Aurora" "anthropic.claude-code/open")
declare -A ignorar=()
declare -A visto=()

casa() {
  local conteudo marca partes
  mapfile -d '' -t partes 2>/dev/null <"/proc/$1/cmdline" || return 1
  conteudo="${partes[*]}"
  [[ -z "${conteudo}" ]] && return 1
  for marca in "${marcadores[@]}"; do
    [[ "${conteudo}" == *"${marca}"* ]] && return 0
  done
  return 1
}

varrer() {
  local modo="$1" dir pid nome
  for dir in /proc/[0-9]*; do
    pid="${dir#/proc/}"
    [[ "${pid}" == "$$" || -n "${ignorar[$pid]:-}" || -n "${visto[$pid]:-}" ]] && continue
    casa "${pid}" || continue
    nome="$(cat "/proc/${pid}/comm" 2>/dev/null || echo '?')"
    if [[ "${modo}" == base ]]; then
      ignorar[$pid]=1
    elif [[ "${nome}" != bash && "${nome}" != sh ]]; then
      visto[$pid]=1
      echo "ACHOU marcador no argv: pid=${pid} processo=${nome} (conteudo omitido)"
    fi
  done
}

varrer base
echo "linha de base: ${#ignorar[@]} processo(s) ja continham o marcador (ignorados)"
echo "observando por ${duracao}s; execute E1/E2 agora"
fim=$((SECONDS + duracao))
while ((SECONDS < fim)); do
  varrer novo
  sleep 0.05
done
if ((${#visto[@]} == 0)); then
  echo "RESULTADO: nenhum processo novo tinha o marcador no argv (prompt NAO trafegou por linha de comando)"
else
  echo "RESULTADO: ${#visto[@]} processo(s) novo(s) com o marcador no argv"
fi
