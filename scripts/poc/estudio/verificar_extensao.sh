#!/usr/bin/env bash
# Fase 0 do Estudio de Prompt: verificacao SOMENTE LEITURA da extensao anthropic.claude-code.
# Confirma, no codigo instalado, que a URI /open pre-preenche o campo sem enviar.
set -euo pipefail

ext_dir="$(find "${HOME}/.vscode/extensions" "${HOME}/.vscode-server/extensions" \
  -maxdepth 1 -type d -name 'anthropic.claude-code-*' 2>/dev/null | sort -V | tail -n 1 || true)"
if [[ -z "${ext_dir}" ]]; then
  echo "extensao anthropic.claude-code nao encontrada" >&2
  exit 1
fi
ext_js="${ext_dir}/extension.js"
web_js="${ext_dir}/webview/index.js"
echo "extensao: $(basename "${ext_dir}")"

# Mostra "arquivo:linha" e um trecho de ate 260 caracteres em volta do padrao.
excerpt() {
  local file="$1" pattern="$2" before="$3" after="$4"
  local line
  line="$(grep -n -m 1 -F -- "${pattern}" "${file}" | cut -d: -f1 || true)"
  if [[ -z "${line}" ]]; then
    echo "NAO ENCONTRADO: ${pattern}" >&2
    return 1
  fi
  echo "--- $(basename "${file}"):${line}"
  grep -m 1 -o -E -- ".{0,${before}}$(printf '%s' "${pattern}" | sed 's/[][\.*^$(){}?+|/]/\\&/g').{0,${after}}" "${file}"
}

echo "== 1. Handler de URI: caminho /open le 'prompt' e 'session'"
excerpt "${ext_js}" 'case"/open":' 20 230
echo "== 2. Comando que cria o painel recebe (sessao, prompt)"
excerpt "${ext_js}" 'claude-vscode.primaryEditor.open",async' 0 150
echo "== 3. Webview: initialPrompt vai para setInputText (pre-preenche, sem submit)"
excerpt "${web_js}" 'setInputText(xr)' 80 120
echo "== 4. Conferencia: 'initialPrompt' nao aparece ao lado de send/submit"
if grep -o -E '.{0,60}initialPrompt.{0,60}' "${web_js}" | grep -i -E 'sendMessage|submit|\.send\(' ; then
  echo "ATENCAO: ocorrencia suspeita acima" >&2
  exit 2
fi
echo "ok: nenhuma ocorrencia de envio automatico ligada a initialPrompt"
