// Autenticação (D-01 = A): login JWT + refresh opaco de uso único guardado só
// no SecretStorage. O access token fica apenas em memória.
//
// Concorrência entre janelas (refresh de uso único): antes de renovar lê-se o
// segredo; se o backend recusar (401), espera-se a outra janela gravar o novo
// valor e tenta-se mais uma vez com ele. Dentro da janela, uma única renovação
// por vez (single-flight). Nunca se registra token, cookie ou senha.
import { HttpClient, HttpError } from "./http";
import { originOf } from "./baseUrl";
import type { SafeLogger } from "./log";

export const REFRESH_SECRET_KEY = "aurora.studio.refreshToken";
export const REFRESH_COOKIE_NAME = "aurora.refresh_token";

const EXPIRY_SKEW_MS = 60_000;
const COOKIE_VALUE = /^[A-Za-z0-9_.~+/=-]{16,512}$/;

export interface SecretStore {
  get(key: string): PromiseLike<string | undefined>;
  store(key: string, value: string): PromiseLike<void>;
  delete(key: string): PromiseLike<void>;
}

export type AuthErrorCode =
  | "invalid_credentials"
  | "signed_out"
  | "session_expired"
  | "origin_mismatch"
  | "bad_response"
  | "server_error";

export class AuthError extends Error {
  constructor(readonly code: AuthErrorCode) {
    super(`Falha de autenticação: ${code}`);
    this.name = "AuthError";
  }
}

export interface AuthUser {
  readonly name: string;
  readonly email: string;
}

interface Session {
  readonly accessToken: string;
  readonly expiresAt: number;
  readonly user: AuthUser;
}

interface StoredRecord {
  readonly v: 1;
  readonly origin: string;
  readonly token: string;
}

export interface AuthDeps {
  readonly http: HttpClient;
  readonly secrets: SecretStore;
  readonly getBaseUrl: () => string;
  readonly log: SafeLogger;
  readonly now?: () => number;
  readonly sleep?: (ms: number) => Promise<void>;
  /** Tentativas de reler o segredo à espera da rotação feita por outra janela. */
  readonly rotationPolls?: number;
  readonly rotationPollMs?: number;
}

/** Extrai o valor do cookie de refresh dos cabeçalhos Set-Cookie (ou undefined). */
export function extractRefreshCookie(setCookies: readonly string[]): string | undefined {
  const prefix = `${REFRESH_COOKIE_NAME}=`;
  for (const entry of setCookies) {
    if (!entry.startsWith(prefix)) {
      continue;
    }
    const end = entry.indexOf(";");
    const value = entry.slice(prefix.length, end === -1 ? undefined : end).trim();
    return COOKIE_VALUE.test(value) ? value : undefined;
  }
  return undefined;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function parseTokenResponse(data: unknown, now: number): Session {
  if (!isRecord(data) || !isRecord(data["user"])) {
    throw new AuthError("bad_response");
  }
  const { access_token: accessToken, expires_in: expiresIn } = data;
  const { name, email } = data["user"];
  if (
    typeof accessToken !== "string" ||
    accessToken === "" ||
    typeof expiresIn !== "number" ||
    !Number.isFinite(expiresIn) ||
    expiresIn <= 0 ||
    typeof name !== "string" ||
    typeof email !== "string"
  ) {
    throw new AuthError("bad_response");
  }
  return { accessToken, expiresAt: now + expiresIn * 1000, user: { name, email } };
}

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    throw new AuthError("bad_response");
  }
}

export class AuthService {
  private session: Session | undefined;
  private inflight: Promise<Session> | undefined;
  private readonly listeners = new Set<() => void>();
  private readonly now: () => number;
  private readonly sleep: (ms: number) => Promise<void>;

  constructor(private readonly deps: AuthDeps) {
    this.now = deps.now ?? (() => Date.now());
    this.sleep = deps.sleep ?? ((ms) => new Promise((resolve) => setTimeout(resolve, ms)));
  }

  get user(): AuthUser | undefined {
    return this.session?.user;
  }

  onDidChange(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  /**
   * `expectedOrigin` (opcional) é a origem mostrada ao usuário no prompt: se
   * aurora.baseUrl mudou desde então, o login é recusado antes de enviar a senha.
   */
  async login(email: string, password: string, expectedOrigin?: string): Promise<AuthUser> {
    const started = this.now();
    const origin = this.currentOrigin();
    if (expectedOrigin !== undefined && expectedOrigin !== origin) {
      throw new AuthError("origin_mismatch");
    }
    const response = await this.deps.http.request("/api/auth/login", {
      method: "POST",
      json: { email: email.trim(), password },
    });
    if (response.status === 401) {
      this.deps.log.info("auth.login.denied", { status: 401 });
      throw new AuthError("invalid_credentials");
    }
    if (!response.ok) {
      this.deps.log.info("auth.login.failed", { status: response.status });
      throw new AuthError("server_error");
    }
    const session = parseTokenResponse(await readJson(response), this.now());
    const refresh = extractRefreshCookie(response.headers.getSetCookie());
    if (!refresh) {
      throw new AuthError("bad_response");
    }
    this.assertSameOrigin(origin, "auth.login.origin_changed");
    await this.writeRecord(refresh, origin);
    this.setSession(session);
    this.deps.log.info("auth.login.ok", { status: response.status, durationMs: this.now() - started });
    return session.user;
  }

  /** Restaura a sessão a partir do segredo guardado. Lança se não houver ou expirou. */
  async restore(): Promise<AuthUser> {
    return (await this.ensureSession()).user;
  }

  async ensureAccessToken(): Promise<string> {
    return (await this.ensureSession()).accessToken;
  }

  /** Revoga no backend (se possível) e apaga o segredo local sempre. */
  async logout(): Promise<{ revoked: boolean }> {
    let revoked = false;
    try {
      const accessToken = await this.ensureAccessToken();
      const record = await this.readRecord();
      if (record) {
        const response = await this.deps.http.request("/api/auth/logout", {
          method: "POST",
          accessToken,
          cookie: `${REFRESH_COOKIE_NAME}=${record.token}`,
        });
        revoked = response.status === 204 || response.ok;
      }
    } catch {
      revoked = false;
    }
    await this.deps.secrets.delete(REFRESH_SECRET_KEY);
    this.setSession(undefined);
    this.deps.log.info("auth.logout", { revoked });
    return { revoked };
  }

  /** Descarta só o estado em memória (ex.: aurora.baseUrl mudou). */
  dropMemory(): void {
    this.setSession(undefined);
  }

  private setSession(session: Session | undefined): void {
    this.session = session;
    for (const listener of this.listeners) {
      listener();
    }
  }

  private async ensureSession(): Promise<Session> {
    const current = this.session;
    if (current && this.now() < current.expiresAt - EXPIRY_SKEW_MS) {
      return current;
    }
    this.inflight ??= this.refresh().finally(() => {
      this.inflight = undefined;
    });
    return this.inflight;
  }

  private async refresh(): Promise<Session> {
    const started = this.now();
    const origin = this.currentOrigin();
    const record = await this.readRecord(origin);
    if (!record) {
      this.setSession(undefined);
      throw new AuthError("signed_out");
    }
    let usedToken = record.token;
    let response = await this.postRefresh(usedToken, origin);
    if (response.status === 401) {
      const rotated = await this.waitForRotation(usedToken, origin);
      if (rotated) {
        usedToken = rotated;
        response = await this.postRefresh(usedToken, origin);
      }
    }
    if (response.status === 401) {
      await this.clearIfUnchanged(usedToken);
      this.setSession(undefined);
      this.deps.log.info("auth.refresh.expired", { status: 401 });
      throw new AuthError("session_expired");
    }
    if (!response.ok) {
      this.deps.log.info("auth.refresh.failed", { status: response.status });
      throw new AuthError("server_error");
    }
    return this.acceptRefresh(response, started, origin);
  }

  private async acceptRefresh(response: Response, started: number, origin: string): Promise<Session> {
    const session = parseTokenResponse(await readJson(response), this.now());
    const next = extractRefreshCookie(response.headers.getSetCookie());
    if (!next) {
      throw new AuthError("bad_response");
    }
    // Se a origem mudou durante a requisição, o resultado é descartado: gravar
    // etiquetaria o token com a origem errada. Sem gravar não há vazamento.
    this.assertSameOrigin(origin, "auth.refresh.origin_changed");
    // Grava o novo valor imediatamente: o antigo já foi revogado no backend.
    await this.writeRecord(next, origin);
    this.setSession(session);
    this.deps.log.info("auth.refresh.ok", { status: response.status, durationMs: this.now() - started });
    return session;
  }

  private postRefresh(token: string, origin: string): Promise<Response> {
    // Sem await entre a checagem e o início da requisição: o cookie só sai para a origem do segredo.
    this.assertSameOrigin(origin, "auth.refresh.origin_changed");
    return this.deps.http.request("/api/auth/refresh", {
      method: "POST",
      cookie: `${REFRESH_COOKIE_NAME}=${token}`,
    });
  }

  /** Relê o segredo algumas vezes; devolve o valor novo se outra janela rotacionou. */
  private async waitForRotation(previous: string, origin: string): Promise<string | undefined> {
    const polls = this.deps.rotationPolls ?? 4;
    const gap = this.deps.rotationPollMs ?? 300;
    for (let attempt = 0; attempt < polls; attempt += 1) {
      if (attempt > 0) {
        await this.sleep(gap);
      }
      const record = await this.readRecord(origin);
      if (record && record.token !== previous) {
        this.deps.log.info("auth.refresh.rotated_elsewhere");
        return record.token;
      }
    }
    return undefined;
  }

  /**
   * Apaga o segredo só se ainda for o que usamos. Relê imediatamente antes do
   * delete e só apaga se o conteúdo bruto for idêntico ao já validado. Limite
   * residual: o SecretStorage não tem compare-and-delete, então uma gravação de
   * outra janela entre esta releitura e o delete ainda pode ser perdida; nesse
   * caso o usuário apenas entra de novo.
   */
  private async clearIfUnchanged(token: string): Promise<void> {
    const raw = await this.deps.secrets.get(REFRESH_SECRET_KEY);
    if (raw === undefined) {
      return;
    }
    const record = parseRecord(raw);
    if (record && record.token !== token) {
      return;
    }
    if ((await this.deps.secrets.get(REFRESH_SECRET_KEY)) === raw) {
      await this.deps.secrets.delete(REFRESH_SECRET_KEY);
    }
  }

  private async writeRecord(token: string, origin: string): Promise<void> {
    const record: StoredRecord = { v: 1, origin, token };
    await this.deps.secrets.store(REFRESH_SECRET_KEY, JSON.stringify(record));
  }

  private currentOrigin(): string {
    try {
      return originOf(this.deps.getBaseUrl());
    } catch {
      throw new HttpError("bad_base_url");
    }
  }

  private assertSameOrigin(origin: string, event: string): void {
    if (this.currentOrigin() !== origin) {
      this.deps.log.info(event);
      throw new AuthError("origin_mismatch");
    }
  }

  /** Lê o segredo; um segredo de outra origem nunca é usado (evita enviar o token a outro host). */
  private async readRecord(origin: string = this.currentOrigin()): Promise<StoredRecord | undefined> {
    const raw = await this.deps.secrets.get(REFRESH_SECRET_KEY);
    if (!raw) {
      return undefined;
    }
    const record = parseRecord(raw);
    if (!record) {
      return undefined;
    }
    if (record.origin !== origin) {
      throw new AuthError("origin_mismatch");
    }
    return record;
  }
}

function parseRecord(raw: string): StoredRecord | undefined {
  try {
    const data: unknown = JSON.parse(raw);
    if (
      isRecord(data) &&
      data["v"] === 1 &&
      typeof data["origin"] === "string" &&
      typeof data["token"] === "string" &&
      COOKIE_VALUE.test(data["token"])
    ) {
      return { v: 1, origin: data["origin"], token: data["token"] };
    }
  } catch {
    return undefined;
  }
  return undefined;
}
