/** Contratos do Estúdio de Prompt (`/api/aurora/studio`). Ver specs/features/estudio-prompt.spec.md. */

export type StudioInputMode = "text" | "voice";

export type StudioRoundStatus = "running" | "completed" | "failed" | "cancelled";

export type StudioFailureKind = "quota" | "auth" | "timeout" | "invalid_output" | "error";

export interface StudioSessionCreate {
  input_text: string;
  input_mode: StudioInputMode;
  project_id?: string | null;
  use_speckit?: boolean;
}

export interface StudioSessionCreated {
  session_id: string;
  round_id: string;
}

export interface StudioRoundCreate {
  instruction?: string;
  prompt_text?: string;
  /** `corp_adapt` (v2): só o Opus converte o prompt ao formato Corp; exige `project_id` Corp. */
  kind?: "revision" | "corp_adapt";
  project_id?: string;
}

export interface StudioRoundCreated {
  round_id: string;
}

export interface StudioApproveRequest {
  round_id: string;
  prompt_text: string;
}

export interface StudioApproved {
  prompt_hash: string;
}

/**
 * Item de apontamento. A spec só define os três grupos; cada item pode vir como
 * texto puro ou como objeto (texto, papel de origem, regra da rubrica).
 */
export type StudioRawFinding = string | Record<string, unknown>;

export interface StudioRawFindings {
  gaps?: StudioRawFinding[];
  risks?: StudioRawFinding[];
  open_questions?: StudioRawFinding[];
}

export interface StudioRawReviewer {
  role?: string;
  model?: string;
  status?: string;
  ok?: boolean;
  duration_ms?: number | null;
  tokens_in?: number | null;
  tokens_out?: number | null;
}

/** `GET /sessions/{id}/rounds/{rid}`. */
export interface StudioRoundDetail {
  round_no: number;
  status: StudioRoundStatus;
  prompt_text: string | null;
  prompt_hash: string | null;
  findings: StudioRawFindings | null;
  reviewers: StudioRawReviewer[] | null;
  assumptions: StudioRawFinding[] | null;
  duration_ms: number | null;
  failure_kind?: StudioFailureKind | null;
}

/** Apontamento normalizado para exibição. */
export interface StudioFinding {
  text: string;
  role: string | null;
  rule: string | null;
}

export interface StudioFindingGroups {
  gaps: StudioFinding[];
  risks: StudioFinding[];
  openQuestions: StudioFinding[];
  assumptions: StudioFinding[];
}

/** Trecho `[start, end)` do prompt que parece segredo (`secret_detected`); o valor nunca vem da API. */
export interface StudioSecretSpan {
  start: number;
  end: number;
}

export type StudioIde = "orca" | "vscode";

export interface StudioLaunchProject {
  id: string;
  name: string;
  group: string | null;
  restricted: boolean;
  default_ide: StudioIde;
  orca_available: boolean;
  orca_reason: string | null;
}

export interface StudioIdeOption {
  available: boolean;
  reason?: string | null;
  workspace?: string | null;
}

/** Atividade da sprint no Azure (somente leitura, título não confiável) oferecida como chip de US. */
export interface StudioUsCandidate {
  id: number;
  title: string;
  type: string;
  state: string;
}

/** `GET /sessions/{id}/launch-options`. */
export interface StudioLaunchOptions {
  project: StudioLaunchProject | null;
  suggested_projects: StudioLaunchProject[];
  projects: StudioLaunchProject[];
  default_ide: StudioIde | null;
  ides: { orca: StudioIdeOption; vscode: StudioIdeOption };
  requires_us_id: boolean;
  us_candidates: StudioUsCandidate[];
  execution_enabled: boolean;
  use_speckit: boolean;
  /** O prompt aprovado já foi escrito no modo Corp (rodada com projeto Corp ou `corp_adapt`). */
  approved_corp: boolean;
  prompt_hash: string;
}

export interface StudioLaunchPreviewRequest {
  project_id: string;
  ide: StudioIde;
  new_worktree: boolean;
  use_speckit: boolean;
  us_id?: number | null;
  use_workspace?: boolean;
}

export interface StudioLaunchPreviewBody {
  summary: string;
  project: StudioLaunchProject;
  ide: StudioIde;
  base_branch: string;
  branch_pattern: string;
  executor_model: string;
  prompt_hash: string;
  prompt_len: number;
  acceptance_criteria: string[];
  prohibitions: string[];
  use_speckit: boolean;
  warnings: string[];
  execution_enabled: boolean;
  command: string | null;
  use_workspace?: boolean;
  us_id?: number | null;
  /** v3: o lançamento no VS Code cria a worktree `branch_pattern` (base `base_branch`) e abre o VS Code nela. */
  new_worktree?: boolean;
}

/** `POST /sessions/{id}/launch/preview`. */
export interface StudioLaunchPreview {
  preview: StudioLaunchPreviewBody;
  launch_hash: string;
}

/** `POST /sessions/{id}/launch/orca`: cria a tarefa e despacha o pacote (não executa). */
export interface StudioLaunchOrca {
  task_id: string;
  packet_hash: string;
  project_id: string;
  branch: string;
  reused: boolean;
}

/** `POST /sessions/{id}/launch/vscode`: abre o projeto e pré-preenche o Claude Code (não envia a mensagem). */
export interface StudioLaunchVscode {
  status: string;
  launcher: string;
  project_id: string;
  target: "workspace" | "folder" | "worktree" | string;
  workspace: string | null;
  reused: boolean;
  /** v3: branch da worktree criada (ou reaproveitada) no lançamento com `new_worktree`. */
  branch?: string | null;
}
