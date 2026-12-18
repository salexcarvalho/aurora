import type {
  AuroraContextKind,
  AuroraDecisionStatus,
  AuroraSensitiveAction,
  AuroraSessionStatus,
  AuroraTaskRisk,
  AuroraTaskStatus,
} from "../../types/aurora";

/** Permissão exigida pelo backend para qualquer ação de escrita nas sessões. */
export const PERM_MANAGE = "squads.manage";

export const BADGE = "rounded-full border px-2.5 py-0.5 text-xs font-medium";
export const BUTTON =
  "inline-flex items-center gap-1.5 rounded-md border border-slate-700 px-2.5 py-1 text-xs text-slate-200 hover:border-cyan-400 focus-visible:outline focus-visible:outline-2 focus-visible:outline-cyan-400 disabled:cursor-not-allowed disabled:opacity-50";
export const FIELD =
  "w-full rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-sm text-slate-100 placeholder:text-slate-500 focus-visible:outline focus-visible:outline-2 focus-visible:outline-cyan-400";
export const FIELD_LABEL = "mb-1 block text-xs text-slate-400";
export const SUBTLE = "text-xs text-slate-500";

const NEUTRAL = "border-slate-600 bg-slate-800/60 text-slate-200";
const INFO = "border-sky-500/40 bg-sky-500/10 text-sky-200";
const WARN = "border-amber-500/40 bg-amber-500/10 text-amber-200";
const OK = "border-emerald-500/40 bg-emerald-500/10 text-emerald-200";
const BAD = "border-rose-500/40 bg-rose-500/10 text-rose-200";

interface Meta {
  label: string;
  className: string;
}

export const SESSION_STATUS_META: Record<AuroraSessionStatus, Meta> = {
  active: { label: "Ativa", className: OK },
  paused: { label: "Pausada", className: WARN },
  closed: { label: "Encerrada", className: NEUTRAL },
};

/** Ordem de exibição dos grupos de tarefas: o que pede ação humana primeiro. */
export const TASK_STATUS_ORDER: AuroraTaskStatus[] = [
  "pending_approval",
  "ready",
  "in_progress",
  "handed_off",
  "blocked",
  "failed",
  "done",
];

export const TASK_STATUS_META: Record<AuroraTaskStatus, Meta> = {
  pending_approval: { label: "Aguardando aprovação", className: WARN },
  ready: { label: "Pronta", className: INFO },
  in_progress: { label: "Em andamento", className: INFO },
  handed_off: { label: "Entregue (handoff)", className: NEUTRAL },
  blocked: { label: "Bloqueada", className: BAD },
  failed: { label: "Falhou", className: BAD },
  done: { label: "Concluída", className: OK },
};

export const RISK_LABEL: Record<AuroraTaskRisk, string> = {
  low: "Risco baixo",
  medium: "Risco médio",
  high: "Risco alto",
};

export const CONTEXT_KIND_LABEL: Record<AuroraContextKind, string> = {
  goal: "Objetivo",
  fact: "Fato",
  constraint: "Restrição",
  note: "Nota",
};

export const DECISION_STATUS_LABEL: Record<AuroraDecisionStatus, string> = {
  proposed: "Proposta",
  accepted: "Aceita",
  rejected: "Rejeitada",
  superseded: "Substituída",
};

export const SENSITIVE_ACTIONS: AuroraSensitiveAction[] = [
  "push",
  "merge",
  "deploy",
  "delete",
  "open_pr",
  "external",
];

/** Link de artefato só vira âncora para http(s); qualquer outro esquema fica como texto. */
export function isWebUrl(value: string): boolean {
  try {
    const { protocol } = new URL(value);
    return protocol === "https:" || protocol === "http:";
  } catch {
    return false;
  }
}

export function errorText(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

const HTTP_FORBIDDEN = 403;
const HTTP_CONFLICT = 409;

const POLICY_CODE_TEXT: Record<string, string> = {
  execution_disabled:
    "A execução está desligada neste ambiente (AURORA_SESSION_EXECUTION_ENABLED).",
  approval_required: "A execução exige aprovação humana. Aprove a execução antes de executar.",
  approval_not_configured: "A aprovação de execução não está configurada no servidor.",
  task_not_approved: "A tarefa tem ação sensível e ainda aguarda sua aprovação.",
  task_not_dispatched: "Despache a tarefa antes de executar.",
  already_executed: "A tarefa já tem uma execução ativa ou concluída.",
  project_not_executable: "A sessão precisa de um projeto do catálogo com path e branch base.",
  project_restricted: "O projeto é restrito: a execução automática é proibida.",
  policy_denied: "A política de segurança recusou a execução.",
};

/** Texto de erro de ação sobre tarefa: traduz códigos de política e destaca 403 (recusa) e 409 (estado). */
export function actionErrorText(error: unknown, fallback: string): string {
  const { status, code } = error as { status?: number; code?: string | null };
  const known = code ? POLICY_CODE_TEXT[code] : undefined;
  if (known) return known;
  const message = errorText(error, fallback);
  if (status === HTTP_FORBIDDEN) return `Ação recusada (403): ${message}`;
  if (status === HTTP_CONFLICT) return `Conflito de estado (409): ${message}`;
  return message;
}

/** Rótulos dos tipos de evento da timeline; tipo desconhecido aparece como veio do backend. */
export const EVENT_TYPE_LABEL: Record<string, string> = {
  "session.created": "Sessão criada",
  "session.status_changed": "Status da sessão alterado",
  "session.resumed": "Sessão retomada",
  "context.added": "Contexto adicionado",
  "context.deactivated": "Contexto desativado",
  "decision.added": "Decisão registrada",
  "task.created": "Tarefa criada",
  "task.approved": "Tarefa aprovada",
  "task.rejected": "Tarefa rejeitada",
  "task.dispatched": "Pacote despachado (registrado)",
  "task.handed_off": "Handoff registrado",
  "task.completed": "Tarefa encerrada",
  "artifact.added": "Artefato registrado",
  "task.execute_approval_issued": "Aprovação de execução emitida",
  "task.executed": "Execução enviada ao Orca",
  "task.execute_denied": "Execução recusada",
  "task.run_updated": "Run do Orca atualizado",
};

export function eventLabel(type: string): string {
  return EVENT_TYPE_LABEL[type] ?? type;
}
