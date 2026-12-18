import type { AuroraSessionDetail, AuroraSessionRun } from "../../types/aurora";
import type { StudioIde, StudioLaunchOptions, StudioLaunchProject } from "../../types/estudio";

const CORP_GROUP = "corp";
const VSCODE_FALLBACK = "VS Code indisponível para este projeto.";
const US_ID_PATTERN = /^\d{1,8}$/;
const US_ID_MAX = 99_999_999;

/** Escolhas do usuário; `null` = usar o padrão calculado a partir das opções do backend. */
export interface LaunchChoice {
  projectId: string | null;
  ide: StudioIde | null;
  speckit: boolean | null;
  /** Texto digitado do ID da US (Corp). */
  usText: string;
  /** "Informar depois": segue sem ID e a skill do plugin pergunta. */
  usLater: boolean;
  workspace: boolean | null;
  /** Worktree nova no VS Code (v3, só projeto pessoal); `null` = desligada. */
  worktree: boolean | null;
}

export const EMPTY_CHOICE: LaunchChoice = {
  projectId: null,
  ide: null,
  speckit: null,
  usText: "",
  usLater: false,
  workspace: null,
  worktree: null,
};

export interface LaunchSelection {
  projectId: string;
  project: StudioLaunchProject | null;
  ide: StudioIde | null;
  speckit: boolean;
  usText: string;
  usLater: boolean;
  /** ID numérico válido, ou `null` (vazio, "informar depois" ou inválido). */
  usId: number | null;
  /** Abrir o `.code-workspace` do projeto (se existir). Corp liga por padrão. */
  workspace: boolean;
  /** Criar worktree nova e abrir o VS Code nela (v3). No Orca é sempre o modo; em projeto restrito, nunca. */
  worktree: boolean;
}

/** ID da User Story do Azure: só dígitos (até 8), maior que zero; senão `null`. */
export function parseUsId(text: string): number | null {
  const value = text.trim();
  if (!US_ID_PATTERN.test(value)) return null;
  const parsed = Number(value);
  return parsed >= 1 && parsed <= US_ID_MAX ? parsed : null;
}

export function isCorp(project: StudioLaunchProject | null): boolean {
  return (project?.group ?? "").toLowerCase() === CORP_GROUP;
}

/** Projeto da sessão, senão o primeiro sugerido por alias; IDE pelo padrão do grupo (spec: US-6). */
export function resolveSelection(
  options: StudioLaunchOptions,
  choice: LaunchChoice
): LaunchSelection {
  const projectId =
    choice.projectId ?? options.project?.id ?? options.suggested_projects[0]?.id ?? "";
  const project = options.projects.find((item) => item.id === projectId) ?? null;
  const ide = choice.ide ?? project?.default_ide ?? null;
  const corp = isCorp(project);
  const speckit = !corp && (choice.speckit ?? options.use_speckit);
  const usId = corp ? parseUsId(choice.usText) : null;
  const workspace = choice.workspace ?? corp;
  const worktree =
    ide === "orca" || (ide === "vscode" && worktreeAllowed(project) && choice.worktree === true);
  const { usText, usLater } = choice;
  return { projectId, project, ide, speckit, usText, usLater, usId, workspace, worktree };
}

const WORKTREE_RESTRICTED =
  "Projeto restrito (R3): a Aurora não cria worktree; o VS Code só abre o projeto.";

/** Worktree nova no VS Code só vale em projeto pessoal (o backend e o host recusam o restrito). */
export function worktreeAllowed(project: StudioLaunchProject | null): boolean {
  return project !== null && !project.restricted && !isCorp(project);
}

/** Motivo de a worktree nova não estar disponível no VS Code; `null` se pode (ou se não há projeto). */
export function worktreeBlockReason(project: StudioLaunchProject | null): string | null {
  return project !== null && !worktreeAllowed(project) ? WORKTREE_RESTRICTED : null;
}

/** Motivo de a IDE escolhida não poder lançar (desabilita a opção); `null` se pode. */
export function ideBlockReason(
  options: StudioLaunchOptions,
  project: StudioLaunchProject | null,
  ide: StudioIde
): string | null {
  if (ide === "orca") {
    if (project === null) return null;
    return project.orca_available ? null : (project.orca_reason ?? "Orca indisponível.");
  }
  return options.ides.vscode.available ? null : (options.ides.vscode.reason ?? VSCODE_FALLBACK);
}

/** Por que a prévia ainda não pode ser pedida; `null` se tudo está escolhido e disponível. */
export function launchBlockReason(
  options: StudioLaunchOptions,
  selection: LaunchSelection
): string | null {
  if (!selection.project) return "Escolha o projeto.";
  if (!selection.ide) return "Escolha a IDE.";
  return ideBlockReason(options, selection.project, selection.ide) ?? usIdBlockReason(selection);
}

/** Corp no VS Code: informe o ID da US (numérico) ou marque "Informar depois". */
export function usIdBlockReason(selection: LaunchSelection): string | null {
  if (selection.ide !== "vscode" || !isCorp(selection.project) || selection.usLater)
    return null;
  if (selection.usText.trim() === "") {
    return "Informe o ID da US do Azure DevOps ou marque “Informar depois”.";
  }
  return selection.usId === null ? "ID da US inválido: use só números (1 a 99999999)." : null;
}

const ACTIVE_RUN_STATES = new Set(["dispatched", "running", "asking"]);

export function runIsActive(run: AuroraSessionRun | null): boolean {
  return run !== null && ACTIVE_RUN_STATES.has(run.state);
}

/** Run mais recente da tarefa lançada, a partir do detalhe da sessão. */
export function runOfTask(
  detail: AuroraSessionDetail | undefined,
  taskId: string
): AuroraSessionRun | null {
  const runs = (detail?.runs ?? []).filter((run) => run.session_task_id === taskId);
  return runs[runs.length - 1] ?? null;
}

/** Texto curto de onde o VS Code abriu (workspace detectado no host ou só a pasta). */
export function vscodeTargetLabel(target: string, workspace: string | null): string {
  if (target === "worktree") return "a worktree nova";
  return target === "workspace" && workspace ? `workspace ${workspace}` : "a pasta do projeto";
}

const RUN_LABELS: Record<string, string> = {
  dispatched: "despachado ao Orca",
  running: "em execução",
  asking: "aguardando sua resposta",
  done: "concluído",
  error: "falhou",
};

export function runStateLabel(state: string): string {
  return RUN_LABELS[state] ?? state;
}

/** Posições (base 1, fim inclusivo) para exibir ao usuário, sem eco do trecho. */
export function spanLabel(span: { start: number; end: number }): string {
  return `caracteres ${span.start + 1} a ${span.end}`;
}
