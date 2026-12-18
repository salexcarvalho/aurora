// HTML do painel "mostrar o texto" (E4, AC4/AC7). Puro e testável.
// O texto do backend entra só escapado dentro de <pre>; não há innerHTML. A webview não faz rede
// (default-src 'none'), o script tem nonce e só envia a mensagem { type: "copy" }, que a extensão valida.

export interface TextPanelInput {
  readonly text: string;
  readonly nonce: string;
  readonly cspSource: string;
}

const NONCE_PATTERN = /^[A-Za-z0-9_-]{16,64}$/;
const CSP_SOURCE_PATTERN = /^[A-Za-z0-9:/._*-]{1,200}$/;

export function escapeHtml(text: string): string {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function renderTextPanelHtml(input: TextPanelInput): string {
  if (!NONCE_PATTERN.test(input.nonce) || !CSP_SOURCE_PATTERN.test(input.cspSource)) {
    throw new Error("Entrada inválida para o painel de texto.");
  }
  const { nonce, cspSource } = input;
  const csp = `default-src 'none'; style-src ${cspSource} 'nonce-${nonce}'; script-src 'nonce-${nonce}';`;
  return `<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="${csp}">
<title>Prompt do Estúdio</title>
<style nonce="${nonce}">
body { font-family: var(--vscode-font-family); color: var(--vscode-foreground); padding: 12px; }
pre { white-space: pre-wrap; word-break: break-word; font-family: var(--vscode-editor-font-family); }
button { margin-top: 8px; }
</style>
</head>
<body>
<p>O Claude Code não recebeu o texto. Ele está abaixo; copie só se quiser (nada é copiado sem o botão).</p>
<pre>${escapeHtml(input.text)}</pre>
<button id="copy" type="button">Copiar</button>
<script nonce="${nonce}">
const api = acquireVsCodeApi();
document.getElementById("copy").addEventListener("click", () => api.postMessage({ type: "copy" }));
</script>
</body>
</html>`;
}

/** A única mensagem aceita da webview é exatamente { type: "copy" }; o texto copiado é o que a extensão já guarda. */
export function isCopyMessage(raw: unknown): boolean {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) {
    return false;
  }
  const keys = Object.keys(raw);
  return keys.length === 1 && keys[0] === "type" && (raw as { type: unknown }).type === "copy";
}
