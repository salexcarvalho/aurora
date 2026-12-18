// Cola entre o núcleo testável (flow, deliver, sessionsView) e a API do VS Code:
// registra a view e os comandos, e implementa as portas de UI e de entrega. Nada aqui decide política.
import { randomBytes } from "node:crypto";
import * as vscode from "vscode";
import {
  CLAUDE_EXTENSION_ID,
  deliverToClaudeCode,
  type DeliveryPorts,
} from "./deliver";
import { runDelivery, type FlowDeps, type FlowUi } from "./flow";
import type { HttpClient } from "./http";
import type { SafeLogger } from "./log";
import { isSessionNode, SessionsProvider, VIEW_ID } from "./sessionsView";
import { isDeliverable, MAX_SESSIONS, safeLabel, sessionState, sessionTitle } from "./sessionsModel";
import { describeError } from "./status";
import { StudioApi, type LaunchProject, type StudioAuth, type UsCandidate } from "./studioApi";
import { isCopyMessage, renderTextPanelHtml } from "./textPanelHtml";

export const CMD_DELIVER = "aurora.deliver";
export const CMD_REFRESH_SESSIONS = "aurora.sessions.refresh";
const CONTEXT_CONNECTED = "aurora.connected";
const CONFIG_SECTION = "aurora";
const CONFIG_URI_FALLBACK = "delivery.allowUriFallback";
const US_ID_PATTERN = /^\d{1,8}$/;
const OTHER_US = "Informar outro ID…";

export interface StudioFeatureDeps {
  readonly http: HttpClient;
  readonly auth: StudioAuth;
  readonly log: SafeLogger;
}

function folderNames(): string[] {
  return (vscode.workspace.workspaceFolders ?? []).map((folder) => folder.name);
}

function validateUsId(value: string): string | undefined {
  const id = Number(value);
  return US_ID_PATTERN.test(value.trim()) && id >= 1 ? undefined : "Informe o ID numérico da US (1 a 99999999).";
}

async function typeUsId(): Promise<number | undefined> {
  const value = await vscode.window.showInputBox({
    title: "Aurora: ID da US Corp",
    prompt: "O prompt entregue será a entrada da esteira (/corp-work-item <ID>)",
    ignoreFocusOut: true,
    validateInput: validateUsId,
  });
  return value === undefined ? undefined : Number(value.trim());
}

async function pickUs(candidates: readonly UsCandidate[]): Promise<number | undefined> {
  const items = [
    ...candidates.map((item) => ({ label: `#${item.id}`, description: safeLabel(item.title, "—"), id: item.id })),
    { label: OTHER_US, description: "", id: 0 },
  ];
  const picked = await vscode.window.showQuickPick(items, {
    title: "Aurora: US Corp",
    placeHolder: "Qual US este prompt atende?",
    ignoreFocusOut: true,
  });
  if (!picked) {
    return undefined;
  }
  return picked.id === 0 ? typeUsId() : picked.id;
}

const flowUi: FlowUi = {
  isTrusted: () => vscode.workspace.isTrusted,
  folderNames,
  async pickProject(projects: readonly LaunchProject[]) {
    const items = projects.map((project) => ({
      label: safeLabel(project.name, project.id),
      description: project.group ?? "",
      detail: project.restricted ? "Projeto restrito" : "",
      id: project.id,
    }));
    const picked = await vscode.window.showQuickPick(items, {
      title: "Aurora: projeto de destino",
      placeHolder: "Em qual projeto você está trabalhando?",
      ignoreFocusOut: true,
    });
    return picked?.id;
  },
  askUsId: (candidates) => (candidates.length > 0 ? pickUs(candidates) : typeUsId()),
  async confirm(model) {
    const choice = await vscode.window.showWarningMessage(
      model.message,
      { modal: true, detail: model.detail },
      model.confirmLabel,
    );
    return choice === model.confirmLabel;
  },
  progress: (title, task) =>
    Promise.resolve(vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title }, task)),
  notify(kind, message) {
    switch (kind) {
      case "error":
        void vscode.window.showErrorMessage(message);
        break;
      case "warning":
        void vscode.window.showWarningMessage(message);
        break;
      default:
        void vscode.window.showInformationMessage(message);
    }
  },
};

function claudePorts(): DeliveryPorts {
  return {
    allowUriFallback: vscode.workspace.getConfiguration(CONFIG_SECTION).get<boolean>(CONFIG_URI_FALLBACK, false),
    hasCommand: async (id) => (await vscode.commands.getCommands(true)).includes(id),
    async activateClaudeCode() {
      const extension = vscode.extensions.getExtension(CLAUDE_EXTENSION_ID);
      if (!extension) {
        return false;
      }
      try {
        await extension.activate();
        return true;
      } catch {
        return false;
      }
    },
    async runCommand(id, args) {
      await vscode.commands.executeCommand(id, ...args);
    },
    // Uri.from codifica o componente uma vez; o Claude Code recebe `query` decodificado e aplica URLSearchParams
    // (Fase 0), por isso o valor vai com encodeURIComponent.
    openUri: async (text) =>
      vscode.env.openExternal(
        vscode.Uri.from({
          scheme: vscode.env.uriScheme,
          authority: CLAUDE_EXTENSION_ID,
          path: "/open",
          query: `prompt=${encodeURIComponent(text)}`,
        }),
      ),
  };
}

export class StudioFeature {
  private readonly api: StudioApi;
  private readonly provider: SessionsProvider;
  private textPanel: vscode.WebviewPanel | undefined;
  private connected = false;

  constructor(private readonly deps: StudioFeatureDeps) {
    this.api = new StudioApi(deps.http, deps.auth);
    this.provider = new SessionsProvider(this.api, deps.log);
    void vscode.commands.executeCommand("setContext", CONTEXT_CONNECTED, false);
  }

  register(): vscode.Disposable[] {
    return [
      vscode.window.createTreeView(VIEW_ID, { treeDataProvider: this.provider }),
      vscode.commands.registerCommand(CMD_DELIVER, (node?: unknown) => this.deliver(node)),
      vscode.commands.registerCommand(CMD_REFRESH_SESSIONS, () => this.provider.refresh()),
      { dispose: () => this.textPanel?.dispose() },
    ];
  }

  /** Chamado pela barra de status: só "conectado" libera a view e a entrega. */
  onConnectionChange(connected: boolean): void {
    this.connected = connected;
    void vscode.commands.executeCommand("setContext", CONTEXT_CONNECTED, connected);
    this.provider.setConnected(connected);
  }

  private async deliver(node?: unknown): Promise<void> {
    const sessionId = isSessionNode(node) ? node.summary.id : await this.pickSession();
    if (sessionId === undefined) {
      return;
    }
    await runDelivery(sessionId, this.flowDeps());
  }

  private flowDeps(): FlowDeps {
    return {
      api: this.api,
      ui: flowUi,
      deliver: (text) => deliverToClaudeCode(text, claudePorts()),
      showText: (text) => this.showText(text),
      log: this.deps.log,
      onDelivered: () => this.provider.refresh(),
    };
  }

  /** Comando chamado fora da view (paleta): pergunta qual sessão aprovada entregar. */
  private async pickSession(): Promise<string | undefined> {
    if (!this.connected) {
      void vscode.window.showWarningMessage("Aurora: você não está conectado. Use Aurora: Entrar.");
      return undefined;
    }
    try {
      const approved = (await this.api.listSessions()).filter(isDeliverable).slice(0, MAX_SESSIONS);
      if (approved.length === 0) {
        void vscode.window.showInformationMessage("Aurora: nenhuma sessão do Estúdio com prompt aprovado.");
        return undefined;
      }
      const picked = await vscode.window.showQuickPick(
        approved.map((summary) => ({ label: sessionTitle(summary), description: sessionState(summary), id: summary.id })),
        { title: "Aurora: sessão a entregar", ignoreFocusOut: true },
      );
      return picked?.id;
    } catch (error) {
      void vscode.window.showErrorMessage(`Aurora: ${describeError(error)}`);
      return undefined;
    }
  }

  /** E4: painel sem rede (CSP `default-src 'none'`); o texto só é copiado se o usuário clicar em "Copiar". */
  private showText(text: string): void {
    this.textPanel?.dispose();
    const panel = vscode.window.createWebviewPanel(
      "aurora.promptText",
      "Prompt do Estúdio",
      vscode.ViewColumn.Active,
      { enableScripts: true, localResourceRoots: [], retainContextWhenHidden: false },
    );
    const nonce = randomBytes(16).toString("base64url");
    panel.webview.html = renderTextPanelHtml({ text, nonce, cspSource: panel.webview.cspSource });
    panel.webview.onDidReceiveMessage((message: unknown) => {
      if (isCopyMessage(message)) {
        void vscode.env.clipboard.writeText(text);
        void vscode.window.showInformationMessage("Aurora: texto copiado.");
      }
    });
    panel.onDidDispose(() => {
      if (this.textPanel === panel) {
        this.textPanel = undefined;
      }
    });
    this.textPanel = panel;
  }
}
