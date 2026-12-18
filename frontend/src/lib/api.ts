import type {
  Agent,
  AgentMemory,
  AgentRunAction,
  AgentSnapshot,
  AIProviderConfig,
  AIProviderName,
  AIProviderProbe,
  AuroraBrainStatus,
  AuroraBrainTest,
  AuthResponse,
  AuthUser,
  Briefing,
  Priority,
  Project,
  ProjectStatus,
  Report,
  Task,
  TTSStatus,
  STTStatus,
  CalendarEvent,
  DailyDigest,
  EmailBucket,
  EmailMessage,
  ExternalObsidianStatus,
  IntegrationAccount,
  IntegrationProvider,
  IntegrationProviderStatus,
  IntegrationSyncResult,
  LocalProjectCatalog,
  LocalProjectSummary,
  NewsItem,
  NewsTopic,
  PersonalSettings,
  PersonalSummary,
  UserToolShortcut,
  PerformanceReport,
  RadarReport,
  RadarReportSummary,
} from "../types";

export interface AutomationResult {
  action_id: string;
  status: "approved" | "requires_confirmation" | "blocked";
  url?: string | null;
  reason?: string | null;
}

export interface OperationalTool {
  id: string;
  domain: string;
  capability: string;
  risk: string;
  confirmation: string;
  enabled: boolean;
}

export interface ToolExecuteResult {
  ok: boolean;
  tool_id: string;
  status: "approved" | "requires_confirmation" | "blocked" | "error";
  evidence: Record<string, unknown>;
  reason?: string | null;
  execution_id?: string | null;
  replayed?: boolean;
}

export interface AutomationExecution {
  id: string;
  agent_id: string | null;
  tool_id: string;
  status: "running" | "approved" | "requires_confirmation" | "blocked" | "error" | "interrupted";
  params_metadata_json: Record<string, unknown>;
  result_json: Record<string, unknown>;
  error_type: string | null;
  started_at: string;
  finished_at: string | null;
  duration_ms: number | null;
}

export interface AIProviderUpdate {
  display_name: string;
  base_url: string;
  api_key?: string;
  clear_api_key?: boolean;
  enabled: boolean;
  is_primary: boolean;
  priority: number;
  chief_model: string;
  agent_model: string;
  consolidation_model: string;
  timeout_seconds: number;
  max_attempts: number;
  max_output_tokens: number;
  input_cost_per_million: number | null;
  output_cost_per_million: number | null;
  monthly_budget_usd: number | null;
}

const BASE = "/api";
let accessToken: string | null = null;
let refreshPromise: Promise<AuthResponse> | null = null;

// Remove tokens deixados por versões anteriores. O refresh atual vive apenas
// em cookie HTTP-only e o access token fica somente na memória do processo JS.
// O acesso ao storage é guardado: ele pode lançar exceção (modo privado,
// cookies bloqueados) ou nem existir de forma utilizável (Node 24+ expõe um
// `localStorage` experimental que lança sem `--localstorage-file`). Falhar aqui
// derrubaria a importação do módulo inteiro, então a limpeza é best-effort.
const LEGACY_TOKEN_KEYS = ["aurora.access_token", "aurora.refresh_token"] as const;

function removeLegacyTokens(): boolean {
  try {
    if (typeof window === "undefined") return false;
    for (const key of LEGACY_TOKEN_KEYS) window.localStorage.removeItem(key);
    return true;
  } catch {
    return false;
  }
}

removeLegacyTokens();

export function getAccessToken() {
  return accessToken;
}

export function setAccessToken(token: string) {
  accessToken = token;
}

export function clearAccessToken() {
  accessToken = null;
}

async function responseError(res: Response) {
  const detail = await res.json().catch(() => ({}));
  return new Error(detail.detail ?? `Erro ${res.status}`);
}

async function refreshAccessToken(): Promise<AuthResponse> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      const res = await fetch(`${BASE}/auth/refresh`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
      });
      if (!res.ok) throw await responseError(res);
      const body = (await res.json()) as AuthResponse;
      setAccessToken(body.access_token);
      return body;
    })().finally(() => {
      refreshPromise = null;
    });
  }
  try {
    return await refreshPromise;
  } catch (error) {
    clearAccessToken();
    throw error;
  }
}

function canRefresh(path: string) {
  return !["/auth/login", "/auth/bootstrap", "/auth/refresh"].includes(path);
}

export async function authorizedFetch(
  path: string,
  init?: RequestInit,
  retried = false
): Promise<Response> {
  const token = getAccessToken();
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers ?? {}),
    },
  });
  if (res.status === 401 && !retried && canRefresh(path)) {
    await refreshAccessToken();
    return authorizedFetch(path, init, true);
  }
  return res;
}

async function http<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await authorizedFetch(path, init);
  if (!res.ok) {
    throw await responseError(res);
  }
  if (res.status === 204) return undefined as T;
  return res.json();
}

export const api = {
  health: () => http<{ status: string; db: string; llm: string }>("/health"),

  login: (body: { email: string; password: string }) =>
    http<AuthResponse>("/auth/login", { method: "POST", body: JSON.stringify(body) }),
  bootstrap: (body: {
    email: string;
    password: string;
    name?: string;
    bootstrap_token?: string | null;
  }) => http<AuthResponse>("/auth/bootstrap", { method: "POST", body: JSON.stringify(body) }),
  me: () => http<AuthUser>("/auth/me"),
  refresh: () => refreshAccessToken(),
  logout: () =>
    http<void>("/auth/logout", {
      method: "POST",
    }),

  listAgents: () => http<Agent[]>("/agents"),

  ttsStatus: () => http<TTSStatus>("/tts/status"),
  sttStatus: () => http<STTStatus>("/stt/status"),
  listAIProviders: () => http<AIProviderConfig[]>("/ai/providers"),
  updateAIProvider: (provider: AIProviderName, body: AIProviderUpdate) =>
    http<AIProviderConfig>(`/ai/providers/${provider}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  probeAIProvider: (provider: AIProviderName) =>
    http<AIProviderProbe>(`/ai/providers/${provider}/probe`, { method: "POST" }),
  clearAIProviderCredential: (provider: AIProviderName) =>
    http<void>(`/ai/providers/${provider}/credential`, { method: "DELETE" }),

  auroraBrainStatus: () => http<AuroraBrainStatus>("/aurora/brain/status"),
  testAuroraBrain: () => http<AuroraBrainTest>("/aurora/brain/test", { method: "POST" }),

  integrationProviderStatus: () => http<IntegrationProviderStatus>("/integrations/providers"),
  startIntegrationOAuth: (
    provider: IntegrationProvider,
    capability: "mail" | "calendar" | "both"
  ) =>
    http<{ authorization_url: string }>(`/integrations/${provider}/oauth/start`, {
      method: "POST",
      body: JSON.stringify({ capability }),
    }),
  listIntegrationAccounts: () => http<IntegrationAccount[]>("/integrations/accounts"),
  updateIntegrationAccount: (
    id: string,
    body: Partial<
      Pick<
        IntegrationAccount,
        "display_name" | "color" | "ai_triage_enabled" | "sync_interval_minutes"
      >
    >
  ) =>
    http<IntegrationAccount>(`/integrations/accounts/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  syncIntegrationAccount: (id: string) =>
    http<IntegrationSyncResult>(`/integrations/accounts/${id}/sync`, { method: "POST" }),
  disconnectIntegrationAccount: (id: string) =>
    http<void>(`/integrations/accounts/${id}`, { method: "DELETE" }),

  listEmails: (params?: {
    account_id?: string;
    bucket?: EmailBucket;
    include_resolved?: boolean;
  }) => {
    const query = new URLSearchParams(
      Object.entries(params ?? {})
        .filter(([, value]) => value !== undefined)
        .map(([key, value]) => [key, String(value)])
    ).toString();
    return http<EmailMessage[]>(`/personal/emails${query ? `?${query}` : ""}`);
  },
  listCalendar: (params?: { start?: string; end?: string }) => {
    const query = new URLSearchParams(
      Object.entries(params ?? {}).filter(([, value]) => value) as [string, string][]
    ).toString();
    return http<CalendarEvent[]>(`/personal/calendar${query ? `?${query}` : ""}`);
  },
  listNewsTopics: () => http<NewsTopic[]>("/personal/news/topics"),
  createNewsTopic: (body: { query: string; display_name?: string; max_headlines?: number }) =>
    http<NewsTopic>("/personal/news/topics", { method: "POST", body: JSON.stringify(body) }),
  deleteNewsTopic: (id: string) => http<void>(`/personal/news/topics/${id}`, { method: "DELETE" }),
  listNews: (topicId?: string) =>
    http<NewsItem[]>(`/personal/news${topicId ? `?topic_id=${encodeURIComponent(topicId)}` : ""}`),
  refreshNews: (topicId?: string) =>
    http<{ topics: number; headlines: number; errors: number }>(
      `/personal/news/refresh${topicId ? `?topic_id=${encodeURIComponent(topicId)}` : ""}`,
      { method: "POST" }
    ),
  /** Último relatório do Radar IA; `null` quando ainda não há nenhum (404). */
  getRadarLatest: async (): Promise<RadarReport | null> => {
    const res = await authorizedFetch("/radar-ia/latest");
    if (res.status === 404) return null;
    if (!res.ok) throw await responseError(res);
    return res.json();
  },
  listRadarReports: (limit = 30) =>
    http<RadarReportSummary[]>(`/radar-ia/reports?limit=${encodeURIComponent(String(limit))}`),
  getRadarReport: (date: string) =>
    http<RadarReport>(`/radar-ia/reports/${encodeURIComponent(date)}`),
  getPersonalSettings: () => http<PersonalSettings>("/personal/settings"),
  updatePersonalSettings: (body: PersonalSettings) =>
    http<PersonalSettings>("/personal/settings", { method: "PUT", body: JSON.stringify(body) }),
  generateDigest: (force = false) =>
    http<DailyDigest>("/personal/digest", { method: "POST", body: JSON.stringify({ force }) }),
  personalSummary: () => http<PersonalSummary>("/personal/summary"),

  getAutonomousSnapshot: () => http<AgentSnapshot>("/autonomous/snapshot"),
  runAgentAction: (action: AgentRunAction) =>
    http<unknown>(action.url, {
      method: action.method,
      body: action.body ? JSON.stringify(action.body) : undefined,
    }),

  openUrlAutomation: (url: string, confirmed = true) =>
    http<AutomationResult>("/automations/browser/open-url", {
      method: "POST",
      body: JSON.stringify({ url, confirmed }),
    }),

  listMemories: (params?: {
    agent_id?: string;
    project_id?: string;
    memory_type?: string;
    include_global?: boolean;
    active?: boolean;
  }) => {
    const q = new URLSearchParams(
      Object.entries(params ?? {})
        .filter(([, v]) => v !== undefined)
        .map(([k, v]) => [k, String(v)])
    ).toString();
    return http<AgentMemory[]>(`/memories${q ? `?${q}` : ""}`);
  },
  createMemory: (body: {
    agent_id?: string | null;
    project_id?: string | null;
    memory_type?: AgentMemory["memory_type"];
    scope?: AgentMemory["scope"];
    content: string;
    tags?: string[];
    importance?: number;
    source_type?: string | null;
    source_id?: string | null;
  }) => http<AgentMemory>("/memories", { method: "POST", body: JSON.stringify(body) }),
  updateMemory: (
    id: string,
    body: Partial<
      Pick<
        AgentMemory,
        | "agent_id"
        | "project_id"
        | "memory_type"
        | "scope"
        | "content"
        | "tags"
        | "importance"
        | "active"
      >
    >
  ) => http<AgentMemory>(`/memories/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteMemory: (id: string) => http<void>(`/memories/${id}`, { method: "DELETE" }),
  openAppAutomation: (appId: string) =>
    http<AutomationResult>("/automations/apps/open", {
      method: "POST",
      body: JSON.stringify({ app_id: appId }),
    }),
  openNativeApp: (body: {
    name_or_path: string;
    cwd?: string | null;
    prefer_wsl?: boolean;
    confirmed?: boolean;
    agent_id?: string | null;
  }) =>
    http<ToolExecuteResult>("/automations/apps/open-native", {
      method: "POST",
      body: JSON.stringify({ confirmed: true, ...body }),
    }),
  browserAct: (body: {
    session_id: string;
    action: string;
    url?: string | null;
    text?: string | null;
    target?: string | null;
  }) =>
    http<{
      ok: boolean;
      action: string;
      url?: string | null;
      title?: string | null;
      detail?: string | null;
    }>("/automations/browser/act", { method: "POST", body: JSON.stringify(body) }),
  describeScreen: (body: {
    image_base64: string;
    media_type?: string;
    agent_id?: string | null;
    question?: string | null;
  }) =>
    http<{ description: string; agent_id: string }>("/automations/screen/describe", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  listOperationalTools: () => http<OperationalTool[]>("/automations/tools/status"),
  executeTool: (body: {
    tool_id: string;
    params?: Record<string, unknown>;
    confirmed?: boolean;
    agent_id?: string | null;
    idempotency_key?: string;
  }) =>
    http<ToolExecuteResult>("/automations/tools/execute", {
      method: "POST",
      body: JSON.stringify({
        params: {},
        confirmed: false,
        idempotency_key: globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`,
        ...body,
      }),
    }),
  listAutomationExecutions: () => http<AutomationExecution[]>("/automations/executions"),
  getAutomationExecution: (id: string) =>
    http<AutomationExecution>(`/automations/executions/${id}`),
  ocrScreen: (body: {
    image_base64: string;
    media_type?: string;
    agent_id?: string | null;
    question?: string | null;
  }) =>
    http<ToolExecuteResult>("/automations/screen/ocr", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  listDesktopWindows: (confirmed = false) =>
    http<ToolExecuteResult>(`/automations/desktop/windows?confirmed=${String(confirmed)}`),

  listLocalProjects: () => http<LocalProjectCatalog>("/local-projects"),
  openProjectInClaude: (projectId: string, confirmed = false) =>
    http<ToolExecuteResult>(`/local-projects/${encodeURIComponent(projectId)}/open-claude`, {
      method: "POST",
      body: JSON.stringify({ confirmed }),
    }),
  summarizeLocalProject: (projectId: string) =>
    http<LocalProjectSummary>(`/local-projects/${encodeURIComponent(projectId)}/summary`),

  listToolShortcuts: () => http<UserToolShortcut[]>("/tool-shortcuts"),
  createToolShortcut: (body: { name: string; kind: "url" | "application"; target: string }) =>
    http<UserToolShortcut>("/tool-shortcuts", { method: "POST", body: JSON.stringify(body) }),
  updateToolShortcut: (id: string, body: { name?: string; target?: string }) =>
    http<UserToolShortcut>(`/tool-shortcuts/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteToolShortcut: (id: string) =>
    http<void>(`/tool-shortcuts/${encodeURIComponent(id)}`, { method: "DELETE" }),
  executeToolShortcut: (id: string, confirmed = false) =>
    http<ToolExecuteResult>(`/tool-shortcuts/${encodeURIComponent(id)}/execute`, {
      method: "POST",
      body: JSON.stringify({ confirmed }),
    }),

  externalObsidianStatus: () => http<ExternalObsidianStatus>("/knowledge/external/status"),

  listProjects: () => http<Project[]>("/projects"),
  createProject: (body: {
    name: string;
    priority?: Priority;
    status?: ProjectStatus;
    next_action?: string | null;
  }) => http<Project>("/projects", { method: "POST", body: JSON.stringify(body) }),
  updateProject: (
    id: string,
    body: Partial<Pick<Project, "priority" | "status" | "next_action">>
  ) => http<Project>(`/projects/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteProject: (id: string) => http<void>(`/projects/${id}`, { method: "DELETE" }),

  listTasks: (params?: {
    project?: string;
    project_id?: string;
    priority?: string;
    status?: string;
    assignee_agent_id?: string;
  }) => {
    const q = new URLSearchParams(
      Object.entries(params ?? {}).filter(([, v]) => v) as [string, string][]
    ).toString();
    return http<Task[]>(`/tasks${q ? `?${q}` : ""}`);
  },
  createTask: (body: {
    project_id?: string | null;
    project_name?: string | null;
    title: string;
    description?: string;
    start_date?: string | null;
    end_date?: string | null;
    assignee_agent_id?: string | null;
    assignee_user_id?: string | null;
    requester_user_id?: string | null;
    priority?: Priority;
  }) => http<Task>("/tasks", { method: "POST", body: JSON.stringify(body) }),
  updateTask: (
    id: string,
    body: Partial<
      Pick<
        Task,
        | "title"
        | "description"
        | "start_date"
        | "end_date"
        | "project_id"
        | "project_name"
        | "priority"
        | "status"
        | "assignee_agent_id"
        | "assignee_user_id"
        | "requester_user_id"
      >
    >
  ) => http<Task>(`/tasks/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteTask: (id: string) => http<void>(`/tasks/${id}`, { method: "DELETE" }),

  runBriefing: (
    command?: string,
    targetAgentId?: string,
    mode: "full" | "feedback" | "chat" = "full",
    history: Array<{ role: "user" | "agent"; text: string }> = []
  ) =>
    http<{ briefing_id: string; status: string }>("/briefing/run", {
      method: "POST",
      body: JSON.stringify({ command, target_agent_id: targetAgentId, mode, history }),
    }),
  getBriefing: (id: string) => http<Briefing>(`/briefing/${id}`),
  retryBriefing: (id: string) =>
    http<{ briefing_id: string; status: string }>(`/briefing/${id}/retry`, {
      method: "POST",
    }),
  cancelBriefing: (id: string) =>
    http<{ briefing_id: string; status: string }>(`/briefing/${id}/cancel`, {
      method: "POST",
    }),
  listBriefings: () =>
    http<{ id: string; status: string; started_at: string; finished_at: string | null }[]>(
      "/briefings"
    ),

  dailyReport: () => http<Report>("/reports/daily"),
  getReport: (id: string) => http<Report>(`/reports/${id}`),

  performanceReport: () => http<PerformanceReport>("/performance/report"),
  resetPerformanceMetrics: () =>
    http<{ ok: boolean }>("/performance/metrics/reset", { method: "POST" }),
};
