// Cliente HTTP da extensão. Regras (AC2):
//  - só o host configurado (aurora.baseUrl, já validada: loopback ou https);
//  - só caminhos da lista permitida, recusados antes de sair;
//  - nunca segue redirect para outra origem nem para caminho fora da lista;
//  - cabeçalho de cliente informativo (X-Aurora-Client);
//  - mensagens de erro sem corpo de resposta, sem URL com query e sem token.
import { parseBaseUrl } from "./baseUrl";

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export type HttpErrorCode = "path_not_allowed" | "redirect_blocked" | "network" | "timeout" | "bad_base_url";

export class HttpError extends Error {
  constructor(readonly code: HttpErrorCode) {
    super(`Falha de HTTP: ${code}`);
    this.name = "HttpError";
  }
}

export interface RequestOptions {
  readonly method?: "GET" | "POST";
  readonly accessToken?: string;
  readonly cookie?: string;
  readonly json?: unknown;
  readonly signal?: AbortSignal;
}

export interface HttpClientDeps {
  readonly getBaseUrl: () => string;
  readonly clientVersion: string;
  readonly fetchImpl?: FetchLike;
  readonly timeoutMs?: number;
}

export const CLIENT_HEADER = "X-Aurora-Client";
const MAX_REDIRECTS = 3;
const DEFAULT_TIMEOUT_MS = 15_000;
const AUTH_PATHS: ReadonlySet<string> = new Set([
  "/api/auth/login",
  "/api/auth/refresh",
  "/api/auth/logout",
  "/api/auth/me",
]);
const STUDIO_PREFIX = "/api/aurora/studio";
// "\t", "\n" e "\r" também: o parser de URL os remove em silêncio (".\t." viraria "..").
const FORBIDDEN_RAW = ["\\", "..", "//", "%2e", "%2f", "%5c", "%00", "\t", "\n", "\r"];

/** Lista permitida: /api/auth/{login,refresh,logout,me} e /api/aurora/studio[/...]. */
export function isAllowedPath(pathname: string): boolean {
  return AUTH_PATHS.has(pathname) || pathname === STUDIO_PREFIX || pathname.startsWith(`${STUDIO_PREFIX}/`);
}

function rawPathOf(target: string): string {
  const cut = target.search(/[?#]/);
  return cut === -1 ? target : target.slice(0, cut);
}

function resolveTarget(base: URL, target: string): URL {
  const rawPath = rawPathOf(target);
  const lower = rawPath.toLowerCase();
  if (!rawPath.startsWith("/") || FORBIDDEN_RAW.some((bad) => lower.includes(bad))) {
    throw new HttpError("path_not_allowed");
  }
  const url = new URL(target, base);
  if (url.origin !== base.origin || !isAllowedPath(url.pathname)) {
    throw new HttpError("path_not_allowed");
  }
  return url;
}

function buildHeaders(version: string, options: RequestOptions): Headers {
  const headers = new Headers({ Accept: "application/json", [CLIENT_HEADER]: `vscode/${version}` });
  if (options.json !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  if (options.accessToken) {
    headers.set("Authorization", `Bearer ${options.accessToken}`);
  }
  if (options.cookie) {
    headers.set("Cookie", options.cookie);
  }
  return headers;
}

function signalFor(options: RequestOptions, timeoutMs: number): AbortSignal {
  const timeout = AbortSignal.timeout(timeoutMs);
  return options.signal ? AbortSignal.any([options.signal, timeout]) : timeout;
}

function isRedirect(status: number): boolean {
  return status >= 300 && status < 400;
}

export class HttpClient {
  private readonly fetchImpl: FetchLike;
  private readonly timeoutMs: number;

  constructor(private readonly deps: HttpClientDeps) {
    this.fetchImpl = deps.fetchImpl ?? ((input, init) => fetch(input, init));
    this.timeoutMs = deps.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  }

  private base(): URL {
    try {
      return parseBaseUrl(this.deps.getBaseUrl());
    } catch {
      throw new HttpError("bad_base_url");
    }
  }

  /** `target` é caminho absoluto com query opcional (ex.: "/api/aurora/studio/sessions?limit=20"). */
  async request(target: string, options: RequestOptions = {}): Promise<Response> {
    const base = this.base();
    let url = resolveTarget(base, target);
    const method = options.method ?? "GET";
    const init: RequestInit = {
      method,
      headers: buildHeaders(this.deps.clientVersion, options),
      redirect: "manual",
      signal: signalFor(options, this.timeoutMs),
    };
    if (options.json !== undefined) {
      init.body = JSON.stringify(options.json);
    }
    for (let hop = 0; hop <= MAX_REDIRECTS; hop += 1) {
      const response = await this.send(url, init);
      if (!isRedirect(response.status)) {
        return response;
      }
      await response.body?.cancel();
      url = this.nextHop(base, url, response, method, hop);
    }
    throw new HttpError("redirect_blocked");
  }

  private nextHop(base: URL, current: URL, response: Response, method: string, hop: number): URL {
    const location = response.headers.get("location");
    if (method !== "GET" || !location || hop >= MAX_REDIRECTS) {
      throw new HttpError("redirect_blocked");
    }
    try {
      const next = new URL(location, current);
      if (next.origin !== base.origin) {
        throw new HttpError("redirect_blocked");
      }
      return resolveTarget(base, `${next.pathname}${next.search}`);
    } catch {
      throw new HttpError("redirect_blocked");
    }
  }

  private async send(url: URL, init: RequestInit): Promise<Response> {
    try {
      return await this.fetchImpl(url.toString(), init);
    } catch (error) {
      const name = error instanceof Error ? error.name : "";
      throw new HttpError(name === "TimeoutError" || name === "AbortError" ? "timeout" : "network");
    }
  }
}
