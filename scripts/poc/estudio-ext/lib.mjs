// Utilitarios compartilhados da PoC (Fase 0 da extensao VS Code do Estudio).
// Node >= 18, apenas fetch nativo, sem dependencias. NUNCA imprime token, cookie ou senha:
// so tamanhos, status e booleanos.
import { createHash } from "node:crypto";

export const COOKIE_NAME = process.env.JARVIS_POC_COOKIE_NAME || "aurora.refresh_token";
export const DEFAULT_BASES = ["http://127.0.0.1:8091", "http://localhost:56173"];
export const SSE_MIME = "text/event-stream";
const FAKE_EMAIL = "poc-sem-conta@invalid.local";
const FAKE_SECRET = "poc-credencial-invalida";

export function out(line = "") {
  process.stdout.write(`${line}\n`);
}

export function bases() {
  const raw = process.env.JARVIS_POC_BASES;
  return raw ? raw.split(",").map((b) => b.trim().replace(/\/$/, "")) : DEFAULT_BASES;
}

/** Credenciais so por ambiente. Retorna null se faltar (o item vira "manual, rodar com env"). */
export function credentials() {
  const email = process.env.JARVIS_POC_USER;
  const password = process.env.JARVIS_POC_PASS;
  return email && password ? { email, password } : null;
}

export function fakeCredentials() {
  return { email: FAKE_EMAIL, password: FAKE_SECRET };
}

export function sha256Short(text) {
  return createHash("sha256").update(text).digest("hex").slice(0, 8);
}

/** Extrai {value, attrs} do cookie de refresh a partir de uma Response (Set-Cookie). */
export function readRefreshCookie(res) {
  const lines = typeof res.headers.getSetCookie === "function" ? res.headers.getSetCookie() : [];
  for (const line of lines) {
    const [pair, ...attrs] = line.split(";").map((p) => p.trim());
    const eq = pair.indexOf("=");
    if (eq > 0 && pair.slice(0, eq) === COOKIE_NAME) {
      return { value: pair.slice(eq + 1), attrs: attrs.map((a) => a.toLowerCase()) };
    }
  }
  return null;
}

export function describeAttrs(attrs) {
  const has = (name) => attrs.some((a) => a === name || a.startsWith(`${name}=`));
  const pick = (name) => attrs.find((a) => a.startsWith(`${name}=`))?.split("=")[1] ?? null;
  return {
    httpOnly: has("httponly"),
    secure: has("secure"),
    sameSite: pick("samesite"),
    path: pick("path"),
    maxAge: pick("max-age"),
  };
}

async function jsonOrNull(res) {
  try {
    return await res.json();
  } catch {
    return null;
  }
}

export async function post(base, path, { body, cookie, bearer, headers = {} } = {}) {
  const h = { ...headers };
  if (body !== undefined) h["Content-Type"] = "application/json";
  if (cookie) h.Cookie = `${COOKIE_NAME}=${cookie}`;
  if (bearer) h.Authorization = `Bearer ${bearer}`;
  const res = await fetch(`${base}${path}`, {
    method: "POST",
    headers: h,
    body: body === undefined ? undefined : JSON.stringify(body),
    redirect: "manual",
  });
  return { res, json: await jsonOrNull(res) };
}

export async function login(base, creds) {
  const { res, json } = await post(base, "/api/auth/login", { body: creds });
  const cookie = readRefreshCookie(res);
  return { status: res.status, access: json?.access_token ?? null, expiresIn: json?.expires_in ?? null, cookie };
}

export async function refresh(base, refreshValue) {
  const { res, json } = await post(base, "/api/auth/refresh", { cookie: refreshValue });
  return { status: res.status, access: json?.access_token ?? null, cookie: readRefreshCookie(res) };
}

export async function logout(base, refreshValue) {
  const { res } = await post(base, "/api/auth/logout", { cookie: refreshValue });
  return res.status;
}

export async function getJson(base, path, bearer) {
  const res = await fetch(`${base}${path}`, { headers: { Authorization: `Bearer ${bearer}` } });
  return { status: res.status, json: await jsonOrNull(res) };
}

/** Resultado padronizado: cada verificacao vira uma linha PASS/FAIL/INFO/SKIP. */
export function createReport(title) {
  const lines = [];
  let failed = 0;
  out(`# ${title}`);
  return {
    check(ok, label, evidence = "") {
      if (!ok) failed += 1;
      const line = `${ok ? "PASS" : "FAIL"} ${label}${evidence ? ` -- ${evidence}` : ""}`;
      lines.push(line);
      out(line);
    },
    info(label, evidence = "") {
      out(`INFO ${label}${evidence ? ` -- ${evidence}` : ""}`);
    },
    skip(label, why) {
      out(`SKIP ${label} -- ${why}`);
    },
    finish() {
      out(failed === 0 ? "RESULTADO: ok" : `RESULTADO: ${failed} falha(s)`);
      return failed === 0 ? 0 : 1;
    },
  };
}

// ---- SSE: parser incremental (mesma logica de frontend/src/lib/sseClient.ts) ----

const LINE_BREAK = /\r\n|\r|\n/;

export function createSseParser(onMessage) {
  let buffer = "";
  let event = "";
  let id = null;
  let data = [];

  function dispatch() {
    if (data.length > 0) onMessage({ event: event || "message", id, data: data.join("\n") });
    event = "";
    data = [];
  }

  function handleLine(line) {
    if (line === "") return dispatch();
    if (line.startsWith(":")) return undefined;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "id") id = value;
    else if (field === "data") data.push(value);
    return undefined;
  }

  return function push(chunk) {
    buffer += chunk;
    const held = buffer.endsWith("\r") ? "\r" : "";
    const lines = (held ? buffer.slice(0, -1) : buffer).split(LINE_BREAK);
    buffer = (lines.pop() ?? "") + held;
    for (const line of lines) handleLine(line);
  };
}

/**
 * Abre o SSE por fetch em stream. Para quando: o servidor encerra, `maxEvents` com id chega,
 * ou `signal` aborta. Devolve {status, headers, events, firstChunkMs, ended}.
 */
export async function readSse(url, { bearer, lastEventId = 0, maxEvents = Infinity, timeoutMs = 20000 }) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const started = Date.now();
  const headers = { Accept: SSE_MIME, Authorization: `Bearer ${bearer}` };
  if (lastEventId > 0) headers["Last-Event-ID"] = String(lastEventId);
  const result = { status: 0, contentType: null, events: [], firstChunkMs: null, ended: "eof", pings: 0 };
  try {
    const res = await fetch(url, { headers, signal: controller.signal, redirect: "manual" });
    result.status = res.status;
    result.contentType = res.headers.get("content-type");
    if (!res.ok || !res.body) return result;
    await consume(res.body, result, started, maxEvents, controller);
  } catch (error) {
    if (result.ended === "eof") result.ended = error?.name === "AbortError" ? "timeout" : "erro";
  } finally {
    clearTimeout(timer);
  }
  return result;
}

async function consume(body, result, started, maxEvents, controller) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  const push = createSseParser((message) => {
    result.events.push(message);
    const withId = result.events.filter((e) => e.id !== null).length;
    if (withId >= maxEvents) {
      result.ended = "cortado-pelo-cliente";
      controller.abort();
    }
  });
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    if (result.firstChunkMs === null) result.firstChunkMs = Date.now() - started;
    const text = decoder.decode(value, { stream: true });
    result.pings += (text.match(/^: ping/gm) ?? []).length;
    push(text);
  }
}
