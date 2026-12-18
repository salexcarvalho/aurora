// Contratos L2 (agenda Outlook) e L3 (clima + alertas) do Aurora.

export interface AuroraAgendaEvent {
  id: string;
  title: string;
  start: string;
  end: string;
  all_day: boolean;
  organizer: string | null;
  /** Busy, Tentative, OutOfOffice, etc. (Free e cancelados já vêm filtrados). */
  status: string;
  recurring: boolean;
  teams: boolean;
  join_url?: string | null;
  conflict: boolean;
}

export interface AuroraAgendaConflict {
  a_id: string;
  b_id: string;
  a_title: string;
  b_title: string;
  overlap_minutes: number;
}

export interface AuroraFreeBlock {
  start: string;
  end: string;
  minutes: number;
}

export interface AuroraAgendaDay {
  date: string;
  captured_at: string | null;
  events: AuroraAgendaEvent[];
  conflicts: AuroraAgendaConflict[];
  free_blocks: AuroraFreeBlock[];
  busy_hours: number;
  next_event: AuroraAgendaEvent | null;
}

/** Desfecho de `POST /aurora/agenda/sync`: sempre 200, com motivo quando não sincronizou. */
export interface AuroraAgendaSyncResult {
  sincronizado: boolean;
  motivo?: string;
  captured_at?: string | null;
  fala?: string;
}

export interface AuroraWeatherLocation {
  name: string;
  uf: string;
  ibge: string;
  lat: number;
  lon: number;
}

export interface AuroraWeatherCurrent {
  time: string;
  temperature_c: number;
  apparent_c: number;
  humidity: number;
  precipitation_mm: number;
  wind_kmh: number;
  weather_code: number;
  description: string;
}

export interface AuroraWeatherHour {
  time: string;
  temperature_c: number;
  precipitation_probability: number;
  precipitation_mm: number;
  weather_code: number;
}

export interface AuroraWeatherDay {
  date: string;
  t_min: number;
  t_max: number;
  precipitation_sum_mm: number;
  precipitation_probability_max: number;
  weather_code: number;
  description: string;
}

export type AuroraAlertColor = "yellow" | "orange" | "red" | "gray";

export interface AuroraWeatherAlert {
  id: number;
  source: "inmet" | "idap";
  event: string;
  severity: string;
  color: AuroraAlertColor;
  starts_at: string | null;
  ends_at: string | null;
  area: string | null;
  description: string | null;
  instruction: string | null;
  url: string | null;
}

export interface AuroraWeather {
  location: AuroraWeatherLocation;
  updated_at: string | null;
  current: AuroraWeatherCurrent | null;
  hourly: AuroraWeatherHour[];
  daily: AuroraWeatherDay[];
  alerts: AuroraWeatherAlert[];
}

// Contrato Aurora V2 — POST /api/aurora/chat e /api/aurora/checkin.

export type AuroraChatChannel = "cockpit" | "voz" | "telegram";

export interface AuroraChatRequest {
  session_id?: string;
  text: string;
  channel: AuroraChatChannel;
}

export interface AuroraToolCall {
  name: string;
  args_resumo: string;
  ok: boolean;
}

export interface AuroraChatCost {
  usd: number | null;
  input_tokens: number;
  output_tokens: number;
  source: "api" | "cli";
}

/** Plano proposto pela Aurora, aguardando decisão (campo `plan` do chat). */
export interface AuroraPlanCard {
  id: string;
  titulo: string;
  projeto: string;
  status: string;
  /** Projeto restrito: o plano é somente leitura nesta fase (não executa). */
  restricted: boolean;
  /** 3 a 5 passos. */
  passos: string[];
  expires_at: string | null;
  expired: boolean;
}

export type AuroraPlanDecision = "approved" | "rejected";

/** Resposta de POST /aurora/orchestrator/plans/{id}/decision (campos usados pelo HUD). */
export interface AuroraPlanDecisionResult {
  id: string;
  status: string;
  run_id?: string | null;
  run_state?: AuroraRunState | null;
}

/** Mensagem de sistema (atualização de execução) de GET /aurora/chat/{session}/updates. */
export interface AuroraChatUpdate {
  id: number;
  text: string;
  run_id: string | number | null;
  run_state: AuroraRunState | null;
  pr_url: string | null;
  created_at: string;
}

export interface AuroraChatUpdates {
  messages: AuroraChatUpdate[];
}

export interface AuroraChatResponse {
  session_id: string;
  reply: string;
  tool_calls: AuroraToolCall[];
  plan_id: string | null;
  plan?: AuroraPlanCard | null;
  cost: AuroraChatCost;
}

export interface AuroraCheckinResponse {
  /** Resumo falado (até 6 linhas). */
  text: string;
  lines: string[];
  cached: boolean;
  generated_at: string;
}

// Contratos L5 (alertas / sino) e L7 (disponibilidade / uptime) do Aurora.

export type AuroraAlertLevel = "info" | "importante" | "urgente";

export interface AuroraAlert {
  id: string;
  at: string;
  level: AuroraAlertLevel;
  title: string;
  body: string;
  source: string | null;
  seen: boolean;
}

export interface AuroraAlertsPage {
  items: AuroraAlert[];
  total: number;
  unread_count: number;
  limit: number;
  offset: number;
}

export interface AuroraAlertsSeen {
  seen_until: string;
  unread_count: number;
}

export type AuroraUptimeStatus = "up" | "down" | "unknown";
export type AuroraCriticality = "alta" | "media" | "baixa";

export interface AuroraUptimeTarget {
  id: string;
  name: string;
  url: string;
  criticality: AuroraCriticality;
  status: AuroraUptimeStatus;
  last_checked_at: string | null;
  last_latency_ms: number | null;
  last_status_code: number | null;
  last_error: string | null;
  uptime_24h: number | null;
  uptime_7d: number | null;
  p50_ms: number | null;
  p95_ms: number | null;
  tls_expires_at: string | null;
  tls_days_left: number | null;
  incident_open: boolean;
  incident_started_at: string | null;
}

export interface AuroraOpenIncident {
  target_id: string;
  name: string;
  started_at: string;
}

export interface AuroraUptime {
  targets: AuroraUptimeTarget[];
  open_incidents: AuroraOpenIncident[];
}

/** Seção indisponível do Bom dia: a fonte falhou ou ainda não tem dados. */
export interface AuroraBriefingUnavailable {
  available: false;
}

export type AuroraBriefingSection<T> = AuroraBriefingUnavailable | ({ available: true } & T);

export interface AuroraBriefingAgenda {
  total: number;
  busy_hours: number;
  conflicts: number;
  conflict_pairs: [string, string][];
  first_meeting: { title: string; start: string } | null;
}

export interface AuroraBriefingWeather {
  location: string;
  current: { temperature_c: number; description: string } | null;
  today: {
    t_min: number;
    t_max: number;
    precipitation_probability_max: number | null;
    description: string;
  } | null;
  alerts: {
    event: string;
    color: string;
    severity: string;
    /** Nível do alerta (ex.: "yellow"); vem do backend do Bom dia estendido. */
    level?: string;
    start?: string | null;
    end?: string | null;
  }[];
  /** Extensões do Bom dia (podem faltar em backends antigos). */
  temp_now?: number | null;
  temp_min?: number | null;
  temp_max?: number | null;
  rain?: AuroraBriefingRain;
  has_yellow_alert?: boolean;
}

export interface AuroraBriefingRain {
  will_rain: boolean;
  prob_max: number | null;
  periods: string[];
}

export interface AuroraAzureItem {
  id: number | string;
  title: string;
  state: string;
  type: string;
  project: string;
  /** Iteração ("" quando não há). */
  iteration: string | null;
  /** Prazo em YYYY-MM-DD. */
  due: string | null;
  url: string | null;
}

/**
 * Seção Azure DevOps do Bom dia. `available: false` = a fonte falhou (sem demais
 * campos); `configured: false` = integração desligada; `error` = Azure recusou.
 */
export interface AuroraBriefingAzure {
  available: boolean;
  configured?: boolean;
  items?: AuroraAzureItem[];
  count?: number;
  error?: string | null;
}

export type AuroraMeetingKind = "daily" | "retro" | "regular";

export interface AuroraBriefingMeeting {
  id?: string;
  title: string;
  start: string;
  end?: string;
  kind: AuroraMeetingKind;
  /** Reunião online (tem link ou casou com o meeting-bot). */
  online: boolean;
  /** null quando o meeting-bot está indisponível. */
  matched: boolean | null;
  /** true = vai gravar; false = não vai; null = meeting-bot indisponível. */
  recording: boolean | null;
  meetbot_id?: string | null;
}

/**
 * Cobertura do meeting-bot. Com `available: false` o backend ainda manda as
 * reuniões (recording/matched nulos) e o motivo em `reason`.
 */
export interface AuroraBriefingMeetings {
  available: boolean;
  reason?: string;
  total?: number;
  recording_count?: number;
  meetings?: AuroraBriefingMeeting[];
  /** Reuniões regulares online que não serão gravadas (já sem daily/retro). */
  missing_recording?: { title: string; start: string }[];
}

/** Deploy/CI com falhas seguidas no GitHub Actions (só com token GitHub configurado). */
export interface AuroraCiAlert {
  kind: "deploy" | "ci";
  workflow: string;
  failures: number;
  /** Link da última execução com falha (https do GitHub) ou null. */
  url: string | null;
}

export interface AuroraBriefingProject {
  name: string;
  group?: string | null;
  restricted?: boolean;
  priority?: string | null;
  last_activity: string | null;
  last_activity_subject?: string | null;
  next_action: string | null;
  suggestion: string | null;
  ci_alerts?: AuroraCiAlert[];
  /** Motivo curto quando o GitHub não pôde ser consultado para este projeto. */
  ci_error?: string;
}

export interface AuroraBriefingProjects {
  available: boolean;
  total?: number;
  top?: AuroraBriefingProject[];
  /** true quando há token GitHub configurado. */
  ci_configured?: boolean;
}

export type AuroraMetricUnit = "count" | "BRL";

export interface AuroraBusinessMetric {
  key: string;
  /** Rótulo em pt-BR vindo da fonte. */
  label: string;
  /** BRL em reais (float); count inteiro. */
  value: number;
  unit: AuroraMetricUnit;
  /** Variação contra o período anterior; null se indisponível. */
  delta_pct: number | null;
}

export interface AuroraBusinessSource {
  id: string;
  name: string;
  as_of: string | null;
  /** Dado com mais de 36 h: o backend não fala e a tela marca como desatualizado. */
  stale: boolean;
  metrics: AuroraBusinessMetric[];
  warnings: string[];
  error: string | null;
}

/**
 * Seção `business` do Bom dia. `reason`: `not_configured` (nenhuma fonte ativa) ou
 * `all_unavailable` (todas com erro ou desatualizadas); `available: false` = falha geral.
 */
export interface AuroraBriefingBusiness {
  available: boolean;
  reason?: "not_configured" | "all_unavailable";
  sources?: AuroraBusinessSource[];
}

export type AuroraPeriod = "morning" | "afternoon" | "night";
export type AuroraBriefingScope = "today" | "tomorrow";

export interface AuroraBriefingUptime {
  targets: number;
  open_incidents: { name: string; started_at: string }[];
}

export interface AuroraBriefingRadar {
  date: string;
  is_today: boolean;
  headline: string;
  top: { title: string; why_it_matters: string }[];
}

export interface AuroraBriefingTasks {
  open: number;
  overdue: number;
  top: { title: string; priority: string; end_date: string; project: string | null }[];
}

/** `GET /api/aurora/briefing/today` — resumo proativo da manhã. */
export interface AuroraMorningBriefing {
  date: string;
  generated_at: string;
  title: string;
  meetings: number;
  alerts: number;
  opening: string;
  opening_source: "llm" | "deterministic";
  unavailable: string[];
  sections: {
    agenda: AuroraBriefingSection<AuroraBriefingAgenda>;
    weather: AuroraBriefingSection<AuroraBriefingWeather>;
    uptime: AuroraBriefingSection<AuroraBriefingUptime>;
    radar: AuroraBriefingSection<AuroraBriefingRadar>;
    tasks: AuroraBriefingSection<AuroraBriefingTasks>;
    azure_devops?: AuroraBriefingAzure;
    meetings?: AuroraBriefingMeetings;
    projects?: AuroraBriefingProjects;
    business?: AuroraBriefingBusiness;
  };
  /** Texto falado pela Aurora (já com a saudação do período). */
  speech?: string;
  greeting?: string;
  period?: AuroraPeriod;
  /** Dia a que o resumo se refere (amanhã à noite). */
  target_date?: string;
  /** À noite o cartão mostra o dia seguinte. */
  scope?: AuroraBriefingScope;
  /** Quando o usuário já recebeu a rotina falada hoje (fonte de verdade). */
  acknowledged_at?: string | null;
}

/** `GET/PUT /api/aurora/morning/settings`. */
export interface AuroraMorningSettings {
  enabled: boolean;
  run_at: string;
  weekdays: number[];
  speak_on_greeting: boolean;
  weather: {
    city_name: string;
    uf: string | null;
    lat: number | null;
    lon: number | null;
    source: string;
  };
  azure: { organization: string | null; projects: string[]; pat_configured: boolean };
  /** Fontes de métricas de negócio; o token nunca volta (só `has_token`). */
  metrics: { sources: AuroraMetricsSource[] };
  /** Token GitHub somente leitura (deploy/CI nos projetos); nunca volta. */
  github: { has_token: boolean };
  meetbot: {
    url: string;
    enabled: boolean;
    last_sent_at: string | null;
    last_error: string | null;
    consecutive_failures: number;
  };
}

export interface AuroraMetricsSource {
  id: string;
  name: string;
  base_url: string;
  enabled: boolean;
  has_token: boolean;
}

/** Item do PUT (substitui a lista toda): `token` ausente mantém o salvo e "" o limpa. */
export interface AuroraMetricsSourceUpdate {
  /** Ausente em fonte nova: o backend deriva do nome. */
  id?: string;
  name: string;
  base_url: string;
  enabled: boolean;
  token?: string;
}

/** Corpo do PUT: os tokens são só de escrita ("" limpa); nunca voltam na leitura. */
export interface AuroraMorningSettingsUpdate {
  enabled: boolean;
  run_at: string;
  weekdays: number[];
  speak_on_greeting: boolean;
  /** Só vai quando a cidade mudou (aceita "Santos-SP"; a UF vem da cidade). */
  weather?: { city_name: string };
  azure: { organization: string; projects: string[] };
  azure_pat?: string;
  /** Só vai quando as fontes mudaram. */
  metrics_sources?: AuroraMetricsSourceUpdate[];
  github_token?: string;
}

/** Teste de uma fonte com os valores do formulário (sem precisar salvar antes). */
export interface AuroraMetricsTestRequest {
  source_id?: string;
  base_url?: string;
  token?: string;
}

/** O backend não devolve os valores das métricas, só a contagem. */
export interface AuroraMetricsTestResult {
  ok: boolean;
  source_name?: string;
  as_of?: string | null;
  stale?: boolean;
  count?: number;
  warnings?: number;
  error?: string;
}

export interface AuroraGithubTestResult {
  ok: boolean;
  login?: string | null;
  error?: string;
}

/** Corpo opcional do teste: usa os valores do formulário, sem precisar salvar antes. */
export interface AuroraAzureTestRequest {
  organization?: string;
  projects?: string[];
  azure_pat?: string;
}

export interface AuroraAzureTestResult {
  ok: boolean;
  user_display_name?: string;
  count?: number;
  error?: string;
}

export type AuroraRunState = "dispatched" | "running" | "asking" | "done" | "error";

export interface AuroraRunSnapshot {
  tail: string[];
  ahead: number | null;
  dirty_count: number | null;
  checked_at: string | null;
  agent_state: string | null;
}

/** Execução de um plano via Orca IDE (GET /aurora/runs). */
export interface AuroraRun {
  id: string;
  plan_id: string;
  project_id: string;
  project_name: string;
  worktree_path: string;
  branch: string;
  state: AuroraRunState;
  last_snapshot: AuroraRunSnapshot | null;
  pr_url: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface AuroraRunsPage {
  items: AuroraRun[];
}

export type AuroraNowSeverity = "info" | "warning" | "critical";

/** Item do card "Agora" (GET /aurora/now): o que pede atenção neste momento. */
export interface AuroraNowItem {
  id: string;
  source: string;
  kind: string;
  severity: AuroraNowSeverity;
  title: string;
  body: string | null;
  at: string;
  action_url: string | null;
}

export interface AuroraNow {
  generated_at: string;
  quiet_hours: boolean;
  items: AuroraNowItem[];
}

// Sessão persistente orquestrada (/aurora/sessions). Nenhum campo aciona execução.
export type AuroraSessionStatus = "active" | "paused" | "closed";
/** Filtro de sessões do Estúdio de Prompt na listagem: incluir (padrão), ocultar ou só elas (`?studio=`). */
export type AuroraSessionStudioFilter = "include" | "exclude" | "only";
export type AuroraContextKind = "goal" | "fact" | "constraint" | "note";
export type AuroraDecisionStatus = "proposed" | "accepted" | "rejected" | "superseded";
export type AuroraTaskStatus =
  "pending_approval" | "ready" | "in_progress" | "handed_off" | "done" | "failed" | "blocked";
export type AuroraTaskRisk = "low" | "medium" | "high";
export type AuroraSensitiveAction = "push" | "merge" | "deploy" | "delete" | "open_pr" | "external";
export type AuroraTaskDecision = "approved" | "rejected";
export type AuroraTaskOutcome = "done" | "failed" | "blocked";

export interface AuroraSession {
  id: string;
  title: string;
  project_id: string | null;
  orchestrator_model: string;
  status: AuroraSessionStatus;
  owner_user_id: string | null;
  /** Sessão do Estúdio de Prompt (tem rodadas); só a listagem preenche. */
  studio?: boolean;
  created_at: string;
  updated_at: string;
}

export interface AuroraSessionContext {
  id: string;
  kind: AuroraContextKind;
  content: string;
  active: boolean;
  created_at: string;
}

export interface AuroraSessionDecision {
  id: string;
  title: string;
  rationale: string;
  alternatives: string[];
  status: AuroraDecisionStatus;
  created_at: string;
}

export interface AuroraSessionTask {
  id: string;
  session_id: string;
  objective: string;
  minimal_context: string;
  limits: string[];
  acceptance_criteria: string[];
  worktree: string | null;
  executor_model: string;
  risk: AuroraTaskRisk;
  mechanical: boolean;
  sensitive_actions: AuroraSensitiveAction[];
  status: AuroraTaskStatus;
  created_at: string;
  updated_at: string;
}

export interface AuroraSessionArtifact {
  id: string;
  task_id: string | null;
  kind: string;
  label: string;
  uri: string;
  created_at: string;
}

export interface AuroraSessionHandoff {
  id: string;
  task_id: string;
  from_role: string;
  to_role: string;
  summary: string;
  artifacts: Record<string, unknown>[];
  next_steps: string[];
  created_at: string;
}

export interface AuroraSessionDetail extends AuroraSession {
  context: AuroraSessionContext[];
  decisions: AuroraSessionDecision[];
  tasks: AuroraSessionTask[];
  handoffs: AuroraSessionHandoff[];
  artifacts: AuroraSessionArtifact[];
  runs: AuroraSessionRun[];
}

/** Evento imutável (append-only) da sessão: `GET /aurora/sessions/{id}/events`. */
export interface AuroraSessionEvent {
  id: number;
  type: string;
  payload: Record<string, unknown>;
  actor: string;
  created_at: string;
}

/** Run do Orca ligado a uma tarefa da sessão (estado espelhado do host). */
export interface AuroraSessionRun {
  id: string;
  session_task_id: string | null;
  state: AuroraRunState;
  branch: string;
  worktree_path: string | null;
  pr_url: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface AuroraSessionSuggestion {
  requested: boolean;
  model: string | null;
  text: string | null;
  error: string | null;
}

export interface AuroraSessionResume {
  session: AuroraSession;
  active_context: AuroraSessionContext[];
  tasks_by_status: Record<string, AuroraSessionTask[]>;
  decisions: AuroraSessionDecision[];
  recent_handoffs: AuroraSessionHandoff[];
  artifacts: AuroraSessionArtifact[];
  suggestion: AuroraSessionSuggestion;
}

export interface AuroraDispatchPacket {
  task_id: string;
  session_id: string;
  orchestrator_model: string;
  executor_model: string;
  objective: string;
  approval: "not_required" | "approved";
  forbidden_actions: string[];
  executes_automatically: false;
  packet_hash: string;
}

export interface AuroraSessionCreate {
  title: string;
  project_id?: string | null;
}

export interface AuroraContextCreate {
  kind: AuroraContextKind;
  content: string;
}

export interface AuroraDecisionCreate {
  title: string;
  rationale: string;
}

export interface AuroraTaskCreate {
  objective: string;
  acceptance_criteria: string[];
  risk: AuroraTaskRisk;
  sensitive_actions: AuroraSensitiveAction[];
}

export type AuroraArtifactKind = "commit" | "file" | "pr_draft" | "report" | "link";

export interface AuroraHandoffCreate {
  from_role: string;
  to_role: string;
  summary: string;
  next_steps: string[];
}

export interface AuroraArtifactCreate {
  task_id: string | null;
  kind: AuroraArtifactKind;
  label: string;
  uri: string;
}

/** Aprovação humana de uso único; `approval_token` vai só no cabeçalho de `execute`. */
export interface AuroraExecuteApproval {
  task_id: string;
  packet_hash: string;
  approval_token: string;
  header: string;
  expires_at: string;
}

export interface AuroraExecuteResult {
  task: AuroraSessionTask;
  run: AuroraSessionRun;
}
