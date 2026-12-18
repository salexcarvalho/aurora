export type Priority = "high" | "medium" | "low";
export type ProjectStatus = "active" | "planning" | "idea" | "mvp";
export type TaskStatus = "open" | "done";
export type AgentStatus = "OK" | "Atenção" | "Crítico" | "Pendente";

export interface Agent {
  id: string;
  name: string;
  role: string;
  color: string;
  enabled: boolean;
  order: number;
}

export interface AuthUser {
  id: string;
  email: string;
  name: string;
  active: boolean;
  permissions: string[];
}

export interface AuthResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: AuthUser;
}

export interface TTSEngineStatus {
  engine: string;
  healthy: boolean;
  voice: string;
}

export interface TTSStatus {
  enabled: boolean;
  engine: string;
  default_voice: string;
  profiles: Array<{
    agent_id: string;
    voice: string;
    rate: string;
    pitch: string;
  }>;
  cache_entries: number;
  problems: string[];
  /** Motor principal e reserva (Kokoro local / edge online); ausentes em backends antigos. */
  primary?: TTSEngineStatus;
  fallback?: TTSEngineStatus;
}

export interface STTStatus {
  enabled: boolean;
  available: boolean;
  engine: "faster-whisper" | "unavailable";
  model: string;
  device: string;
  compute_type: string;
  language: string;
  model_loaded: boolean;
  max_audio_bytes: number;
  max_concurrency: number;
  problems: string[];
}

export type AIProviderName = "openai" | "openrouter" | "anthropic" | "nvidia" | "compatible";

export interface AIProviderConfig {
  provider: AIProviderName;
  display_name: string;
  base_url: string;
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
  month_spend_usd: number;
  credential_configured: boolean;
  credential_hint: string | null;
  credential_source: "database" | "environment" | "none";
  config_error: string | null;
  circuit_open: boolean;
  circuit_retry_in_seconds: number;
}

export interface AIProviderProbe {
  ok: boolean;
  provider: AIProviderName;
  model: string;
  latency_ms: number;
  error_kind: string | null;
  message: string;
}

export interface Project {
  id: string;
  name: string;
  priority: Priority;
  status: ProjectStatus;
  next_action: string | null;
  /** Grupo do catálogo (ex.: "corp", "pessoal"); ausente em respostas antigas. */
  project_group?: string | null;
}

export interface LocalProject {
  id: string;
  name: string;
  root: string;
  relative_path: string;
  project_type: string;
  branch: string | null;
  modified_at: string;
  technologies: string[];
  documentation: string | null;
}

export interface LocalProjectCatalog {
  roots: string[];
  projects: LocalProject[];
}

export interface LocalProjectSummary {
  project: LocalProject;
  summary: string;
  summary_source: "documentation" | "metadata";
}

export interface UserToolShortcut {
  id: string;
  name: string;
  kind: "url" | "application";
  target: string;
  permission_code: string;
  risk: "external" | "state";
  created_at: string;
  updated_at: string;
}

export interface Task {
  id: string;
  project_id: string | null;
  project_name: string | null;
  title: string;
  description: string;
  start_date: string;
  end_date: string;
  requester_user_id: string | null;
  assignee_user_id: string | null;
  assignee_agent_id: string | null;
  priority: Priority;
  status: TaskStatus;
}

export interface AgentMemory {
  id: string;
  agent_id: string | null;
  project_id: string | null;
  user_id: string | null;
  memory_type: "short_term" | "working" | "long_term" | "project" | "user" | "agent";
  scope: "agent" | "global" | "user" | "project";
  content: string;
  summary: string | null;
  tags: string[];
  importance: number;
  active: boolean;
  source_type: string | null;
  source_id: string | null;
  tokens_estimate: number;
  access_count: number;
  compressed_count: number;
  last_accessed_at: string | null;
  expires_at: string | null;
  created_by_user_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface BriefingMessage {
  agent_id: string;
  order: number;
  status: AgentStatus;
  summary: string;
  suggested_actions: string[];
  duration_ms: number | null;
  error_type: string | null;
}

export interface Briefing {
  id: string;
  status: "queued" | "running" | "completed" | "error" | "cancelled";
  mode: "full" | "feedback" | "chat";
  checkpoint: string;
  attempt_count: number;
  last_event_sequence: number;
  error_type: string | null;
  user_command: string | null;
  consolidation: string | null;
  report_id: string | null;
  messages: BriefingMessage[];
}

export interface Report {
  id: string;
  kind: string;
  date: string;
  markdown: string;
  path: string | null;
}

export type IntegrationProvider = "google" | "microsoft";
export type EmailBucket = "acao" | "info" | "ruido";

export interface IntegrationAccount {
  id: string;
  provider: IntegrationProvider;
  email: string;
  display_name: string;
  color: string;
  capabilities_json: Array<"mail" | "calendar">;
  status: string;
  error_code: string | null;
  error_message: string | null;
  ai_triage_enabled: boolean;
  sync_interval_minutes: number;
  last_sync_at: string | null;
  next_sync_at: string | null;
}

export interface IntegrationProviderStatus {
  google: { configured: boolean; capabilities: string[] };
  microsoft: { configured: boolean; capabilities: string[] };
}

export interface IntegrationSyncResult {
  account_id: string;
  status: string;
  messages: number;
  events: number;
  error_code: string | null;
  message: string;
}

export interface EmailMessage {
  id: string;
  account_id: string;
  sender_name: string;
  sender_address: string;
  subject: string;
  received_at: string;
  snippet: string;
  is_read: boolean;
  bucket: EmailBucket | null;
  summary: string | null;
  triage_source: "ai" | "local" | null;
  resolved_at: string | null;
}

export interface CalendarEvent {
  id: string;
  account_id: string;
  calendar_name: string;
  calendar_color: string;
  title: string;
  location: string | null;
  starts_at: string;
  ends_at: string;
  all_day: boolean;
  status: string;
  web_url: string | null;
}

export interface NewsTopic {
  id: string;
  query: string;
  display_name: string;
  language: string;
  region: string;
  color: string;
  enabled: boolean;
  max_headlines: number;
  last_sync_at: string | null;
}

export interface NewsItem {
  id: string;
  topic_id: string;
  title: string;
  source: string;
  url: string;
  published_at: string | null;
}

export type RadarImpact = "alto" | "medio" | "baixo";
export type RadarCategory =
  "lancamento" | "mercado" | "pesquisa" | "regulacao" | "ferramenta-dev" | "seguranca";

export interface RadarSource {
  name: string;
  url: string;
}

export interface RadarItem {
  rank: number | null;
  title: string;
  summary: string;
  why_it_matters: string;
  // Strings livres no backend (tolerante a valores novos do cron).
  category: RadarCategory | string | null;
  impact: RadarImpact | string | null;
  companies: string[];
  relevance: string[];
  published_at: string | null;
  sources: RadarSource[];
}

export interface RadarReport {
  schema_version: string;
  date: string;
  generated_at: string | null;
  headline: string;
  items: RadarItem[];
  market_pulse: string[];
  watchlist: string[];
  content_angle: string | null;
}

export interface RadarReportSummary {
  date: string;
  headline: string;
  items_count: number;
}

export interface PersonalSettings {
  timezone: string;
  weather_city: string | null;
  digest_auto: boolean;
  digest_speak: boolean;
  digest_length: "short" | "medium";
}

export interface DailyDigest {
  id: string;
  digest_date: string;
  content: string;
  source: "ai" | "local";
  created_at: string;
}

export interface PersonalSummary {
  action_emails: number;
  headlines: number;
  next_event: CalendarEvent | null;
}

export type AgentState = "ok" | "stale" | "error" | "idle" | "off";

export interface AgentRunAction {
  url: string;
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: Record<string, unknown> | null;
}

export interface AgentEntry {
  id: string;
  nome: string;
  icon: string;
  faz: string;
  every_min: number | null;
  last: string | null;
  age_min: number | null;
  next_in_min: number | null;
  phase: number | null;
  state: AgentState;
  metric: string | null;
  detail: string;
  run: AgentRunAction | null;
  arquivo: string;
}

export interface AgentResumo {
  total: number;
  ok: number;
  atencao: number;
  off: number;
  pior: string | null;
}

export interface AgentSnapshot {
  ok: boolean;
  now: string;
  agents: AgentEntry[];
  resumo: AgentResumo;
}

export interface ExternalObsidianStatus {
  configured: boolean;
  available: boolean;
  read_only: boolean;
  name: string | null;
  notes: number;
  truncated: boolean;
  message: string;
}

export interface LatencyStats {
  count: number;
  avg_ms: number;
  p50_ms: number;
  p95_ms: number;
  p99_ms: number;
  max_ms: number;
}

export interface AgentLatency extends LatencyStats {
  agent_id: string;
}

export interface ModelLatency extends LatencyStats {
  model: string;
  success_rate: number;
}

export interface ToolLatency extends LatencyStats {
  tool_id: string;
  success_rate: number;
}

export interface CacheStats {
  hits: number;
  misses: number;
  hit_rate: number;
}

export interface TokenStats {
  input_est: number;
  output_est: number;
  avg_context_chars: number;
  input_actual?: number;
  output_actual?: number;
}

export interface PerformanceReport {
  before: Record<string, string>;
  after: Record<string, string>;
  quality_guardrails?: Record<string, string> | string[];
  current: {
    agents: AgentLatency[];
    llm: {
      by_model: ModelLatency[];
      cache: CacheStats;
      tokens: TokenStats;
      cost_usd: number;
    };
    tools: { by_tool: ToolLatency[] };
    persisted?: {
      llm?: { by_model: ModelLatency[]; cache: CacheStats; tokens: TokenStats };
      tools?: { by_tool: ToolLatency[] };
    };
  };
}

// Aurora · Cérebro Claude (GET /api/aurora/brain/status). A chave nunca vem:
// só `anthropic_key_configured`.
export type AuroraRole = "chief" | "agent" | "consolidation" | "fast";

export interface AuroraBudget {
  month: string;
  spent_usd: number;
  budget_usd: number;
  pct: number;
  degraded: boolean;
  blocked: boolean;
  next_threshold: number | null;
  fired_thresholds: number[];
  thresholds: number[];
  degrade_pct: number;
}

export type AuroraBrainProviderConfigured = "claude_cli" | "anthropic_api" | "auto";
export type AuroraBrainProviderActive = "claude_cli" | "anthropic_api" | "host_cli";

export interface AuroraBrainProvider {
  configured: AuroraBrainProviderConfigured;
  active: AuroraBrainProviderActive | null;
  fallback_reason: string | null;
}

export interface AuroraBrainSubscription {
  token_configured: boolean;
  cli_installed: boolean;
  cli_version: string | null;
  connected: boolean;
  checked_at: string | null;
  message: string;
}

export interface AuroraProviderUsage {
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
}

export interface AuroraBrainStatus {
  provider_active: string;
  provider_order: string[];
  anthropic_active: boolean;
  anthropic_key_configured: boolean;
  models: Record<AuroraRole, string>;
  prompt_caching: boolean;
  tool_max_iterations: number;
  budget: AuroraBudget;
  usage_month: {
    api_calls?: number;
    api_cost_usd?: number;
    anthropic_api_calls?: number;
    cli_calls?: number;
    cli_cost_usd?: number;
  };
  cli: { agent: string; enabled: boolean; available: boolean; via: string };
  // Campos novos (opcionais para tolerar backend antigo).
  brain_provider?: AuroraBrainProvider;
  subscription?: AuroraBrainSubscription;
  usage_by_provider?: Record<string, AuroraProviderUsage>;
}

export interface AuroraBrainTest {
  ok: boolean;
  provider: string;
  model: string;
  source: "claude_cli" | "api" | "cli" | null;
  fallback_reason?: string | null;
  degraded: boolean;
  latency_ms: number;
  iterations: number;
  tool_calls: string[];
  input_tokens: number | null;
  output_tokens: number | null;
  cache_read_tokens: number | null;
  cache_write_tokens: number | null;
  cost_usd: number | null;
  text: string;
  error_kind: string | null;
  message: string;
}
