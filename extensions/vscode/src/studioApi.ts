// Cliente do Estúdio (Fase 2): lista de sessões, opções, prévia e entrega.
// Só caminhos de /api/aurora/studio (a lista permitida do HttpClient já cobre o prefixo). Toda resposta é validada
// campo a campo; o corpo cru nunca entra em erro ou log. `launchText` (o prompt) só existe na resposta da entrega e
// segue direto para o mecanismo de entrega: não é gravado, logado nem copiado.
import type { HttpClient } from "./http";

const STUDIO = "/api/aurora/studio";
const SESSION_ID = /^[A-Za-z0-9_-]{1,64}$/;
const MIN_US_ID = 1;
const MAX_US_ID = 99_999_999;
const UNAUTHORIZED = 401;

export type StudioErrorCode =
  | "bad_response"
  | "bad_session_id"
  | "unauthorized"
  | "forbidden"
  | "not_found"
  | "validation"
  | "server"
  | (string & Record<never, never>);

/** `code` vem do backend (`detail.code`, ex.: "approval_required") ou de um código local; sem corpo nem mensagem. */
export class StudioApiError extends Error {
  constructor(
    readonly code: StudioErrorCode,
    readonly status: number,
  ) {
    super(`Falha do Estúdio: ${code}`);
    this.name = "StudioApiError";
  }
}

export interface StudioAuth {
  ensureAccessToken(): Promise<string>;
  /** Descarta o access token em memória, forçando um refresh na próxima chamada. */
  dropMemory(): void;
}

export interface SessionSummary {
  readonly id: string;
  readonly title: string;
  readonly status: string;
  readonly rounds: number;
  readonly lastRoundStatus: string | null;
  readonly approved: boolean;
  readonly updatedAt: string;
}

export interface SessionLaunch {
  readonly ide: string;
  readonly projectId: string;
  readonly confirmedAt: string;
}

export interface SessionDetail extends SessionSummary {
  readonly projectId: string | null;
  readonly approvedRound: number | null;
  readonly launch: SessionLaunch | null;
}

export interface LaunchProject {
  readonly id: string;
  readonly name: string;
  readonly group: string | null;
  readonly restricted: boolean;
}

export interface UsCandidate {
  readonly id: number;
  readonly title: string;
}

export interface LaunchOptions {
  readonly currentProject: LaunchProject | null;
  readonly suggested: readonly LaunchProject[];
  readonly projects: readonly LaunchProject[];
  readonly usCandidates: readonly UsCandidate[];
  readonly executionEnabled: boolean;
  readonly useSpeckit: boolean;
}

export interface LaunchPreviewRequest {
  readonly projectId: string;
  readonly useSpeckit: boolean;
  readonly usId: number | null;
}

export interface LaunchPreview {
  readonly launchHash: string;
  readonly projectName: string;
  readonly promptHash: string;
  readonly promptLen: number;
  readonly command: string | null;
  readonly prohibitions: readonly string[];
  readonly warnings: readonly string[];
  readonly executionEnabled: boolean;
}

export interface LaunchDelivery {
  readonly reused: boolean;
  readonly launchText: string;
}

type Json = Record<string, unknown>;

function isJson(value: unknown): value is Json {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function badResponse(): StudioApiError {
  return new StudioApiError("bad_response", 200);
}

function asString(value: unknown): string {
  if (typeof value !== "string") {
    throw badResponse();
  }
  return value;
}

function asNullableString(value: unknown): string | null {
  return value === null || value === undefined ? null : asString(value);
}

function asBool(value: unknown): boolean {
  if (typeof value !== "boolean") {
    throw badResponse();
  }
  return value;
}

function asCount(value: unknown): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < 0) {
    throw badResponse();
  }
  return value;
}

function asObject(value: unknown): Json {
  if (!isJson(value)) {
    throw badResponse();
  }
  return value;
}

function asArray(value: unknown): unknown[] {
  if (!Array.isArray(value)) {
    throw badResponse();
  }
  return value;
}

function strings(value: unknown): string[] {
  return asArray(value).map(asString);
}

export function parseSummary(raw: unknown): SessionSummary {
  const data = asObject(raw);
  return {
    id: asString(data["id"]),
    title: asString(data["title"]),
    status: asString(data["status"]),
    rounds: asCount(data["rounds"]),
    lastRoundStatus: asNullableString(data["last_round_status"]),
    approved: asBool(data["approved"]),
    updatedAt: asString(data["updated_at"]),
  };
}

function parseLaunch(raw: unknown): SessionLaunch | null {
  if (raw === null || raw === undefined) {
    return null;
  }
  const data = asObject(raw);
  return {
    ide: asString(data["ide"]),
    projectId: asNullableString(data["project_id"]) ?? "",
    confirmedAt: asString(data["confirmed_at"]),
  };
}

function parseApprovedRound(raw: unknown): number | null {
  return raw === null || raw === undefined ? null : asCount(asObject(raw)["round_no"]);
}

export function parseDetail(raw: unknown): SessionDetail {
  const data = asObject(raw);
  const rounds = asArray(data["rounds"]);
  const approvedRound = parseApprovedRound(data["approved"]);
  const lastRound = rounds.length > 0 ? asObject(rounds[rounds.length - 1]) : undefined;
  return {
    id: asString(data["id"]),
    title: asString(data["title"]),
    status: asString(data["status"]),
    rounds: rounds.length,
    lastRoundStatus: lastRound ? asString(lastRound["status"]) : null,
    approved: approvedRound !== null,
    updatedAt: asString(data["updated_at"]),
    projectId: asNullableString(data["project_id"]),
    approvedRound,
    launch: parseLaunch(data["launch"]),
  };
}

function parseProject(raw: unknown): LaunchProject {
  const data = asObject(raw);
  return {
    id: asString(data["id"]),
    name: asString(data["name"]),
    group: asNullableString(data["group"]),
    restricted: asBool(data["restricted"]),
  };
}

function isUsId(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= MIN_US_ID && value <= MAX_US_ID;
}

function parseCandidate(raw: unknown): UsCandidate | undefined {
  const data = asObject(raw);
  const id = data["id"];
  if (!isUsId(id)) {
    return undefined;
  }
  return { id, title: asString(data["title"]) };
}

export function parseOptions(raw: unknown): LaunchOptions {
  const data = asObject(raw);
  const project = data["project"];
  return {
    currentProject: project === null || project === undefined ? null : parseProject(project),
    suggested: asArray(data["suggested_projects"]).map(parseProject),
    projects: asArray(data["projects"]).map(parseProject),
    usCandidates: asArray(data["us_candidates"]).flatMap((item) => parseCandidate(item) ?? []),
    executionEnabled: asBool(data["execution_enabled"]),
    useSpeckit: asBool(data["use_speckit"]),
  };
}

/**
 * Sinal de capacidade: só o backend com `delivery="extension"` devolve `delivery_supported: true` na prévia. Sem ele a
 * extensão não envia `confirmed: true` (um backend antigo ignora `delivery` e abre o VS Code pelo host agent).
 */
export function parsePreview(raw: unknown): LaunchPreview {
  const data = asObject(raw);
  if (data["delivery_supported"] !== true) {
    throw new StudioApiError("incompatible_backend", 200);
  }
  const body = asObject(data["preview"]);
  return {
    launchHash: asString(data["launch_hash"]),
    projectName: asString(asObject(body["project"])["name"]),
    promptHash: asString(body["prompt_hash"]),
    promptLen: asCount(body["prompt_len"]),
    command: asNullableString(body["command"]),
    prohibitions: strings(body["prohibitions"]),
    warnings: strings(body["warnings"]),
    executionEnabled: asBool(body["execution_enabled"]),
  };
}

/** Exige `delivery="extension"` e `launch_text`: um backend antigo ignora o campo e abriria o VS Code pelo host. */
export function parseDelivery(raw: unknown): LaunchDelivery {
  const data = asObject(raw);
  if (data["delivery"] !== "extension") {
    throw new StudioApiError("incompatible_backend", 200);
  }
  const launchText = asString(data["launch_text"]);
  if (launchText === "") {
    throw badResponse();
  }
  return { reused: asBool(data["reused"]), launchText };
}

function codeOf(status: number, body: unknown): StudioErrorCode {
  const detail = isJson(body) ? body["detail"] : undefined;
  const code = isJson(detail) ? detail["code"] : undefined;
  if (typeof code === "string" && /^[a-z0-9_]{1,64}$/.test(code)) {
    return code;
  }
  if (status === 401) return "unauthorized";
  if (status === 403) return "forbidden";
  if (status === 404) return "not_found";
  if (status === 422) return "validation";
  return status >= 500 ? "server" : `http_${status}`;
}

async function failure(response: Response): Promise<StudioApiError> {
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    body = undefined;
  }
  return new StudioApiError(codeOf(response.status, body), response.status);
}

export class StudioApi {
  constructor(
    private readonly http: HttpClient,
    private readonly auth: StudioAuth,
  ) {}

  async listSessions(): Promise<SessionSummary[]> {
    return asArray(await this.call("GET", `${STUDIO}/sessions`)).map(parseSummary);
  }

  async getSession(id: string): Promise<SessionDetail> {
    return parseDetail(await this.call("GET", sessionPath(id)));
  }

  async launchOptions(id: string): Promise<LaunchOptions> {
    return parseOptions(await this.call("GET", `${sessionPath(id)}/launch-options`));
  }

  /** A extensão entrega só na janela atual: nunca pede worktree nova nem `use_workspace` (Fase 2). */
  async preview(id: string, request: LaunchPreviewRequest): Promise<LaunchPreview> {
    // Defesa em profundidade: a mesma faixa do backend (1 a 99999999), antes de qualquer chamada de rede.
    if (request.usId !== null && !isUsId(request.usId)) {
      throw new StudioApiError("validation", 0);
    }
    const json = {
      project_id: request.projectId,
      ide: "vscode",
      new_worktree: false,
      use_speckit: request.useSpeckit,
      us_id: request.usId,
      use_workspace: false,
    };
    return parsePreview(await this.call("POST", `${sessionPath(id)}/launch/preview`, json));
  }

  /** `confirmed: true` só é enviado depois do clique humano no modal; quem chama garante isso. */
  async deliver(id: string, launchHash: string): Promise<LaunchDelivery> {
    const json = { launch_hash: launchHash, confirmed: true, delivery: "extension" };
    return parseDelivery(await this.call("POST", `${sessionPath(id)}/launch/vscode`, json));
  }

  private async call(method: "GET" | "POST", target: string, json?: unknown): Promise<unknown> {
    let response = await this.send(method, target, json);
    if (response.status === UNAUTHORIZED) {
      // Access token revogado antes de expirar: um único refresh e uma nova tentativa.
      this.auth.dropMemory();
      response = await this.send(method, target, json);
    }
    if (!response.ok) {
      throw await failure(response);
    }
    try {
      return await response.json();
    } catch {
      throw badResponse();
    }
  }

  private async send(method: "GET" | "POST", target: string, json?: unknown): Promise<Response> {
    const accessToken = await this.auth.ensureAccessToken();
    return this.http.request(target, json === undefined ? { method, accessToken } : { method, accessToken, json });
  }
}

function sessionPath(id: string): string {
  if (!SESSION_ID.test(id)) {
    throw new StudioApiError("bad_session_id", 0);
  }
  return `${STUDIO}/sessions/${id}`;
}
