import { authorizedFetch } from "./api";

export type LocalResultStatus =
  | "ok"
  | "started"
  | "needs_approval"
  | "denied"
  | "unavailable"
  | "unverified"
  | "error"
  | "timeout";

export interface LocalActionResult {
  agent: string;
  verb: string;
  status: LocalResultStatus;
  risk: string;
  evidence: Record<string, unknown>;
  untrusted: boolean;
  speech: string;
  job_id: string | null;
  pending_id: string | null;
  elapsed_ms: number;
  error_code: string | null;
}

export interface LocalPending {
  id: string;
  agent: string;
  verb: string;
  preview: string;
  speech: string;
  /** Instante ISO de expiração da pendência. */
  expires_at: string;
  /** Frase específica exigida para ações destrutivas. */
  requires_phrase: string | null;
}

export interface LocalResolveResponse {
  enabled: boolean;
  handled: boolean;
  speech: string;
  result: LocalActionResult | null;
  pending: LocalPending | null;
}

export type LocalDecisionState = "pending" | "executed" | "denied" | "expired";

export interface LocalDecisionResponse {
  state: LocalDecisionState;
  speech: string;
  result: LocalActionResult | null;
  pending: LocalPending | null;
}

export interface LocalAgentsListResponse {
  enabled: boolean;
  agents: unknown[];
  errors: Record<string, string>;
}

/** Feature desligada no backend (LOCAL_AGENTS_ENABLED=false → 503). */
export class LocalAgentsDisabledError extends Error {
  constructor(message = "Agentes locais desligados.") {
    super(message);
    this.name = "LocalAgentsDisabledError";
  }
}

export class LocalAgentsApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "LocalAgentsApiError";
    this.status = status;
  }
}

const BASE_PATH = "/local-agents";
const HTTP_UNAVAILABLE = 503;

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await authorizedFetch(`${BASE_PATH}${path}`, init);
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as { detail?: unknown };
    const detail = typeof body.detail === "string" ? body.detail : `Erro ${res.status}`;
    if (res.status === HTTP_UNAVAILABLE) throw new LocalAgentsDisabledError(detail);
    throw new LocalAgentsApiError(detail, res.status);
  }
  return res.json() as Promise<T>;
}

function postJson(body: unknown): RequestInit {
  return { method: "POST", body: JSON.stringify(body) };
}

/** Entrega a fala ao resolvedor do backend (sem LLM no caminho determinístico). */
export function resolveLocalAction(text: string): Promise<LocalResolveResponse> {
  return request<LocalResolveResponse>("/resolve", postJson({ text }));
}

/** Aprova ou nega a pendência; `spoken` é a fala original (valida frase específica). */
export function decideLocalPending(
  id: string,
  approve: boolean,
  spoken?: string | null
): Promise<LocalDecisionResponse> {
  const body: { approve: boolean; spoken?: string | null } = { approve };
  if (spoken !== undefined) body.spoken = spoken;
  return request<LocalDecisionResponse>(
    `/pending/${encodeURIComponent(id)}/decision`,
    postJson(body)
  );
}

export function getLocalPending(): Promise<{ pending: LocalPending | null }> {
  return request<{ pending: LocalPending | null }>("/pending");
}

export function listLocalAgents(): Promise<LocalAgentsListResponse> {
  return request<LocalAgentsListResponse>("");
}
