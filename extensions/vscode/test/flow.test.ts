import { describe, expect, it } from "vitest";
import type { ConfirmModel } from "../src/confirm";
import type { DeliveryResult } from "../src/deliver";
import { MSG_EXECUTION_OFF, MSG_UNTRUSTED, runDelivery, type FlowDeps, type FlowUi, type StudioApiPort } from "../src/flow";
import { SafeLogger } from "../src/log";
import {
  parseDelivery,
  parseOptions,
  parsePreview,
  StudioApiError,
  type LaunchPreviewRequest,
  type LaunchProject,
  type UsCandidate,
} from "../src/studioApi";
import { deliveryBody, optionsBody, previewBody, project, PROMPT, SESSION_ID } from "./studioFixtures";

interface Rig {
  readonly deps: FlowDeps;
  readonly order: string[];
  readonly notes: Array<{ kind: string; message: string }>;
  readonly logs: string[];
  readonly requests: LaunchPreviewRequest[];
  readonly shown: string[];
  readonly confirms: ConfirmModel[];
  delivered: string[];
  refreshed: number;
}

interface Script {
  options?: Record<string, unknown>;
  preview?: Record<string, unknown>;
  delivery?: Record<string, unknown>;
  trusted?: boolean;
  folders?: string[];
  confirm?: boolean;
  pickedProject?: string | null;
  usId?: number | null;
  result?: DeliveryResult;
  deliverThrows?: boolean;
  failAt?: "options" | "preview" | "deliver";
  error?: StudioApiError;
}

function rig(script: Script = {}): Rig {
  const state: Rig = { order: [], notes: [], logs: [], requests: [], shown: [], confirms: [], delivered: [], refreshed: 0, deps: undefined as never };
  const fail = (at: Script["failAt"]) => {
    if (script.failAt === at) {
      throw script.error ?? new StudioApiError("approval_required", 403);
    }
  };
  const api: StudioApiPort = {
    async launchOptions() {
      state.order.push("options");
      fail("options");
      return parseOptions(script.options ?? optionsBody());
    },
    async preview(_id, request) {
      state.order.push("preview");
      state.requests.push(request);
      fail("preview");
      return parsePreview(script.preview ?? previewBody());
    },
    async deliver(_id, hash) {
      state.order.push(`deliver:${hash.slice(0, 4)}`);
      fail("deliver");
      return parseDelivery(script.delivery ?? deliveryBody());
    },
  };
  const ui: FlowUi = {
    isTrusted: () => script.trusted ?? true,
    folderNames: () => script.folders ?? [],
    async pickProject(projects: readonly LaunchProject[]) {
      state.order.push("pickProject");
      return script.pickedProject === null ? undefined : (script.pickedProject ?? projects[0]?.id);
    },
    async askUsId(_candidates: readonly UsCandidate[]) {
      state.order.push("askUsId");
      return script.usId === null ? undefined : (script.usId ?? 2048);
    },
    async confirm(model) {
      state.order.push("confirm");
      state.confirms.push(model);
      return script.confirm ?? true;
    },
    progress: (_title, task) => task(),
    notify: (kind, message) => state.notes.push({ kind, message }),
  };
  const deps: FlowDeps = {
    api,
    ui,
    deliver: async (text) => {
      state.order.push("ide");
      state.delivered.push(text);
      if (script.deliverThrows) {
        throw new Error("boom");
      }
      return script.result ?? { mechanism: "command", reason: "none" };
    },
    showText: (text) => state.shown.push(text),
    log: new SafeLogger({ appendLine: (line) => state.logs.push(line) }),
    onDelivered: () => {
      state.refreshed += 1;
    },
  };
  return Object.assign(state, { deps });
}

const corpOptions = (over: Record<string, unknown> = {}) =>
  optionsBody({ projects: [project({ id: "corp", name: "Portal", group: "corp", restricted: true })], us_candidates: [{ id: 2048, title: "x" }], ...over });

describe("runDelivery: fluxo feliz (US-3, AC3)", () => {
  it("prévia -> modal -> entrega, nessa ordem, e a entrega só depois do clique", async () => {
    const r = rig();
    const outcome = await runDelivery(SESSION_ID, r.deps);
    expect(outcome).toEqual({ status: "delivered", mechanism: "command" });
    expect(r.order).toEqual(["options", "pickProject", "preview", "confirm", "deliver:abcd", "ide"]);
    expect(r.delivered).toEqual([PROMPT]);
    expect(r.refreshed).toBe(1);
    expect(r.notes).toEqual([{ kind: "info", message: expect.stringContaining("Nada foi enviado") }]);
    expect(r.requests).toEqual([{ projectId: "bussola", useSpeckit: false, usId: null }]);
  });

  it("o modal leva o resumo da prévia e nunca o texto do prompt", async () => {
    const r = rig();
    await runDelivery(SESSION_ID, r.deps);
    expect(r.confirms).toHaveLength(1);
    expect(r.confirms[0]!.detail).toContain("Projeto: Bússola");
    expect(JSON.stringify(r.confirms)).not.toContain("SENTINELA");
  });

  it("cancelar no modal não chama a entrega nem o Claude Code", async () => {
    const r = rig({ confirm: false });
    expect(await runDelivery(SESSION_ID, r.deps)).toEqual({ status: "cancelled" });
    expect(r.order).toEqual(["options", "pickProject", "preview", "confirm"]);
    expect(r.delivered).toEqual([]);
    expect(r.refreshed).toBe(0);
  });

  it("pasta aberta que casa com o catálogo dispensa a pergunta do projeto", async () => {
    const r = rig({ folders: ["bussola"] });
    await runDelivery(SESSION_ID, r.deps);
    expect(r.order).not.toContain("pickProject");
  });

  it("Spec Kit marcado na sessão segue para a prévia (fora do Corp)", async () => {
    const r = rig({ options: optionsBody({ use_speckit: true }) });
    await runDelivery(SESSION_ID, r.deps);
    expect(r.requests[0]!.useSpeckit).toBe(true);
  });

  it("cancelar a escolha do projeto encerra sem prévia", async () => {
    const r = rig({ pickedProject: null });
    expect(await runDelivery(SESSION_ID, r.deps)).toEqual({ status: "cancelled" });
    expect(r.order).toEqual(["options", "pickProject"]);
  });
});

describe("runDelivery: Corp (US-4, AC5)", () => {
  it("pergunta o ID da US e pede a prévia com ele, sem Spec Kit", async () => {
    const r = rig({ options: corpOptions({ use_speckit: true }), preview: previewBody({ command: "/corp-work-item 2048" }) });
    await runDelivery(SESSION_ID, r.deps);
    expect(r.order.slice(0, 4)).toEqual(["options", "pickProject", "askUsId", "preview"]);
    expect(r.requests).toEqual([{ projectId: "corp", useSpeckit: false, usId: 2048 }]);
    expect(r.confirms[0]!.detail).toContain("Comando inicial: /corp-work-item 2048");
  });

  it("sem ID da US (cancelado) não há prévia nem entrega", async () => {
    const r = rig({ options: corpOptions(), usId: null });
    expect(await runDelivery(SESSION_ID, r.deps)).toEqual({ status: "cancelled" });
    expect(r.order).toEqual(["options", "pickProject", "askUsId"]);
  });
});

describe("runDelivery: bloqueios", () => {
  it("workspace não confiável bloqueia antes de qualquer chamada (AC9)", async () => {
    const r = rig({ trusted: false });
    expect(await runDelivery(SESSION_ID, r.deps)).toEqual({ status: "blocked" });
    expect(r.order).toEqual([]);
    expect(r.notes).toEqual([{ kind: "warning", message: MSG_UNTRUSTED }]);
  });

  it("execução desligada nas opções ou na prévia bloqueia sem modal", async () => {
    const early = rig({ options: optionsBody({ execution_enabled: false }) });
    expect(await runDelivery(SESSION_ID, early.deps)).toEqual({ status: "blocked" });
    expect(early.order).toEqual(["options"]);
    expect(early.notes[0]!.message).toBe(MSG_EXECUTION_OFF);
    const late = rig({ preview: previewBody({ execution_enabled: false }) });
    expect(await runDelivery(SESSION_ID, late.deps)).toEqual({ status: "blocked" });
    expect(late.order).not.toContain("confirm");
  });
});

describe("runDelivery: erros herdados viram mensagem em pt-BR sem conteúdo (US-8)", () => {
  it.each([
    ["options", "not_approved", "prompt aprovado"],
    ["preview", "project_restricted", "restrito"],
    ["preview", "prompt_too_long", "7000"],
    ["deliver", "approval_required", "confirmação humana"],
    ["deliver", "execution_disabled", "desligada"],
    ["deliver", "host_unavailable", "host agent"],
    ["deliver", "launch_stale", "mudou"],
    ["preview", "incompatible_backend", "versão incompatível"],
    ["deliver", "incompatible_backend", "versão incompatível"],
  ] as const)("%s: %s", async (failAt, code, expected) => {
    const r = rig({ failAt, error: new StudioApiError(code, 403) });
    expect(await runDelivery(SESSION_ID, r.deps)).toEqual({ status: "failed" });
    expect(r.notes).toHaveLength(1);
    expect(r.notes[0]!.kind).toBe("error");
    expect(r.notes[0]!.message).toContain(expected);
    expect(r.delivered).toEqual([]);
    expect(r.logs.join("\n")).toContain(`studio.deliver.error code=${code}`);
  });

  it("erro desconhecido do backend mostra só o código seguro", async () => {
    const r = rig({ failAt: "deliver", error: new StudioApiError("novo_codigo", 409) });
    await runDelivery(SESSION_ID, r.deps);
    expect(r.notes[0]!.message).toBe("Aurora: O backend recusou o pedido (novo_codigo).");
  });

  it("código que coincide com propriedade de Object não vira função", async () => {
    const r = rig({ failAt: "deliver", error: new StudioApiError("constructor", 409) });
    await runDelivery(SESSION_ID, r.deps);
    expect(r.notes[0]!.message).toContain("constructor");
  });
});

describe("runDelivery: fallbacks de entrega (AC4)", () => {
  it("sem Claude Code: avisa e mostra o texto no painel", async () => {
    const r = rig({ result: { mechanism: "show_text", reason: "claude_missing" } });
    expect(await runDelivery(SESSION_ID, r.deps)).toEqual({ status: "delivered", mechanism: "show_text" });
    expect(r.shown).toEqual([PROMPT]);
    expect(r.notes[0]!.kind).toBe("warning");
    expect(r.notes.map((note) => note.message).join("\n")).not.toContain("SENTINELA");
  });

  it("entrega por URI avisa que foi para a janela em primeiro plano", async () => {
    const r = rig({ result: { mechanism: "uri", reason: "command_failed" } });
    await runDelivery(SESSION_ID, r.deps);
    expect(r.notes[0]!.message).toContain("primeiro plano");
    expect(r.shown).toEqual([]);
  });

  it("falha inesperada nas portas da IDE não perde o texto: cai no painel", async () => {
    const r = rig({ deliverThrows: true });
    expect(await runDelivery(SESSION_ID, r.deps)).toEqual({ status: "delivered", mechanism: "show_text" });
    expect(r.shown).toEqual([PROMPT]);
  });
});

describe("runDelivery: log sem conteúdo (AC6)", () => {
  it("só ids curtos, tamanhos, mecanismo e códigos", async () => {
    const r = rig();
    await runDelivery(SESSION_ID, r.deps);
    const text = r.logs.join("\n");
    expect(text).toContain("studio.deliver.previewed chars=");
    expect(text).toContain("studio.deliver.done mechanism=command");
    for (const secret of ["SENTINELA", "Critérios", SESSION_ID, "abcdef0123456789"]) {
      expect(text).not.toContain(secret);
    }
  });
});
