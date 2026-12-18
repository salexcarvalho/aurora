import { AuthService, REFRESH_COOKIE_NAME, type SecretStore } from "../src/auth";
import { HttpClient, type FetchLike } from "../src/http";
import { SafeLogger } from "../src/log";

export const BASE = "http://127.0.0.1:8091";

export class MemorySecrets implements SecretStore {
  readonly map = new Map<string, string>();
  async get(key: string): Promise<string | undefined> {
    return this.map.get(key);
  }
  async store(key: string, value: string): Promise<void> {
    this.map.set(key, value);
  }
  async delete(key: string): Promise<void> {
    this.map.delete(key);
  }
}

export function jsonResponse(body: unknown, init: { status?: number; cookie?: string } = {}): Response {
  const headers = new Headers({ "content-type": "application/json" });
  if (init.cookie) {
    headers.append("set-cookie", `${REFRESH_COOKIE_NAME}=${init.cookie}; HttpOnly; Path=/api/auth; SameSite=Strict`);
  }
  return new Response(JSON.stringify(body), { status: init.status ?? 200, headers });
}

let accessCounter = 0;

export function tokenBody(name = "Usuário", expiresIn = 1800): unknown {
  accessCounter += 1;
  return {
    access_token: `access-${accessCounter}`,
    token_type: "bearer",
    expires_in: expiresIn,
    user: { id: "u1", email: "s@example.com", name, active: true, permissions: ["squads.read"] },
  };
}

export interface Call {
  readonly url: string;
  readonly method: string;
  readonly headers: Headers;
  readonly body: string | undefined;
}

/** Backend simulado com refresh de uso único (rotação), como o real. */
export class FakeBackend {
  readonly calls: Call[] = [];
  readonly valid = new Set<string>();
  private counter = 0;
  password = "correct-horse";
  failLogout = false;

  readonly fetch: FetchLike = async (input, init) => {
    const headers = new Headers(init?.headers);
    const body = typeof init?.body === "string" ? init.body : undefined;
    this.calls.push({ url: input, method: init?.method ?? "GET", headers, body });
    await Promise.resolve();
    const path = new URL(input).pathname;
    if (path === "/api/auth/login") {
      return this.login(body);
    }
    if (path === "/api/auth/refresh") {
      return this.refresh(headers);
    }
    if (path === "/api/auth/logout") {
      return this.logout(headers);
    }
    return jsonResponse({ detail: "not found" }, { status: 404 });
  };

  newToken(): string {
    this.counter += 1;
    const token = `rt${String(this.counter).padStart(4, "0")}-abcdefghijklmnopqrstuvwxyz`;
    this.valid.add(token);
    return token;
  }

  private login(body: string | undefined): Response {
    const data = JSON.parse(body ?? "{}") as { password?: string };
    if (data.password !== this.password) {
      return jsonResponse({ detail: "Credenciais inválidas" }, { status: 401 });
    }
    return jsonResponse(tokenBody(), { cookie: this.newToken() });
  }

  private refresh(headers: Headers): Response {
    const cookie = headers.get("cookie") ?? "";
    const token = cookie.startsWith(`${REFRESH_COOKIE_NAME}=`) ? cookie.slice(REFRESH_COOKIE_NAME.length + 1) : "";
    if (!this.valid.delete(token)) {
      return jsonResponse({ detail: "Refresh token inválido" }, { status: 401 });
    }
    return jsonResponse(tokenBody(), { cookie: this.newToken() });
  }

  private logout(headers: Headers): Response {
    if (this.failLogout || !headers.get("authorization")?.startsWith("Bearer ")) {
      return jsonResponse({ detail: "x" }, { status: 401 });
    }
    const cookie = headers.get("cookie") ?? "";
    this.valid.delete(cookie.slice(REFRESH_COOKIE_NAME.length + 1));
    return new Response(null, { status: 204 });
  }
}

export interface Rig {
  readonly auth: AuthService;
  readonly logs: string[];
  readonly clock: { now: number };
}

export function makeRig(
  backend: FakeBackend,
  secrets: SecretStore,
  options: { baseUrl?: string; getBaseUrl?: () => string; fetchImpl?: FetchLike } = {},
): Rig {
  const logs: string[] = [];
  const clock = { now: 1_700_000_000_000 };
  const baseUrl = options.baseUrl ?? BASE;
  const getBaseUrl = options.getBaseUrl ?? (() => baseUrl);
  const http = new HttpClient({
    getBaseUrl,
    clientVersion: "0.1.0",
    fetchImpl: options.fetchImpl ?? backend.fetch,
  });
  const auth = new AuthService({
    http,
    secrets,
    getBaseUrl,
    log: new SafeLogger({ appendLine: (line) => logs.push(line) }),
    now: () => clock.now,
    sleep: (ms) => new Promise((resolve) => setTimeout(resolve, Math.min(ms, 2))),
  });
  return { auth, logs, clock };
}
