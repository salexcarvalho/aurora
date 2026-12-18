import type {
  StudioFailureKind,
  StudioFinding,
  StudioFindingGroups,
  StudioRawFinding,
  StudioRoundDetail,
  StudioRoundStatus,
} from "../../types/estudio";

export const PROMPT_LIMIT = 7000;
export const INPUT_LIMIT = 4000;
export const ROUND_LIMIT = 8;
const MS_PER_SECOND = 1000;

export type ReviewerStatus = "running" | "done" | "failed";

export interface ReviewerProgress {
  role: string;
  status: ReviewerStatus;
  durationMs: number | null;
  kind: string | null;
}

export interface RoundProgress {
  roundId: string;
  roundNo: number;
  status: StudioRoundStatus;
  reviewers: ReviewerProgress[];
  consolidating: boolean;
  promptHash: string | null;
  durationMs: number | null;
  failureKind: StudioFailureKind | null;
  /**
   * Texto parcial do prompt que o Opus está escrevendo (v3, SSE `studio.partial_text`). Só em memória e só enquanto a
   * rodada roda; o texto oficial é o do `GET` da rodada concluída.
   */
  partialText: string | null;
  partialSeq: number;
}

export interface StudioProgress {
  rounds: RoundProgress[];
  approvedHash: string | null;
  lastEventId: number;
}

export interface StudioEvent {
  /** Nome SSE, ex.: `studio.reviewer_finished`. */
  name: string;
  /** Id incremental (`Last-Event-ID`), quando o servidor envia. */
  id: number | null;
  data: Record<string, unknown>;
}

export const EMPTY_PROGRESS: StudioProgress = { rounds: [], approvedHash: null, lastEventId: 0 };

const EVENT_PREFIX = "studio.";
export const PARTIAL_EVENT = "studio.partial_text";
const FAILURE_KINDS: readonly string[] = ["quota", "auth", "timeout", "invalid_output", "error"];

function newRound(roundId: string, roundNo: number): RoundProgress {
  return {
    roundId,
    roundNo,
    status: "running",
    reviewers: [],
    consolidating: false,
    promptHash: null,
    durationMs: null,
    failureKind: null,
    partialText: null,
    partialSeq: 0,
  };
}

/** Garante a rodada no estado (placeholder logo após o POST ou em evento fora de ordem). */
export function ensureRound(
  progress: StudioProgress,
  roundId: string,
  roundNo?: number
): StudioProgress {
  if (progress.rounds.some((round) => round.roundId === roundId)) return progress;
  const next = roundNo ?? progress.rounds.length + 1;
  return { ...progress, rounds: [...progress.rounds, newRound(roundId, next)] };
}

function patchRound(
  progress: StudioProgress,
  roundId: string,
  patch: (round: RoundProgress) => RoundProgress
): StudioProgress {
  const ensured = ensureRound(progress, roundId);
  return {
    ...ensured,
    rounds: ensured.rounds.map((round) => (round.roundId === roundId ? patch(round) : round)),
  };
}

function upsertReviewer(round: RoundProgress, reviewer: ReviewerProgress): RoundProgress {
  const exists = round.reviewers.some((item) => item.role === reviewer.role);
  const reviewers = exists
    ? round.reviewers.map((item) => (item.role === reviewer.role ? reviewer : item))
    : [...round.reviewers, reviewer];
  return { ...round, reviewers };
}

const asString = (value: unknown): string | null =>
  typeof value === "string" && value !== "" ? value : null;
const asNumber = (value: unknown): number | null =>
  typeof value === "number" && Number.isFinite(value) ? value : null;

function failureKind(value: unknown): StudioFailureKind {
  return typeof value === "string" && FAILURE_KINDS.includes(value)
    ? (value as StudioFailureKind)
    : "error";
}

function reviewerFinished(round: RoundProgress, data: Record<string, unknown>): RoundProgress {
  const role = asString(data.role);
  if (!role) return round;
  const ok = data.ok !== false;
  return upsertReviewer(round, {
    role,
    status: ok ? "done" : "failed",
    durationMs: asNumber(data.duration_ms),
    kind: ok ? null : asString(data.kind),
  });
}

function closeRound(
  round: RoundProgress,
  status: StudioRoundStatus,
  kind: StudioFailureKind | null
): RoundProgress {
  return {
    ...round,
    status,
    consolidating: false,
    failureKind: kind,
    partialText: null,
    partialSeq: 0,
  };
}

type Handler = (
  progress: StudioProgress,
  roundId: string,
  data: Record<string, unknown>
) => StudioProgress;

const HANDLERS: Record<string, Handler> = {
  round_started: (progress, roundId, data) => {
    const ensured = ensureRound(progress, roundId, asNumber(data.round_no) ?? undefined);
    return patchRound(ensured, roundId, (round) => ({
      ...round,
      roundNo: asNumber(data.round_no) ?? round.roundNo,
      status: "running",
    }));
  },
  reviewer_started: (progress, roundId, data) =>
    patchRound(progress, roundId, (round) => {
      const role = asString(data.role);
      const known = round.reviewers.find((item) => item.role === role);
      if (!role || (known && known.status !== "running")) return round;
      return upsertReviewer(round, { role, status: "running", durationMs: null, kind: null });
    }),
  reviewer_finished: (progress, roundId, data) =>
    patchRound(progress, roundId, (round) => reviewerFinished(round, data)),
  consolidation_started: (progress, roundId) =>
    patchRound(progress, roundId, (round) => ({ ...round, consolidating: true })),
  round_completed: (progress, roundId, data) =>
    patchRound(progress, roundId, (round) => ({
      ...closeRound(round, "completed", null),
      promptHash: asString(data.prompt_hash) ?? round.promptHash,
      durationMs: asNumber(data.duration_ms) ?? round.durationMs,
    })),
  round_failed: (progress, roundId, data) =>
    patchRound(progress, roundId, (round) => closeRound(round, "failed", failureKind(data.kind))),
  round_cancelled: (progress, roundId) =>
    patchRound(progress, roundId, (round) => closeRound(round, "cancelled", null)),
};

/**
 * Texto parcial (v3): efêmero, sem `id` (o parser SSE repete o id anterior, por isso o evento é tratado antes do
 * filtro de replay) e nunca avança `lastEventId`. Só vale para rodada em andamento e com `seq` mais novo.
 */
function applyPartialText(progress: StudioProgress, event: StudioEvent): StudioProgress {
  const roundId = asString(event.data.round_id);
  const seq = asNumber(event.data.seq);
  const text = typeof event.data.text === "string" ? event.data.text : null;
  if (!roundId || seq === null || text === null) return progress;
  const known = progress.rounds.find((round) => round.roundId === roundId);
  if (known?.status !== "running" || seq <= known.partialSeq) return progress;
  return patchRound(progress, roundId, (round) => ({
    ...round,
    partialText: text,
    partialSeq: seq,
  }));
}

/**
 * Aplica um evento SSE ao estado. Puro e idempotente: eventos com id já visto
 * (replay após reconectar) são ignorados.
 */
export function applyStudioEvent(progress: StudioProgress, event: StudioEvent): StudioProgress {
  if (event.name === PARTIAL_EVENT) return applyPartialText(progress, event);
  if (event.id !== null && event.id <= progress.lastEventId) return progress;
  const lastEventId = event.id ?? progress.lastEventId;
  const name = event.name.startsWith(EVENT_PREFIX)
    ? event.name.slice(EVENT_PREFIX.length)
    : event.name;

  if (name === "prompt_approved") {
    return { ...progress, lastEventId, approvedHash: asString(event.data.prompt_hash) };
  }
  const roundId = asString(event.data.round_id);
  const handler = HANDLERS[name];
  if (!handler || !roundId) return { ...progress, lastEventId };
  return { ...handler(progress, roundId, event.data), lastEventId };
}

/** Marca a rodada como cancelada localmente (o evento do servidor confirma depois). */
export function markRoundCancelled(progress: StudioProgress, roundId: string): StudioProgress {
  return patchRound(progress, roundId, (round) => closeRound(round, "cancelled", null));
}

export function latestRound(progress: StudioProgress): RoundProgress | null {
  return progress.rounds[progress.rounds.length - 1] ?? null;
}

export function latestCompletedRound(progress: StudioProgress): RoundProgress | null {
  return [...progress.rounds].reverse().find((round) => round.status === "completed") ?? null;
}

const ANALYST_LABEL = "analista de requisitos";

const ROLE_LABELS: Record<string, string> = {
  analista: ANALYST_LABEL,
  analista_requisitos: ANALYST_LABEL,
  requisitos: ANALYST_LABEL,
  arquiteto: "arquiteto",
  qa: "QA",
};

/** Rótulo fixo em pt-BR do revisor (a spec manda montar o texto no frontend). */
export function roleLabel(role: string): string {
  const key = role.trim().toLowerCase().replace(/ /g, "_");
  return ROLE_LABELS[key] ?? role.replace(/_/g, " ");
}

export function formatSeconds(durationMs: number): string {
  return `${Math.max(1, Math.round(durationMs / MS_PER_SECOND))} s`;
}

export function reviewerLine(reviewer: ReviewerProgress): string {
  const label = roleLabel(reviewer.role);
  if (reviewer.status === "running") return `${label} revisando...`;
  if (reviewer.status === "failed") return `${label} indisponível`;
  return reviewer.durationMs === null
    ? `${label} concluído`
    : `${label} concluído em ${formatSeconds(reviewer.durationMs)}`;
}

const FAILURE_TEXT: Record<StudioFailureKind, string> = {
  quota: "A cota da assinatura Claude acabou. Tente de novo mais tarde.",
  auth: "A assinatura Claude não está autenticada no servidor.",
  timeout: "A rodada passou de 4 minutos e foi interrompida.",
  invalid_output: "A resposta do modelo veio fora do formato esperado.",
  error: "A rodada falhou por um erro interno.",
};

export function failureText(kind: StudioFailureKind | null): string {
  return FAILURE_TEXT[kind ?? "error"];
}

const TEXT_KEYS = ["text", "description", "item", "message", "title", "question", "content"];
const ROLE_KEYS = ["role", "source", "origin", "reviewer"];
const RULE_KEYS = ["rubric_rule", "rule", "rubric", "rubric_note"];

function firstString(source: Record<string, unknown>, keys: string[]): string | null {
  for (const key of keys) {
    const value = asString(source[key]);
    if (value) return value;
  }
  return null;
}

export function normalizeFinding(raw: StudioRawFinding): StudioFinding | null {
  if (typeof raw === "string")
    return raw.trim() ? { text: raw.trim(), role: null, rule: null } : null;
  if (raw === null || typeof raw !== "object") return null;
  const text = firstString(raw, TEXT_KEYS);
  if (!text) return null;
  const role = firstString(raw, ROLE_KEYS);
  return { text, role: role ? roleLabel(role) : null, rule: firstString(raw, RULE_KEYS) };
}

function normalizeList(list: StudioRawFinding[] | undefined | null): StudioFinding[] {
  return (list ?? []).map(normalizeFinding).filter((item): item is StudioFinding => item !== null);
}

export function findingGroups(round: StudioRoundDetail): StudioFindingGroups {
  return {
    gaps: normalizeList(round.findings?.gaps),
    risks: normalizeList(round.findings?.risks),
    openQuestions: normalizeList(round.findings?.open_questions),
    assumptions: normalizeList(round.assumptions),
  };
}

export function parseStudioEvent(message: {
  event: string;
  id: string | null;
  data: string;
}): StudioEvent | null {
  try {
    const parsed: unknown = JSON.parse(message.data);
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) return null;
    const id = message.id === null ? Number.NaN : Number.parseInt(message.id, 10);
    return {
      name: message.event,
      id: Number.isFinite(id) ? id : null,
      data: parsed as Record<string, unknown>,
    };
  } catch {
    return null;
  }
}

const MSG_EMPTY_PROMPT = "O prompt está vazio.";
const MSG_TOO_LONG = `O prompt passa de ${PROMPT_LIMIT} caracteres. Encurte o texto.`;

/** Validação local antes de aprovar/ajustar (o backend valida de novo). */
export function promptProblem(text: string): string | null {
  if (text.trim() === "") return MSG_EMPTY_PROMPT;
  return text.length > PROMPT_LIMIT ? MSG_TOO_LONG : null;
}

export function lengthProblem(text: string): string | null {
  return text.length > PROMPT_LIMIT ? MSG_TOO_LONG : null;
}

export type RetryPlan = "restart" | "revise" | "reset" | "redraft";

export interface RetryContext {
  roundCount: number;
  hasView: boolean;
  hasStart: boolean;
  hasRevision: boolean;
}

/**
 * O que "Tentar de novo" faz: recomeça a sessão se a rodada 1 falhou, repete o
 * último pedido de ajuste, ou abre nova rodada a partir do texto atual.
 */
export function planRetry(context: RetryContext): RetryPlan {
  const failedFirst = context.roundCount === 1 && !context.hasView;
  if (failedFirst && context.hasStart) return "restart";
  if (context.hasRevision) return "revise";
  return failedFirst ? "reset" : "redraft";
}
