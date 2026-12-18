import { authorizedFetch } from "./api";

export interface SseMessage {
  event: string;
  id: string | null;
  data: string;
}

/** Resposta HTTP não-2xx ao abrir o stream (o status decide se vale reconectar). */
export class SseHttpError extends Error {
  readonly status: number;

  constructor(status: number) {
    super(`Falha ao abrir o stream (${status}).`);
    this.name = "SseHttpError";
    this.status = status;
  }
}

const LINE_BREAK = /\r\n|\r|\n/;

/**
 * Parser incremental de `text/event-stream` (campos event/id/data, comentários
 * `:` ignorados, fim de linha CRLF/LF/CR). Retorna `push(chunk)`.
 */
export function createSseParser(onMessage: (message: SseMessage) => void) {
  let buffer = "";
  let event = "";
  let id: string | null = null;
  let data: string[] = [];

  function dispatch() {
    if (data.length > 0) onMessage({ event: event || "message", id, data: data.join("\n") });
    event = "";
    data = [];
  }

  function handleLine(line: string) {
    if (line === "") return dispatch();
    if (line.startsWith(":")) return;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "id") id = value;
    else if (field === "data") data.push(value);
  }

  return function push(chunk: string) {
    buffer += chunk;
    // Um "\r" final pode ser o início de um CRLF partido entre dois chunks: fica retido.
    const held = buffer.endsWith("\r") ? "\r" : "";
    const lines = (held ? buffer.slice(0, -1) : buffer).split(LINE_BREAK);
    buffer = (lines.pop() ?? "") + held;
    for (const line of lines) handleLine(line);
  };
}

export interface StreamSseOptions {
  /** Último `id` confirmado: vai em `Last-Event-ID` para o replay do servidor. */
  lastEventId?: number;
  signal: AbortSignal;
  onMessage: (message: SseMessage) => void;
}

/** Abre o SSE autenticado (fetch, para levar o Bearer) e resolve quando o stream termina. */
export async function streamSse(path: string, options: StreamSseOptions): Promise<void> {
  const { lastEventId = 0, signal, onMessage } = options;
  const res = await authorizedFetch(path, {
    method: "GET",
    signal,
    headers: {
      Accept: "text/event-stream",
      ...(lastEventId > 0 ? { "Last-Event-ID": String(lastEventId) } : {}),
    },
  });
  if (!res.ok || !res.body) throw new SseHttpError(res.status);

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  const push = createSseParser(onMessage);
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      push(decoder.decode(value, { stream: true }));
    }
  } finally {
    reader.releaseLock();
  }
}
