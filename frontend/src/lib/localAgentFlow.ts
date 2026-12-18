import {
  LocalAgentsApiError,
  LocalAgentsDisabledError,
  decideLocalPending,
  getLocalPending,
  resolveLocalAction,
  type LocalDecisionResponse,
  type LocalPending,
  type LocalResolveResponse,
} from "./localAgentsApi";
import { classifyVoiceCommand, isSpokenEcho } from "./voiceIntents";

/** Intents da UI que tentam primeiro o backend de agentes locais (AC13: fallback exato). */
const LOCAL_FIRST_KINDS: ReadonlySet<string> = new Set(["localAgent", "openApp", "readScreen"]);

/** Tool da Aurora que pode ter aberto uma pendência de aprovação. */
export const LOCAL_AGENT_TOOL_NAME = "agente_local";

const HTTP_NOT_FOUND = 404;
const HTTP_GONE = 410;

export const MSG_DECISION_FAILED =
  "Não consegui registrar sua decisão. Use os botões Aprovar ou Negar.";
export const MSG_PENDING_GONE = "Essa solicitação não está mais disponível.";
const MSG_NO_REPLY = "Não recebi retorno do agente local.";
const MSG_DENIED = "Cancelado. Nada foi executado.";
const MSG_EXPIRED = "A solicitação expirou. Nada foi executado.";
const MSG_EXECUTED = "Decisão registrada.";

export function triesLocalFirst(kind: string): boolean {
  return LOCAL_FIRST_KINDS.has(kind);
}

export type LocalResolveOutcome =
  | { status: "handled"; speech: string; pending: LocalPending | null }
  | { status: "fallback"; disabled: boolean };

function resolveSpeech(res: LocalResolveResponse): string {
  return res.speech || res.result?.speech || res.pending?.speech || MSG_NO_REPLY;
}

/**
 * Pergunta ao backend se ele trata a fala. Nunca lança: 503/erro/não tratado =
 * `fallback` (a UI segue o comportamento antigo); 503 também sinaliza `disabled`
 * para o chamador memorizar na sessão e não chamar de novo.
 */
export async function tryResolveLocal(
  text: string,
  resolver: (text: string) => Promise<LocalResolveResponse> = resolveLocalAction
): Promise<LocalResolveOutcome> {
  try {
    const res = await resolver(text);
    if (res.enabled === false) return { status: "fallback", disabled: true };
    if (!res.handled) return { status: "fallback", disabled: false };
    return { status: "handled", speech: resolveSpeech(res), pending: res.pending };
  } catch (error) {
    return { status: "fallback", disabled: error instanceof LocalAgentsDisabledError };
  }
}

export interface ApprovalOutcome {
  /** Pendência que continua aberta (state "pending") ou null. */
  pending: LocalPending | null;
  speech: string;
  state: LocalDecisionResponse["state"] | "error";
}

function decisionSpeech(res: LocalDecisionResponse): string {
  if (res.speech) return res.speech;
  if (res.result?.speech) return res.result.speech;
  if (res.state === "denied") return MSG_DENIED;
  if (res.state === "expired") return MSG_EXPIRED;
  return MSG_EXECUTED;
}

function failedDecision(error: unknown, pending: LocalPending): ApprovalOutcome {
  const gone =
    error instanceof LocalAgentsApiError &&
    (error.status === HTTP_NOT_FOUND || error.status === HTTP_GONE);
  if (gone) return { pending: null, speech: MSG_PENDING_GONE, state: "expired" };
  return { pending, speech: MSG_DECISION_FAILED, state: "error" };
}

/** Registra a decisão; nunca lança. Só mantém a pendência se o backend disse "pending". */
export async function decideApproval(
  pending: LocalPending,
  approve: boolean,
  spoken?: string | null,
  decider: typeof decideLocalPending = decideLocalPending
): Promise<ApprovalOutcome> {
  try {
    const res = await decider(pending.id, approve, spoken);
    const stillOpen = res.state === "pending";
    return {
      pending: stillOpen ? (res.pending ?? pending) : null,
      speech: decisionSpeech(res),
      state: res.state,
    };
  } catch (error) {
    return failedDecision(error, pending);
  }
}

export type PendingTurn =
  { kind: "ignore" } | { kind: "decide"; approve: boolean } | { kind: "cancel" };

/** Janela de graça após o fim do TTS: transcrições que chegam nela são eco/cauda do áudio (RF-21). */
export const ECHO_GRACE_MS = 1500;

export interface PendingTurnContext {
  /** Última fala da Aurora (eco do TTS nunca vale como resposta). */
  lastSpoken?: string;
  /** TTS em andamento: a janela de aprovação só abre depois do fim da fala (RF-21). */
  speaking?: boolean;
  /** Instante (ms) em que o último TTS terminou; fala dentro de `ECHO_GRACE_MS` é ignorada. */
  speechEndedAt?: number;
  /** Relógio injetável (testes). */
  now?: number;
}

/**
 * Decide o que fazer com uma fala enquanto há pendência: ignorar (eco/TTS),
 * aprovar/negar (resposta inequívoca) ou cancelar e seguir o fluxo normal.
 */
export function planPendingTurn(text: string, context: PendingTurnContext = {}): PendingTurn {
  if (context.speaking) return { kind: "ignore" };
  const now = context.now ?? Date.now();
  if (context.speechEndedAt !== undefined && now - context.speechEndedAt < ECHO_GRACE_MS) {
    return { kind: "ignore" };
  }
  if (context.lastSpoken && isSpokenEcho(text, context.lastSpoken)) return { kind: "ignore" };
  const intent = classifyVoiceCommand(text, [], undefined, {
    pendingApproval: true,
    lastSpoken: context.lastSpoken,
  });
  if (intent.kind === "approvalReply") {
    return { kind: "decide", approve: intent.decision === "approve" };
  }
  return { kind: "cancel" };
}

/** Milissegundos até expirar (null quando `expires_at` é inválido). */
export function msUntilExpiry(pending: LocalPending, now: number = Date.now()): number | null {
  const expiresAt = Date.parse(pending.expires_at);
  if (Number.isNaN(expiresAt)) return null;
  return Math.max(expiresAt - now, 0);
}

export function hasLocalAgentToolCall(toolCalls?: ReadonlyArray<{ name: string }>): boolean {
  return toolCalls?.some((call) => call.name === LOCAL_AGENT_TOOL_NAME) ?? false;
}

/** Busca a pendência aberta após a Aurora usar a tool; falha = sem cartão. */
export async function fetchOpenPending(
  getter: typeof getLocalPending = getLocalPending
): Promise<LocalPending | null> {
  try {
    return (await getter()).pending;
  } catch {
    return null;
  }
}
