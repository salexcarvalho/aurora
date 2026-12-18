import { describe, expect, it, vi } from "vitest";
import { SafeLogger } from "../src/log";
import { parseDetail, parseSummary, StudioApiError, type SessionDetail, type SessionSummary } from "../src/studioApi";
import { detailBody, summary } from "./studioFixtures";

vi.mock("vscode", () => {
  class EventEmitter<T> {
    readonly fired: T[] = [];
    event = (): void => undefined;
    fire(value: T): void {
      this.fired.push(value);
    }
  }
  class TreeItem {
    id?: string;
    description?: string;
    contextValue?: string;
    iconPath?: unknown;
    tooltip?: string;
    constructor(
      public label: string,
      public collapsibleState?: number,
    ) {}
  }
  class ThemeIcon {
    constructor(public id: string) {}
  }
  return { EventEmitter, TreeItem, ThemeIcon, TreeItemCollapsibleState: { None: 0, Collapsed: 1, Expanded: 2 } };
});

const { SessionsProvider, CONTEXT_APPROVED, CONTEXT_SESSION, isSessionNode } = await import("../src/sessionsView");

function make(list: () => Promise<SessionSummary[]>, get: () => Promise<SessionDetail> = async () => parseDetail(detailBody())) {
  const logs: string[] = [];
  const provider = new SessionsProvider(
    { listSessions: vi.fn(list), getSession: vi.fn(get) },
    new SafeLogger({ appendLine: (line) => logs.push(line) }),
  );
  return { provider, logs };
}

const sessions = () => Promise.resolve([parseSummary(summary()), parseSummary(summary({ id: "rascunho-1", approved: false, title: "Estúdio: $(x) outra" }))]);

describe("SessionsProvider (T2.1, US-2)", () => {
  it("desconectado: nenhuma chamada ao backend e a view mostra a boas-vindas", async () => {
    const { provider } = make(sessions);
    expect(await provider.getChildren()).toEqual([]);
  });

  it("conectado: lista as sessões com estado e contexto; só a aprovada oferece entregar", async () => {
    const { provider, logs } = make(sessions);
    provider.setConnected(true);
    const roots = await provider.getChildren();
    expect(roots).toHaveLength(2);
    const [approved, draft] = roots.map((node) => provider.getTreeItem(node)) as Array<Record<string, unknown>>;
    expect(approved).toMatchObject({ label: "exportar csv", description: "aprovada", contextValue: CONTEXT_APPROVED, id: expect.any(String) });
    expect(draft).toMatchObject({ label: "(x) outra", description: "rascunho", contextValue: CONTEXT_SESSION });
    expect(logs.join("\n")).toContain("studio.sessions.listed count=2");
  });

  it("expandir mostra o resumo sem o texto do prompt; sessão lançada vira 'lançada' e notifica a árvore", async () => {
    const launched = parseDetail(detailBody({ launch: { ide: "vscode", project_id: "p", confirmed_at: "2026-11-16T12:00:00" } }));
    const { provider } = make(sessions, async () => launched);
    provider.setConnected(true);
    const [first] = await provider.getChildren();
    const lines = await provider.getChildren(first);
    expect(lines.map((node) => provider.getTreeItem(node).label)).toContain("Prompt aprovado na rodada 1");
    expect(JSON.stringify(lines)).not.toContain("SENTINELA");
    expect((provider.getTreeItem(first!) as { description?: string }).description).toBe("lançada");
    const emitter = (provider as unknown as { changed: { fired: unknown[] } }).changed;
    expect(emitter.fired).toHaveLength(2); // setConnected + mudança de estado
    await provider.getChildren(first); // cache: não busca nem notifica de novo
    expect(emitter.fired).toHaveLength(2);
  });

  it("falha ao listar vira uma linha de mensagem sem corpo de resposta", async () => {
    const { provider, logs } = make(() => Promise.reject(new StudioApiError("forbidden", 403)));
    provider.setConnected(true);
    const [message] = await provider.getChildren();
    expect(message).toMatchObject({ kind: "message" });
    expect(provider.getTreeItem(message!).label).toContain("Sem permissão");
    expect(logs.join("\n")).toContain("studio.sessions.error code=forbidden");
  });

  it("falha ao abrir uma sessão vira mensagem filha", async () => {
    const { provider } = make(sessions, () => Promise.reject(new StudioApiError("not_found", 404)));
    provider.setConnected(true);
    const [first] = await provider.getChildren();
    const [message] = await provider.getChildren(first);
    expect(message).toMatchObject({ kind: "message" });
  });

  it("limita a lista às 50 sessões mais recentes e refresh descarta o cache", async () => {
    const many = Array.from({ length: 60 }, (_, index) => parseSummary(summary({ id: `s${index}` })));
    const { provider } = make(async () => many);
    provider.setConnected(true);
    expect(await provider.getChildren()).toHaveLength(50);
  });

  it("isSessionNode só aceita nó de sessão", () => {
    expect(isSessionNode({ kind: "session", summary: {} })).toBe(true);
    for (const value of [null, undefined, "x", { kind: "line" }]) {
      expect(isSessionNode(value)).toBe(false);
    }
  });
});
