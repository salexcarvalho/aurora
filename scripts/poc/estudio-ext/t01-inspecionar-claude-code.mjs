#!/usr/bin/env node
// T0.1 (parte estatica): inspeciona a extensao anthropic.claude-code instalada, SOMENTE LEITURA.
// Registra versao, engines, comandos contribuidos, handler de URI e o caminho ate o campo de
// entrada do webview, para decidir D-04. Nao executa nada da extensao.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { createReport, out } from "./lib.mjs";

const ROOTS = [join(homedir(), ".vscode", "extensions"), join(homedir(), ".vscode-server", "extensions")];
const PREFIX = "anthropic.claude-code-";

function findExtensions() {
  return ROOTS.filter(existsSync).flatMap((root) =>
    readdirSync(root).filter((d) => d.startsWith(PREFIX)).map((d) => join(root, d)),
  );
}

function excerpt(text, needle, before, after) {
  const at = text.indexOf(needle);
  if (at === -1) return null;
  return text.slice(Math.max(0, at - before), at + needle.length + after);
}

function inspect(report, dir) {
  out(`\n## ${dir}`);
  const pkg = JSON.parse(readFileSync(join(dir, "package.json"), "utf8"));
  const commands = (pkg.contributes?.commands ?? []).map((c) => c.command);
  report.info("versao / engines.vscode", `${pkg.version} / ${pkg.engines?.vscode}`);
  report.info("extensionKind declarado", String(pkg.extensionKind ?? "(nao declarado -> padrao de extensao com 'main': workspace)"));
  report.info("capabilities.untrustedWorkspaces", JSON.stringify(pkg.capabilities?.untrustedWorkspaces?.supported));
  report.check(commands.includes("claude-vscode.primaryEditor.open"), "E2: comando claude-vscode.primaryEditor.open contribuido no package.json");
  report.info("outros comandos relevantes", commands.filter((c) => /open|focus|newConversation/.test(c)).join(", "));
  report.info("uriHandler no package.json", "nao existe contribuicao declarativa; o handler e registrado em runtime (window.registerUriHandler)");

  const js = readFileSync(join(dir, "extension.js"), "utf8");
  const handler = excerpt(js, 'case"/open":', 0, 220);
  report.check(Boolean(handler?.includes('C.get("prompt")') || handler?.includes('.get("prompt")')), "E1: handler de URI /open le o parametro 'prompt'");
  report.check(Boolean(handler?.includes("primaryEditor.open")), "E1 delega ao mesmo comando interno E2 (primaryEditor.open)");
  if (handler) out(`     trecho: ${handler.replaceAll(/\s+/g, " ")}`);
  const reg = excerpt(js, 'registerCommand(e,t)', 20, 60);
  report.info("wrapper de registro de comandos", reg ? "usa commands.registerCommand real (comando visivel ao getCommands)" : "nao localizado");
  const panel = excerpt(js, 'Up("claude-vscode.primaryEditor.open"', 0, 130);
  if (panel) out(`     primaryEditor.open: ${panel}`);
  const prefill = excerpt(js, "initialPrompt:t", 10, 30);
  report.check(Boolean(prefill), "extension.js repassa initialPrompt ao webview (activate_session)");

  const web = readFileSync(join(dir, "webview", "index.js"), "utf8");
  const setInput = excerpt(web, "setInputText(xr)", 90, 70);
  report.check(Boolean(setInput), "webview aplica initialPrompt com setInputText (pre-preenche, nao envia)");
  if (setInput) out(`     webview: ${setInput.replaceAll(/\s+/g, " ")}`);
}

const dirs = findExtensions();
const report = createReport("T0.1 inspecao estatica da extensao anthropic.claude-code");
if (dirs.length === 0) report.check(false, "extensao instalada", `nada em ${ROOTS.join(" ou ")}`);
for (const dir of dirs) inspect(report, dir);
out("\nLimite: leitura de codigo minificado prova a existencia e o desenho, nao o comportamento em uma janela real; ver probe-ext/.");
process.exitCode = report.finish();
