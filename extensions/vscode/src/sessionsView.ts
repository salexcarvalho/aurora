// View "Aurora Estúdio" (T2.1): TreeView somente leitura das sessões (GET /sessions) com detalhe sob demanda.
// Cada sessão aprovada oferece "Entregar no Claude Code" (menu inline). Sem timers: atualiza ao conectar, ao
// pedir e depois de uma entrega. Erros viram uma linha de mensagem (sem corpo de resposta).
import * as vscode from "vscode";
import type { SafeLogger } from "./log";
import {
  MAX_SESSIONS,
  detailLines,
  isDeliverable,
  safeLabel,
  sessionState,
  sessionTitle,
} from "./sessionsModel";
import { describeError, errorCode } from "./status";
import type { SessionDetail, SessionSummary, StudioApi } from "./studioApi";

export const VIEW_ID = "aurora.sessions";
export const CONTEXT_APPROVED = "aurora.session.approved";
export const CONTEXT_SESSION = "aurora.session";

export type SessionsApiPort = Pick<StudioApi, "listSessions" | "getSession">;

export type SessionNode =
  | { readonly kind: "session"; readonly summary: SessionSummary }
  | { readonly kind: "line"; readonly text: string }
  | { readonly kind: "message"; readonly text: string };

export function isSessionNode(value: unknown): value is Extract<SessionNode, { kind: "session" }> {
  return (
    typeof value === "object" && value !== null && (value as { kind?: unknown }).kind === "session"
  );
}

export class SessionsProvider implements vscode.TreeDataProvider<SessionNode> {
  private readonly changed = new vscode.EventEmitter<SessionNode | undefined>();
  readonly onDidChangeTreeData = this.changed.event;
  private readonly details = new Map<string, SessionDetail>();
  private connected = false;

  constructor(
    private readonly api: SessionsApiPort,
    private readonly log: SafeLogger,
  ) {}

  setConnected(connected: boolean): void {
    this.connected = connected;
    this.refresh();
  }

  refresh(): void {
    this.details.clear();
    this.changed.fire(undefined);
  }

  getTreeItem(node: SessionNode): vscode.TreeItem {
    if (node.kind === "line") {
      return new vscode.TreeItem(node.text);
    }
    if (node.kind === "message") {
      const item = new vscode.TreeItem(node.text);
      item.iconPath = new vscode.ThemeIcon("warning");
      return item;
    }
    return this.sessionItem(node.summary);
  }

  private sessionItem(summary: SessionSummary): vscode.TreeItem {
    const item = new vscode.TreeItem(sessionTitle(summary), vscode.TreeItemCollapsibleState.Collapsed);
    item.id = summary.id;
    item.description = sessionState(summary, this.details.get(summary.id));
    item.contextValue = isDeliverable(summary) ? CONTEXT_APPROVED : CONTEXT_SESSION;
    item.iconPath = new vscode.ThemeIcon(isDeliverable(summary) ? "check" : "circle-outline");
    item.tooltip = `${item.label as string} (${item.description})`;
    return item;
  }

  async getChildren(node?: SessionNode): Promise<SessionNode[]> {
    if (!node) {
      return this.roots();
    }
    return node.kind === "session" ? this.children(node.summary) : [];
  }

  private async roots(): Promise<SessionNode[]> {
    if (!this.connected) {
      return [];
    }
    try {
      const sessions = (await this.api.listSessions()).slice(0, MAX_SESSIONS);
      this.log.info("studio.sessions.listed", { count: sessions.length });
      return sessions.map((summary) => ({ kind: "session", summary }));
    } catch (error) {
      this.log.info("studio.sessions.error", { code: errorCode(error) });
      return [{ kind: "message", text: safeLabel(describeError(error), "Falha ao listar sessões.", 200) }];
    }
  }

  private async children(summary: SessionSummary): Promise<SessionNode[]> {
    try {
      const known = this.details.has(summary.id);
      const detail = this.details.get(summary.id) ?? (await this.api.getSession(summary.id));
      this.details.set(summary.id, detail);
      if (!known && detail.launch) {
        this.changed.fire({ kind: "session", summary }); // o estado passa a "lançada"
      }
      return detailLines(detail).map((text) => ({ kind: "line", text }));
    } catch (error) {
      this.log.info("studio.session.error", { code: errorCode(error) });
      return [{ kind: "message", text: safeLabel(describeError(error), "Falha ao abrir a sessão.", 200) }];
    }
  }
}
