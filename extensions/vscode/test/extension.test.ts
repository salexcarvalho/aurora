import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemorySecrets } from "./helpers";
import { deliveryBody, FakeStudioBackend, LAUNCH_HASH, optionsBody, previewBody, PROMPT, SESSION_ID, summary } from "./studioFixtures";

type Handler = (...args: unknown[]) => unknown;

const host = vi.hoisted(() => ({
  trusted: true,
  commands: new Map<string, (...args: unknown[]) => unknown>(),
  secretListeners: [] as Array<(event: { key: string }) => unknown>,
  inputs: [] as Array<string | undefined>,
  item: { text: "", tooltip: "", command: "", name: "", show: () => undefined, dispose: () => undefined },
  lines: [] as string[],
  warnings: [] as string[],
  inputBoxCalls: 0,
  folders: [] as Array<{ name: string }>,
  claudeCommands: [] as string[],
  executed: [] as Array<{ id: string; args: unknown[] }>,
  contexts: [] as boolean[],
  modals: [] as Array<{ message: string; detail: string }>,
  modalChoice: "Entregar" as string | undefined,
  panels: [] as Array<{ html: string; onMessage: ((message: unknown) => void) | undefined; disposed: boolean }>,
  clipboard: [] as string[],
  order: [] as string[],
  uriFallback: false,
}));

vi.mock("vscode", () => ({
  version: "1.146.0",
  StatusBarAlignment: { Left: 1 },
  ProgressLocation: { Notification: 15 },
  ExtensionKind: { 1: "UI", 2: "Workspace", UI: 1, Workspace: 2 },
  ViewColumn: { Active: -1 },
  TreeItemCollapsibleState: { None: 0, Collapsed: 1, Expanded: 2 },
  ThemeIcon: class {
    constructor(readonly id: string) {}
  },
  TreeItem: class {
    constructor(
      readonly label: string,
      readonly collapsibleState?: number,
    ) {}
  },
  EventEmitter: class {
    event = (): void => undefined;
    fire(): void {}
  },
  Uri: { from: (parts: Record<string, string>) => parts },
  extensions: { getExtension: () => undefined },
  env: {
    remoteName: undefined,
    uriScheme: "vscode",
    openExternal: async () => true,
    clipboard: { writeText: async (text: string) => host.clipboard.push(text) },
  },
  commands: {
    registerCommand: (id: string, handler: Handler) => {
      host.commands.set(id, handler);
      return { dispose: () => undefined };
    },
    getCommands: async () => host.claudeCommands,
    executeCommand: async (id: string, ...args: unknown[]) => {
      if (id === "setContext") {
        host.contexts.push(args[1] as boolean);
        return undefined;
      }
      host.order.push("ide");
      host.executed.push({ id, args });
      return undefined;
    },
  },
  workspace: {
    get isTrusted() {
      return host.trusted;
    },
    workspaceFolders: undefined as unknown,
    getConfiguration: () => ({ get: (key: string, fallback?: unknown) => {
        if (key === "baseUrl") return "http://127.0.0.1:8091";
        return key === "delivery.allowUriFallback" ? host.uriFallback : fallback;
      } }),
    onDidChangeConfiguration: () => ({ dispose: () => undefined }),
  },
  window: {
    createOutputChannel: () => ({ appendLine: (line: string) => host.lines.push(line), show: () => undefined, dispose: () => undefined }),
    createStatusBarItem: () => host.item,
    showWarningMessage: async (message: string, options?: { modal?: boolean; detail?: string }) => {
      host.warnings.push(message);
      if (options?.modal) {
        host.order.push("modal");
        host.modals.push({ message, detail: options.detail ?? "" });
        return host.modalChoice;
      }
      return undefined;
    },
    createTreeView: () => ({ dispose: () => undefined }),
    showQuickPick: async (items: unknown[]) => items[0],
    createWebviewPanel: () => {
      const panel = { html: "", onMessage: undefined as ((message: unknown) => void) | undefined, disposed: false };
      host.panels.push(panel);
      return {
        webview: {
          cspSource: "vscode-webview://test",
          set html(value: string) {
            panel.html = value;
          },
          onDidReceiveMessage: (listener: (message: unknown) => void) => {
            panel.onMessage = listener;
            return { dispose: () => undefined };
          },
        },
        onDidDispose: () => ({ dispose: () => undefined }),
        dispose: () => {
          panel.disposed = true;
        },
      };
    },
    showInformationMessage: async () => undefined,
    showErrorMessage: async () => undefined,
    showInputBox: async () => {
      host.inputBoxCalls += 1;
      return host.inputs.shift();
    },
    withProgress: async (_options: unknown, task: () => Promise<unknown>) => task(),
  },
}));

const vscodeMock = await import("vscode");
const { activate } = await import("../src/extension");

function setup(secrets: MemorySecrets, backend: FakeStudioBackend): void {
  vi.stubGlobal("fetch", (input: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${new URL(input).pathname}`;
    if (key.includes("/launch/vscode")) {
      host.order.push("deliver");
    }
    return backend.studioFetch(input, init);
  });
  const context = {
    extension: { packageJSON: { version: "0.1.0" }, extensionKind: 1 },
    subscriptions: [] as unknown[],
    secrets: {
      get: (key: string) => secrets.get(key),
      store: (key: string, value: string) => secrets.store(key, value),
      delete: (key: string) => secrets.delete(key),
      onDidChange: (listener: (event: { key: string }) => unknown) => {
        host.secretListeners.push(listener);
        return { dispose: () => undefined };
      },
    },
  };
  activate(context as never);
}

async function runLogin(email: string, password: string): Promise<void> {
  host.inputs.push(email, password);
  await host.commands.get("aurora.login")!();
}

beforeEach(() => {
  host.trusted = true;
  host.commands.clear();
  host.secretListeners.length = 0;
  host.inputs.length = 0;
  host.lines.length = 0;
  host.warnings.length = 0;
  host.inputBoxCalls = 0;
  host.item.text = "";
  host.folders = [];
  host.claudeCommands = [];
  host.executed.length = 0;
  host.contexts.length = 0;
  host.modals.length = 0;
  host.modalChoice = "Entregar";
  host.panels.length = 0;
  host.clipboard.length = 0;
  host.order.length = 0;
  host.uriFallback = false;
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("extension: login", () => {
  it("em workspace não confiável o login não pede credenciais nem chama o backend", async () => {
    const backend = new FakeStudioBackend();
    setup(new MemorySecrets(), backend);
    host.trusted = false;
    await runLogin("s@example.com", "correct-horse");
    expect(host.inputBoxCalls).toBe(0);
    expect(host.warnings).toHaveLength(1);
    expect(backend.calls.filter((call) => call.url.endsWith("/login"))).toHaveLength(0);
  });

  it("re-login que falha com sessão ativa mantém a barra conectada (B3)", async () => {
    setup(new MemorySecrets(), new FakeStudioBackend());
    await runLogin("s@example.com", "correct-horse");
    expect(host.item.text).toContain("Usuário");
    await runLogin("s@example.com", "errada");
    expect(host.item.text).toContain("Usuário");
    expect(host.lines.join("\n")).toContain("auth.login.error");
  });

  it("login que falha sem sessão deixa a barra em 'entrar'", async () => {
    setup(new MemorySecrets(), new FakeStudioBackend());
    await runLogin("s@example.com", "errada");
    expect(host.item.text).toContain("entrar");
  });
});

describe("extension: secrets.onDidChange (B4)", () => {
  it("falha ao ler o segredo é registrada por código, sem token, e não vira rejeição", async () => {
    const secrets = new MemorySecrets();
    setup(secrets, new FakeStudioBackend());
    secrets.get = async () => {
      throw new Error("token=abc123");
    };
    const listener = host.secretListeners[0]!;
    await expect(listener({ key: "aurora.studio.refreshToken" })).resolves.toBeUndefined();
    const text = host.lines.join("\n");
    expect(text).toContain("secrets.change.failed");
    expect(text).not.toContain("abc123");
  });
});

const CLAUDE_OPEN = "claude-vscode.primaryEditor.open";
const sessionNode = { kind: "session", summary: { id: SESSION_ID, title: "x", approved: true } };

function studioRoutes(backend: FakeStudioBackend): void {
  backend.json("GET /sessions", [summary()]);
  backend.json(`GET /sessions/${SESSION_ID}/launch-options`, optionsBody());
  backend.json(`POST /sessions/${SESSION_ID}/launch/preview`, previewBody());
  backend.json(`POST /sessions/${SESSION_ID}/launch/vscode`, deliveryBody());
}

async function connected(backend: FakeStudioBackend): Promise<void> {
  studioRoutes(backend);
  setup(new MemorySecrets(), backend);
  host.folders = [{ name: "bussola" }];
  (vscodeMock.workspace as { workspaceFolders: unknown }).workspaceFolders = host.folders;
  await runLogin("s@example.com", "correct-horse");
}

describe("extension: entrega do prompt (Fase 2)", () => {
  it("registra os comandos e libera a view só depois de conectar", async () => {
    const backend = new FakeStudioBackend();
    setup(new MemorySecrets(), backend);
    expect(host.commands.has("aurora.deliver")).toBe(true);
    expect(host.commands.has("aurora.sessions.refresh")).toBe(true);
    expect(host.contexts.at(-1)).toBe(false);
    await runLogin("s@example.com", "correct-horse");
    expect(host.contexts.at(-1)).toBe(true);
    await host.commands.get("aurora.logout")!();
    expect(host.contexts.at(-1)).toBe(false);
  });

  it("fluxo completo: prévia, modal, entrega e comando interno, sem prompt em log, modal ou erro", async () => {
    const backend = new FakeStudioBackend();
    await connected(backend);
    host.claudeCommands = [CLAUDE_OPEN];
    await host.commands.get("aurora.deliver")!(sessionNode);
    expect(host.order).toEqual(["modal", "deliver", "ide"]);
    expect(host.executed).toEqual([{ id: CLAUDE_OPEN, args: [undefined, PROMPT] }]);
    const keys = backend.studioCalls.map((call) => call.key);
    expect(keys.indexOf(`POST /sessions/${SESSION_ID}/launch/preview`)).toBeLessThan(
      keys.indexOf(`POST /sessions/${SESSION_ID}/launch/vscode`),
    );
    const launch = backend.studioCalls.find((call) => call.key.endsWith("/launch/vscode"))!;
    expect(launch.body).toEqual({ launch_hash: LAUNCH_HASH, confirmed: true, delivery: "extension" });
    expect(host.modals).toHaveLength(1);
    expect(host.modals[0]!.detail).not.toContain("SENTINELA");
    const everything = [...host.lines, ...host.warnings].join("\n");
    expect(everything).not.toContain("SENTINELA");
    expect(everything).toContain("studio.deliver.done mechanism=command");
    expect(host.panels).toHaveLength(0);
  });

  it("recusar no modal não chama o backend de entrega nem o Claude Code (AC3)", async () => {
    const backend = new FakeStudioBackend();
    await connected(backend);
    host.claudeCommands = [CLAUDE_OPEN];
    host.modalChoice = undefined;
    await host.commands.get("aurora.deliver")!(sessionNode);
    expect(backend.studioCalls.some((call) => call.key.endsWith("/launch/vscode"))).toBe(false);
    expect(host.executed).toHaveLength(0);
  });

  it("workspace não confiável: a entrega não chama o backend (AC9)", async () => {
    const backend = new FakeStudioBackend();
    await connected(backend);
    const before = backend.studioCalls.length;
    host.trusted = false;
    await host.commands.get("aurora.deliver")!(sessionNode);
    expect(backend.studioCalls).toHaveLength(before);
    expect(host.modals).toHaveLength(0);
    expect(host.warnings.some((message) => message.includes("não confiável"))).toBe(true);
  });

  it("sem o Claude Code: o texto aparece num painel sem rede e só é copiado ao clicar (AC4, AC7)", async () => {
    const backend = new FakeStudioBackend();
    await connected(backend);
    host.claudeCommands = [];
    await host.commands.get("aurora.deliver")!(sessionNode);
    expect(host.executed).toHaveLength(0);
    expect(host.panels).toHaveLength(1);
    const panel = host.panels[0]!;
    expect(panel.html).toContain("default-src 'none'");
    expect(panel.html).toContain("PROMPT-SENTINELA");
    expect(host.clipboard).toHaveLength(0);
    panel.onMessage!({ type: "copy", text: "outro" });
    panel.onMessage!("copy");
    expect(host.clipboard).toHaveLength(0);
    panel.onMessage!({ type: "copy" });
    expect(host.clipboard).toEqual([PROMPT]);
    expect(host.lines.join("\n")).not.toContain("SENTINELA");
  });

  it("a URI de reserva fica desligada por padrão (E1 só com a opção ligada)", async () => {
    const backend = new FakeStudioBackend();
    await connected(backend);
    host.claudeCommands = [];
    const opened: unknown[] = [];
    (vscodeMock.env as unknown as { openExternal: (uri: unknown) => Promise<boolean> }).openExternal = async (uri) => {
      opened.push(uri);
      return true;
    };
    await host.commands.get("aurora.deliver")!(sessionNode);
    expect(opened).toHaveLength(0);
  });

  it("com a opção ligada e sem o comando interno, entrega pela URI do Claude Code (E1)", async () => {
    const backend = new FakeStudioBackend();
    await connected(backend);
    host.claudeCommands = [];
    host.uriFallback = true;
    const opened: unknown[] = [];
    (vscodeMock.env as unknown as { openExternal: (uri: unknown) => Promise<boolean> }).openExternal = async (uri) => {
      opened.push(uri);
      return true;
    };
    await host.commands.get("aurora.deliver")!(sessionNode);
    expect(opened).toEqual([
      { scheme: "vscode", authority: "anthropic.claude-code", path: "/open", query: `prompt=${encodeURIComponent(PROMPT)}` },
    ]);
    expect(host.panels).toHaveLength(0);
    expect(host.lines.join("\n")).not.toContain("SENTINELA");
  });
});
