// Extensao DESCARTAVEL da Fase 0 (T0.1, T0.4, T0.5). Sem dependencias, sem rede, sem segredo.
// Os textos de teste sao sinteticos; mesmo assim o log registra so tamanho e hash curto.
// Nada e enviado: E1/E2 so pre-preenchem o campo do Claude Code; E3 usa shouldExecute=false.
"use strict";
const vscode = require("vscode");
const { createHash } = require("node:crypto");

const CLAUDE_ID = "anthropic.claude-code";
const CMD_OPEN = "claude-vscode.primaryEditor.open";
const DELAY_MS = 6000;

const PROMPTS = {
  simples: "[PoC Aurora] linha 1\nlinha 2 com acentos: a\u00e7\u00e3o, n\u00e3o, \u00e9\nlinha 3 fim",
  dificil: "[PoC Aurora] a&b=c 100% %41 + mais # hash ? interrogacao\nsegunda linha\ttab \"aspas\" 'simples' <tag> a\u00e7\u00e3o \u2014 fim",
};

let channel;

function windowName() {
  return vscode.workspace.name ?? "(sem workspace)";
}

function log(message) {
  channel.appendLine(`${new Date().toISOString()} ${message}`);
}

function describe(text) {
  const hash = createHash("sha256").update(text).digest("hex").slice(0, 8);
  return `chars=${text.length} linhas=${text.split("\n").length} sha256=${hash}`;
}

async function pickPrompt() {
  const choice = await vscode.window.showQuickPick(Object.keys(PROMPTS), { placeHolder: "Texto sintetico de teste" });
  return choice ? { name: choice, text: PROMPTS[choice] } : undefined;
}

async function claudeCommands() {
  const all = await vscode.commands.getCommands(true);
  return all.filter((c) => c.startsWith("claude-vscode."));
}

async function listar() {
  const cmds = await claudeCommands();
  const ext = vscode.extensions.getExtension(CLAUDE_ID);
  log(`claude-vscode.* via getCommands(true): ${cmds.length}; ${CMD_OPEN} presente=${cmds.includes(CMD_OPEN)}`);
  log(`extensao ${CLAUDE_ID}: instalada=${Boolean(ext)} ativa=${ext?.isActive} versao=${ext?.packageJSON?.version} extensionKind=${ext ? vscode.ExtensionKind[ext.extensionKind] : "n/a"}`);
  channel.show(true);
}

async function e2(prompt) {
  const cmds = await claudeCommands();
  if (!cmds.includes(CMD_OPEN)) {
    log(`E2 indisponivel: ${CMD_OPEN} nao existe (extensao ausente, inativa ou renomeada)`);
    return false;
  }
  const started = Date.now();
  await vscode.commands.executeCommand(CMD_OPEN, undefined, prompt.text);
  log(`E2 executado (${prompt.name}, ${describe(prompt.text)}) em ${Date.now() - started} ms; janela=${windowName()}`);
  return true;
}

async function e1(prompt) {
  // Uri.from codifica o componente uma vez; a extensao do Claude recebe uri.query decodificado e
  // aplica URLSearchParams, entao o valor vai com encodeURIComponent (ver relatorio).
  const uri = vscode.Uri.from({
    scheme: vscode.env.uriScheme,
    authority: CLAUDE_ID,
    path: "/open",
    query: `prompt=${encodeURIComponent(prompt.text)}`,
  });
  const started = Date.now();
  const ok = await vscode.env.openExternal(uri);
  log(`E1 openExternal -> ${ok} (${prompt.name}, ${describe(prompt.text)}, uri_chars=${uri.toString().length}) em ${Date.now() - started} ms; janela=${windowName()}`);
}

function e3(prompt) {
  // Texto sintetico inofensivo (echo). Observar se as quebras de linha executam no shell.
  const text = "echo POC-L1\necho POC-L2";
  const terminal = vscode.window.createTerminal({ name: "Aurora PoC E3" });
  terminal.show();
  terminal.sendText(text, false);
  log(`E3 sendText(shouldExecute=false) (${describe(text)}); prompt de teste ignorado=${prompt.name}`);
}

function guardTrusted(run) {
  return async () => {
    if (!vscode.workspace.isTrusted) {
      void vscode.window.showWarningMessage("Workspace nao confiavel: entrega desabilitada.");
      log("bloqueado: workspace nao confiavel");
      return;
    }
    await run();
  };
}

function delayed(run) {
  return guardTrusted(async () => {
    const prompt = await pickPrompt();
    if (!prompt) return;
    void vscode.window.showInformationMessage(`Troque o foco para OUTRA janela do VS Code agora (${DELAY_MS / 1000} s).`);
    log(`aguardando ${DELAY_MS} ms; janela de origem=${windowName()}`);
    await new Promise((resolve) => setTimeout(resolve, DELAY_MS));
    await run(prompt);
  });
}

async function ambiente() {
  const ext = vscode.extensions.getExtension(CLAUDE_ID);
  const self = vscode.extensions.getExtension("poc-local.aurora-poc-probe");
  const cfg = vscode.workspace.getConfiguration("auroraPoc");
  const machine = cfg.inspect("baseUrl");
  const windowScoped = cfg.inspect("baseUrlWindow");
  log(`vscode=${vscode.version} app=${vscode.env.appName} uiKind=${vscode.UIKind[vscode.env.uiKind]} remoteName=${vscode.env.remoteName ?? "(local)"} uriScheme=${vscode.env.uriScheme}`);
  log(`sonda: extensionKind=${self ? vscode.ExtensionKind[self.extensionKind] : "n/a"}; claude-code: extensionKind=${ext ? vscode.ExtensionKind[ext.extensionKind] : "n/a"} ativa=${ext?.isActive}`);
  log(`workspace.isTrusted=${vscode.workspace.isTrusted}; workspaceFolders=${vscode.workspace.workspaceFolders?.length ?? 0}`);
  log(`baseUrl (machine): efetivo=${cfg.get("baseUrl")} workspaceValue_presente=${machine?.workspaceValue !== undefined} workspaceFolderValue_presente=${machine?.workspaceFolderValue !== undefined}`);
  log(`baseUrlWindow (window): efetivo=${cfg.get("baseUrlWindow")} workspaceValue_presente=${windowScoped?.workspaceValue !== undefined}`);
  channel.show(true);
}

function activate(context) {
  channel = vscode.window.createOutputChannel("Aurora PoC");
  context.subscriptions.push(channel);
  const reg = (id, fn) => context.subscriptions.push(vscode.commands.registerCommand(id, fn));
  reg("auroraPoc.ambiente", ambiente);
  reg("auroraPoc.listar", listar);
  reg("auroraPoc.e2", guardTrusted(async () => { const p = await pickPrompt(); if (p) await e2(p); }));
  reg("auroraPoc.e1", guardTrusted(async () => { const p = await pickPrompt(); if (p) await e1(p); }));
  reg("auroraPoc.e2Atrasado", delayed(e2));
  reg("auroraPoc.e1Atrasado", delayed(e1));
  reg("auroraPoc.e3", guardTrusted(async () => { const p = await pickPrompt(); if (p) e3(p); }));
  context.subscriptions.push(vscode.workspace.onDidGrantWorkspaceTrust(() => log("workspace agora confiavel")));
  log("sonda ativada");
}

function deactivate() {}

module.exports = { activate, deactivate };
