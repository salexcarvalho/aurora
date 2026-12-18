// Mecanismo de entrega no Claude Code (D-04, ordem fixada na Fase 0):
//   E2 comando interno `claude-vscode.primaryEditor.open` (sem argv, sem limite de URI, na janela do chamador)
//   -> E1 URI `vscode://anthropic.claude-code/open` (só se habilitada em aurora.delivery.allowUriFallback)
//   -> E4 mostrar o texto no painel da extensão (cópia só por ação explícita).
// E3 (terminal) está fora do caminho padrão. Nada aqui envia a mensagem: o comando só pré-preenche o campo.
// O texto nunca é registrado: erros dos comandos são descartados sem inspeção (podem ecoar argumentos).

export const CLAUDE_OPEN_COMMAND = "claude-vscode.primaryEditor.open";
export const CLAUDE_EXTENSION_ID = "anthropic.claude-code";

export type DeliveryMechanism = "command" | "uri" | "show_text";
export type FallbackReason = "claude_missing" | "command_failed" | "uri_failed" | "none";

export interface DeliveryResult {
  readonly mechanism: DeliveryMechanism;
  /** Por que não foi o comando interno (só quando `mechanism` não é "command"). */
  readonly reason: FallbackReason;
}

export interface DeliveryPorts {
  hasCommand(id: string): Promise<boolean>;
  /** Ativa a extensão do Claude Code se existir; devolve false se não estiver instalada ou falhar. */
  activateClaudeCode(): Promise<boolean>;
  runCommand(id: string, args: readonly unknown[]): Promise<void>;
  openUri(text: string): Promise<boolean>;
  readonly allowUriFallback: boolean;
}

async function commandAvailable(ports: DeliveryPorts): Promise<boolean> {
  if (await ports.hasCommand(CLAUDE_OPEN_COMMAND)) {
    return true;
  }
  return (await ports.activateClaudeCode()) && (await ports.hasCommand(CLAUDE_OPEN_COMMAND));
}

async function tryCommand(text: string, ports: DeliveryPorts): Promise<FallbackReason> {
  if (!(await commandAvailable(ports))) {
    return "claude_missing";
  }
  try {
    // sessionId indefinido = painel novo; o texto vai só no argumento do comando (nunca em argv de processo).
    await ports.runCommand(CLAUDE_OPEN_COMMAND, [undefined, text]);
    return "none";
  } catch {
    return "command_failed";
  }
}

async function tryUri(text: string, ports: DeliveryPorts): Promise<boolean> {
  try {
    return await ports.openUri(text);
  } catch {
    return false;
  }
}

export async function deliverToClaudeCode(text: string, ports: DeliveryPorts): Promise<DeliveryResult> {
  const reason = await tryCommand(text, ports);
  if (reason === "none") {
    return { mechanism: "command", reason };
  }
  if (!ports.allowUriFallback) {
    return { mechanism: "show_text", reason };
  }
  if (await tryUri(text, ports)) {
    return { mechanism: "uri", reason };
  }
  return { mechanism: "show_text", reason: "uri_failed" };
}
