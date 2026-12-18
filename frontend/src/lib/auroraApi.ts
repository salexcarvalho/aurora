import { authorizedFetch } from "./api";
import type {
  AuroraAgendaDay,
  AuroraAgendaSyncResult,
  AuroraChatRequest,
  AuroraChatResponse,
  AuroraChatUpdates,
  AuroraCheckinResponse,
  AuroraPlanDecision,
  AuroraPlanDecisionResult,
  AuroraAlertsPage,
  AuroraAlertsSeen,
  AuroraArtifactCreate,
  AuroraContextCreate,
  AuroraDecisionCreate,
  AuroraDispatchPacket,
  AuroraExecuteApproval,
  AuroraExecuteResult,
  AuroraHandoffCreate,
  AuroraSessionArtifact,
  AuroraSessionHandoff,
  AuroraSession,
  AuroraSessionContext,
  AuroraSessionCreate,
  AuroraSessionDecision,
  AuroraSessionDetail,
  AuroraSessionEvent,
  AuroraSessionResume,
  AuroraSessionStudioFilter,
  AuroraSessionTask,
  AuroraTaskCreate,
  AuroraTaskDecision,
  AuroraTaskOutcome,
  AuroraAzureTestRequest,
  AuroraAzureTestResult,
  AuroraGithubTestResult,
  AuroraMetricsTestRequest,
  AuroraMetricsTestResult,
  AuroraMorningBriefing,
  AuroraMorningSettings,
  AuroraMorningSettingsUpdate,
  AuroraNow,
  AuroraPeriod,
  AuroraRunsPage,
  AuroraUptime,
  AuroraWeather,
} from "../types/aurora";

/** Erro HTTP da API da Aurora, com o status para tratar casos como 410 (expirado). */
export class AuroraApiError extends Error {
  readonly status: number;
  /** Código de política do backend (`detail.code`), quando houver. */
  readonly code: string | null;
  /** `detail` bruto do backend (ex.: `positions` do `secret_detected`); nunca exibir como texto. */
  readonly detail: unknown;

  constructor(message: string, status: number, code: string | null = null, detail: unknown = null) {
    super(message);
    this.name = "AuroraApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await authorizedFetch(path, init);
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new AuroraApiError(
      detailMessage(detail.detail, res.status),
      res.status,
      detailCode(detail.detail),
      detail.detail ?? null
    );
  }
  return res.json();
}

export async function postJson<T>(
  path: string,
  body: unknown,
  headers?: Record<string, string>,
  signal?: AbortSignal
): Promise<T> {
  const res = await authorizedFetch(path, {
    method: "POST",
    body: JSON.stringify(body),
    ...(headers ? { headers } : {}),
    ...(signal ? { signal } : {}),
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new AuroraApiError(
      detailMessage(detail.detail, res.status),
      res.status,
      detailCode(detail.detail),
      detail.detail ?? null
    );
  }
  return res.json();
}

function detailCode(detail: unknown): string | null {
  const code = (detail as { code?: unknown } | null)?.code;
  return typeof code === "string" ? code : null;
}

/** `detail` do FastAPI: texto, ou `{code, message}` nos erros de política (422). */
function detailMessage(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  const message = (detail as { message?: unknown } | null)?.message;
  return typeof message === "string" ? message : `Erro ${status}`;
}

const getJson = <T>(path: string) => request<T>(path);

const APPROVAL_HEADER = "X-Aurora-Approval";
const SESSIONS_PATH = "/aurora/sessions";
const sessionPath = (sessionId: string) => `${SESSIONS_PATH}/${encodeURIComponent(sessionId)}`;
const taskPath = (taskId: string) => `${SESSIONS_PATH}/tasks/${encodeURIComponent(taskId)}`;

export const ALERTS_PAGE_SIZE = 50;

export const auroraApi = {
  /** Agenda Outlook do dia (`date` = YYYY-MM-DD; sem data = hoje no backend). */
  getAgendaToday: (date?: string) =>
    getJson<AuroraAgendaDay>(
      `/aurora/agenda/today${date ? `?date=${encodeURIComponent(date)}` : ""}`
    ),
  /** Sincroniza a agenda agora (coletor do Hermes + recarga); leva cerca de 1 minuto. */
  syncAgenda: () => postJson<AuroraAgendaSyncResult>("/aurora/agenda/sync", {}),
  getWeather: () => getJson<AuroraWeather>("/aurora/weather"),
  /** Conversa com a Aurora (V2): mantém `session_id` entre mensagens. */
  chat: (body: AuroraChatRequest, signal?: AbortSignal) =>
    postJson<AuroraChatResponse>("/aurora/chat", body, undefined, signal),
  /** Check-in ao ativar a esfera: "em qual projeto vamos andar?". */
  checkin: () => postJson<AuroraCheckinResponse>("/aurora/checkin", {}),
  /** Decide um plano pendente; aprovado pode despachar uma execução no Orca. */
  decidePlan: (planId: string, decision: AuroraPlanDecision, note = "") =>
    postJson<AuroraPlanDecisionResult>(
      `/aurora/orchestrator/plans/${encodeURIComponent(planId)}/decision`,
      { decision, note }
    ),
  /** Mensagens de sistema (andamento das execuções) da sessão, depois de `afterId`. */
  getChatUpdates: (sessionId: string, afterId = 0) =>
    getJson<AuroraChatUpdates>(
      `/aurora/chat/${encodeURIComponent(sessionId)}/updates?after_id=${afterId}`
    ),
  /** Alertas da Aurora, do mais recente para o mais antigo. */
  getAlerts: (limit = ALERTS_PAGE_SIZE) =>
    getJson<AuroraAlertsPage>(`/aurora/alerts?limit=${limit}&offset=0`),
  /** Marca como vistos todos os alertas até `until` (ISO 8601). */
  markAlertsSeen: (until: string) =>
    request<AuroraAlertsSeen>("/aurora/alerts/seen", {
      method: "POST",
      body: JSON.stringify({ until }),
    }),
  /** Disponibilidade dos alvos monitorados e incidentes abertos. */
  getUptime: () => getJson<AuroraUptime>("/aurora/uptime"),
  /** Bom dia da Aurora: resumo da manhã (gerado sob demanda se ainda não existir). */
  getMorningBriefing: () => getJson<AuroraMorningBriefing>("/aurora/briefing/today"),
  /** Rotina "Aurora, bom dia": regera o resumo; `period` vem da hora local, não da frase. */
  refreshMorningBriefing: (period: AuroraPeriod) =>
    postJson<AuroraMorningBriefing>(
      `/aurora/briefing/today/refresh?period=${encodeURIComponent(period)}`,
      {}
    ),
  /** Marca a rotina falada do dia como entregue (por usuário/data, vale em qualquer dispositivo). */
  ackMorningBriefing: () => postJson<{ acknowledged_at: string }>("/aurora/briefing/today/ack", {}),
  getMorningSettings: () => getJson<AuroraMorningSettings>("/aurora/morning/settings"),
  updateMorningSettings: (body: AuroraMorningSettingsUpdate) =>
    request<AuroraMorningSettings>("/aurora/morning/settings", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  testAzureConnection: (body: AuroraAzureTestRequest = {}) =>
    postJson<AuroraAzureTestResult>("/aurora/morning/azure/test", body),
  testMetricsSource: (body: AuroraMetricsTestRequest = {}) =>
    postJson<AuroraMetricsTestResult>("/aurora/morning/metrics/test", body),
  testGithubConnection: (token?: string) =>
    postJson<AuroraGithubTestResult>("/aurora/morning/github/test", token ? { token } : {}),
  /** Card "Agora": até 5 itens que pedem atenção neste momento, já ordenados. */
  getNow: () => getJson<AuroraNow>("/aurora/now"),
  /** Execuções despachadas ao Orca IDE, das mais recentes para as mais antigas. */
  getRuns: () => getJson<AuroraRunsPage>("/aurora/runs"),
  /** Sessões persistentes orquestradas do usuário. */
  listSessions: (studio: AuroraSessionStudioFilter = "include") =>
    getJson<AuroraSession[]>(
      studio === "include" ? SESSIONS_PATH : `${SESSIONS_PATH}?studio=${studio}`
    ),
  createSession: (body: AuroraSessionCreate) => postJson<AuroraSession>(SESSIONS_PATH, body),
  getSession: (sessionId: string) => getJson<AuroraSessionDetail>(sessionPath(sessionId)),
  /** Timeline de eventos (append-only) da sessão, em ordem cronológica. */
  listSessionEvents: (sessionId: string, limit = 200) =>
    getJson<AuroraSessionEvent[]>(`${sessionPath(sessionId)}/events?limit=${limit}`),
  /** Snapshot da sessão; `suggest` pede próximos passos ao Opus. */
  resumeSession: (sessionId: string, suggest: boolean) =>
    postJson<AuroraSessionResume>(`${sessionPath(sessionId)}/resume`, { suggest }),
  addSessionContext: (sessionId: string, body: AuroraContextCreate) =>
    postJson<AuroraSessionContext>(`${sessionPath(sessionId)}/context`, body),
  addSessionDecision: (sessionId: string, body: AuroraDecisionCreate) =>
    postJson<AuroraSessionDecision>(`${sessionPath(sessionId)}/decisions`, body),
  addSessionTask: (sessionId: string, body: AuroraTaskCreate) =>
    postJson<AuroraSessionTask>(`${sessionPath(sessionId)}/tasks`, body),
  /** Gera o pacote de despacho de uma tarefa `ready`; NÃO executa o subagente. */
  dispatchSessionTask: (taskId: string) =>
    postJson<AuroraDispatchPacket>(`${taskPath(taskId)}/dispatch`, {}),
  /** Decisão humana sobre tarefa com ação sensível; aprovar só libera o despacho. */
  decideSessionTask: (taskId: string, decision: AuroraTaskDecision, note = "") =>
    postJson<AuroraSessionTask>(`${taskPath(taskId)}/decision`, { decision, note }),
  completeSessionTask: (taskId: string, outcome: AuroraTaskOutcome, note = "") =>
    postJson<AuroraSessionTask>(`${taskPath(taskId)}/complete`, { outcome, note }),
  /** Gesto humano: emite a aprovação de uso único para executar o pacote desta tarefa. */
  approveSessionTaskExecution: (taskId: string) =>
    postJson<AuroraExecuteApproval>(`${taskPath(taskId)}/execute-approval`, {}),
  /** Executa o pacote despachado no Orca; exige o token aprovado no cabeçalho. */
  executeSessionTask: (taskId: string, approvalToken: string) =>
    postJson<AuroraExecuteResult>(
      `${taskPath(taskId)}/execute`,
      {},
      { [APPROVAL_HEADER]: approvalToken }
    ),
  /** Registra o retorno do executor (a tarefa precisa estar `in_progress`). */
  addSessionHandoff: (taskId: string, body: AuroraHandoffCreate) =>
    postJson<AuroraSessionHandoff>(`${taskPath(taskId)}/handoff`, body),
  addSessionArtifact: (sessionId: string, body: AuroraArtifactCreate) =>
    postJson<AuroraSessionArtifact>(`${sessionPath(sessionId)}/artifacts`, body),
  deactivateSessionContext: (sessionId: string, contextId: string) =>
    postJson<AuroraSessionContext>(
      `${sessionPath(sessionId)}/context/${encodeURIComponent(contextId)}/deactivate`,
      {}
    ),
};
