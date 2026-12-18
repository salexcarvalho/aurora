// Fluxo de entrega (T2.2): prévia -> modal na IDE -> entrega (D-04, D-05).
// Regras: nada é entregue sem o clique humano no modal; `confirmed: true` só é enviado depois dele; nada é enviado ao
// Claude Code (só pré-preenche); o texto recebido do backend vai direto ao mecanismo de entrega e nunca ao log.
import type { ConfirmModel } from "./confirm";
import { buildConfirmation } from "./confirm";
import type { DeliveryResult } from "./deliver";
import type { SafeLogger } from "./log";
import { inferProject, isCorp, orderedProjects } from "./projects";
import { describeError, errorCode } from "./status";
import type { LaunchOptions, LaunchPreviewRequest, LaunchProject, StudioApi, UsCandidate } from "./studioApi";

export type StudioApiPort = Pick<StudioApi, "launchOptions" | "preview" | "deliver">;

export interface FlowUi {
  isTrusted(): boolean;
  folderNames(): readonly string[];
  pickProject(projects: readonly LaunchProject[]): Promise<string | undefined>;
  askUsId(candidates: readonly UsCandidate[]): Promise<number | undefined>;
  confirm(model: ConfirmModel): Promise<boolean>;
  progress<T>(title: string, task: () => Promise<T>): Promise<T>;
  notify(kind: "info" | "warning" | "error", message: string): void;
}

export interface FlowDeps {
  readonly api: StudioApiPort;
  readonly ui: FlowUi;
  readonly deliver: (text: string) => Promise<DeliveryResult>;
  readonly showText: (text: string) => void;
  readonly log: SafeLogger;
  readonly onDelivered: () => void;
}

export type FlowOutcome =
  | { readonly status: "delivered"; readonly mechanism: DeliveryResult["mechanism"] }
  | { readonly status: "cancelled" }
  | { readonly status: "blocked" }
  | { readonly status: "failed" };

export const MSG_UNTRUSTED = "Aurora: a entrega fica desabilitada em workspace não confiável.";
export const MSG_EXECUTION_OFF =
  "Aurora: a execução está desligada no backend (AURORA_SESSION_EXECUTION_ENABLED). O prompt aprovado continua disponível.";
const MSG_DELIVERED = "Aurora: prompt entregue no Claude Code desta janela, pré-preenchido. Nada foi enviado: revise e aperte Enter.";
const MSG_DELIVERED_URI =
  "Aurora: prompt entregue ao Claude Code pela URI. Ela vai à janela em primeiro plano; confira se foi esta. Nada foi enviado: revise e aperte Enter.";
const MSG_SHOWN = "Aurora: não consegui entregar no Claude Code; o texto está no painel da extensão.";
const PROGRESS_PREPARE = "Aurora: preparando a entrega";
const PROGRESS_DELIVER = "Aurora: entregando";

async function chooseProject(options: LaunchOptions, ui: FlowUi): Promise<LaunchProject | undefined> {
  const inferred = inferProject(ui.folderNames(), options.projects);
  if (inferred) {
    return inferred;
  }
  const choices = orderedProjects(options);
  const id = await ui.pickProject(choices);
  return choices.find((project) => project.id === id);
}

async function buildRequest(options: LaunchOptions, ui: FlowUi): Promise<LaunchPreviewRequest | undefined> {
  const project = await chooseProject(options, ui);
  if (!project) {
    return undefined;
  }
  if (!isCorp(project)) {
    return { projectId: project.id, useSpeckit: options.useSpeckit, usId: null };
  }
  // Projeto Corp: a prévia exige o ID da US (o texto entregue é a entrada da esteira) e não há worktree.
  const usId = await ui.askUsId(options.usCandidates);
  return usId === undefined ? undefined : { projectId: project.id, useSpeckit: false, usId };
}

function present(result: DeliveryResult, text: string, deps: FlowDeps): void {
  if (result.mechanism === "command") {
    deps.ui.notify("info", MSG_DELIVERED);
  } else if (result.mechanism === "uri") {
    deps.ui.notify("warning", MSG_DELIVERED_URI);
  } else {
    deps.ui.notify("warning", MSG_SHOWN);
    deps.showText(text);
  }
}

/** Falha inesperada nas portas da IDE não pode perder o texto já liberado pelo backend: cai no painel. */
async function safeDeliver(text: string, deps: FlowDeps): Promise<DeliveryResult> {
  try {
    return await deps.deliver(text);
  } catch {
    return { mechanism: "show_text", reason: "command_failed" };
  }
}

async function confirmAndDeliver(sessionId: string, request: LaunchPreviewRequest, deps: FlowDeps): Promise<FlowOutcome> {
  const { api, ui, log } = deps;
  const preview = await ui.progress(PROGRESS_PREPARE, () => api.preview(sessionId, request));
  log.info("studio.deliver.previewed", { chars: preview.promptLen });
  if (!preview.executionEnabled) {
    ui.notify("warning", MSG_EXECUTION_OFF);
    return { status: "blocked" };
  }
  if (!(await ui.confirm(buildConfirmation(preview)))) {
    log.info("studio.deliver.cancelled");
    return { status: "cancelled" };
  }
  const delivery = await ui.progress(PROGRESS_DELIVER, () => api.deliver(sessionId, preview.launchHash));
  const result = await safeDeliver(delivery.launchText, deps);
  log.info("studio.deliver.done", { mechanism: result.mechanism, reason: result.reason, chars: preview.promptLen, reused: delivery.reused });
  present(result, delivery.launchText, deps);
  deps.onDelivered();
  return { status: "delivered", mechanism: result.mechanism };
}

async function prepare(sessionId: string, deps: FlowDeps): Promise<FlowOutcome | LaunchPreviewRequest> {
  const options = await deps.ui.progress(PROGRESS_PREPARE, () => deps.api.launchOptions(sessionId));
  if (!options.executionEnabled) {
    deps.ui.notify("warning", MSG_EXECUTION_OFF);
    return { status: "blocked" };
  }
  return (await buildRequest(options, deps.ui)) ?? { status: "cancelled" };
}

function isOutcome(value: FlowOutcome | LaunchPreviewRequest): value is FlowOutcome {
  return "status" in value;
}

export async function runDelivery(sessionId: string, deps: FlowDeps): Promise<FlowOutcome> {
  if (!deps.ui.isTrusted()) {
    deps.ui.notify("warning", MSG_UNTRUSTED);
    return { status: "blocked" };
  }
  try {
    const step = await prepare(sessionId, deps);
    return isOutcome(step) ? step : await confirmAndDeliver(sessionId, step, deps);
  } catch (error) {
    deps.log.info("studio.deliver.error", { code: errorCode(error) });
    deps.ui.notify("error", `Aurora: ${describeError(error)}`);
    return { status: "failed" };
  }
}
