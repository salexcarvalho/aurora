import { useCallback, useEffect, useRef, useState } from "react";
import { api, authorizedFetch } from "./api";
import type { Briefing, BriefingMessage } from "../types";

export type BriefingState = "idle" | "running" | "agent-speaking" | "completed" | "error";

export type BriefingMode = "full" | "feedback" | "chat";

export interface HistoryLine {
  role: "user" | "agent";
  text: string;
}

export interface BriefingStream {
  state: BriefingState;
  messages: BriefingMessage[];
  consolidation: string | null;
  reportId: string | null;
  error: string | null;
  mode: BriefingMode;
  partialText: string;
  telemetry: {
    provider: string | null;
    model: string | null;
    firstTokenMs: number | null;
    durationMs: number | null;
    inputTokens: number | null;
    outputTokens: number | null;
    tokensPerSecond: number | null;
    attempts: number;
    fallbacks: string[];
    statusCode: number | null;
    strategy: string | null;
    contextChars: number | null;
    errorKind: string | null;
    errorMessage: string | null;
    retryAfter: number | null;
    internalAgentId: string | null;
    routingMs: number | null;
    routeSource: string | null;
  };
  start: (
    command?: string,
    targetAgentId?: string,
    mode?: BriefingMode,
    history?: HistoryLine[]
  ) => Promise<void>;
  retry: () => Promise<void>;
  cancel: () => void;
}

const ACTIVE_BRIEFING_KEY = "aurora.active_briefing";

interface StreamHandlers {
  onAgent: (data: BriefingMessage) => void;
  onConsolidation: (text: string) => void;
  onDone: (reportId: string) => void;
  onError: (message?: string) => void;
  onPartial: (text: string) => void;
  onProvider: (data: { provider?: string; model?: string }) => void;
  onFirstToken: (data: { first_token_ms?: number; provider?: string; model?: string }) => void;
  onLlmCompleted: (data: {
    duration_ms?: number;
    first_token_ms?: number;
    input_tokens?: number;
    output_tokens?: number;
    provider?: string;
    model?: string;
  }) => void;
  onLlmDiagnostics: (data: {
    status?: string;
    provider?: string;
    model?: string;
    duration_ms?: number;
    first_token_ms?: number;
    input_tokens?: number;
    output_tokens?: number;
    tokens_per_second?: number;
    attempts?: number;
    fallbacks?: string[];
    status_code?: number;
    strategy?: string;
    context_chars?: number;
    error_kind?: string;
    error_message?: string;
    retry_after?: number;
  }) => void;
  onBackendRouting: (data: {
    internal_agent_id?: string;
    source?: string;
    routing_ms?: number;
  }) => void;
}

interface StreamResult {
  terminal: boolean;
  lastEventId: number;
}

function rememberActive(id: string) {
  window.sessionStorage.setItem(ACTIVE_BRIEFING_KEY, id);
}

function forgetActive() {
  window.sessionStorage.removeItem(ACTIVE_BRIEFING_KEY);
}

async function wait(ms: number, signal: AbortSignal) {
  await new Promise<void>((resolve, reject) => {
    const timer = window.setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        window.clearTimeout(timer);
        reject(new DOMException("Aborted", "AbortError"));
      },
      { once: true }
    );
  });
}

/** Consome uma conexão SSE e devolve o último evento confirmado. */
async function readSseStream(
  briefingId: string,
  handlers: StreamHandlers,
  abortSignal: AbortSignal,
  after: number
): Promise<StreamResult> {
  const res = await authorizedFetch(`/briefing/${briefingId}/stream?after=${after}`, {
    headers: after > 0 ? { "Last-Event-ID": String(after) } : {},
    signal: abortSignal,
  });
  if (!res.ok || !res.body) {
    handlers.onError(`Não foi possível abrir o stream (${res.status}).`);
    return { terminal: true, lastEventId: after };
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let currentEvent = "message";
  let currentId = after;
  let lastEventId = after;

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const line of lines) {
      if (line.startsWith("id:")) {
        const parsed = Number.parseInt(line.slice(3).trim(), 10);
        if (Number.isFinite(parsed)) currentId = parsed;
      } else if (line.startsWith("event:")) {
        currentEvent = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        const raw = line.slice(5).trim();
        try {
          const payload = JSON.parse(raw);
          lastEventId = Math.max(lastEventId, currentId);
          if (currentEvent === "agent") {
            handlers.onAgent(payload as BriefingMessage);
          } else if (currentEvent === "consolidation") {
            handlers.onConsolidation((payload as { consolidation: string }).consolidation);
          } else if (currentEvent === "done") {
            handlers.onDone((payload as { report_id: string }).report_id);
            await reader.cancel();
            return { terminal: true, lastEventId };
          } else if (currentEvent === "error") {
            handlers.onError((payload as { message?: string }).message);
            await reader.cancel();
            return { terminal: true, lastEventId };
          } else if (currentEvent === "partial") {
            handlers.onPartial((payload as { text?: string }).text ?? "");
          } else if (currentEvent === "provider_selected") {
            handlers.onProvider(payload as { provider?: string; model?: string });
          } else if (currentEvent === "first_token_received") {
            handlers.onFirstToken(
              payload as { first_token_ms?: number; provider?: string; model?: string }
            );
          } else if (currentEvent === "llm_response_completed") {
            handlers.onLlmCompleted(payload as Parameters<StreamHandlers["onLlmCompleted"]>[0]);
          } else if (currentEvent === "llm_diagnostics") {
            handlers.onLlmDiagnostics(payload as Parameters<StreamHandlers["onLlmDiagnostics"]>[0]);
          } else if (currentEvent === "backend_routing_completed") {
            handlers.onBackendRouting(payload as Parameters<StreamHandlers["onBackendRouting"]>[0]);
          }
        } catch (caught) {
          console.warn(
            "SSE event ignored after protocol error",
            caught instanceof Error ? caught.name : "unknown"
          );
        }
        currentEvent = "message";
      }
    }
  }
  return { terminal: false, lastEventId };
}

/** Dispara o briefing e reconecta o SSE usando o último evento confirmado. */
export function useBriefingStream(): BriefingStream {
  const [state, setState] = useState<BriefingState>("idle");
  const [messages, setMessages] = useState<BriefingMessage[]>([]);
  const [consolidation, setConsolidation] = useState<string | null>(null);
  const [reportId, setReportId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<BriefingMode>("full");
  const [partialText, setPartialText] = useState("");
  const [telemetry, setTelemetry] = useState({
    provider: null as string | null,
    model: null as string | null,
    firstTokenMs: null as number | null,
    durationMs: null as number | null,
    inputTokens: null as number | null,
    outputTokens: null as number | null,
    tokensPerSecond: null as number | null,
    attempts: 0,
    fallbacks: [] as string[],
    statusCode: null as number | null,
    strategy: null as string | null,
    contextChars: null as number | null,
    errorKind: null as string | null,
    errorMessage: null as string | null,
    retryAfter: null as number | null,
    internalAgentId: null as string | null,
    routingMs: null as number | null,
    routeSource: null as string | null,
  });
  const abortRef = useRef<AbortController | null>(null);
  const activeBriefingIdRef = useRef<string | null>(null);
  const lastRequestRef = useRef<{
    command?: string;
    targetAgentId?: string;
    mode: BriefingMode;
    history: HistoryLine[];
  } | null>(null);

  const applySnapshot = useCallback((snapshot: Briefing) => {
    setMessages(snapshot.messages);
    setConsolidation(snapshot.consolidation);
    setReportId(snapshot.report_id);
    setMode(snapshot.mode);
    if (snapshot.status === "completed") {
      setState("completed");
      forgetActive();
    } else if (snapshot.status === "error" || snapshot.status === "cancelled") {
      setError(
        snapshot.error_type
          ? `Briefing interrompido: ${snapshot.error_type}.`
          : "Briefing interrompido."
      );
      setState("error");
      activeBriefingIdRef.current = null;
      forgetActive();
    } else {
      setState(snapshot.messages.length ? "agent-speaking" : "running");
    }
  }, []);

  const connect = useCallback(
    async (briefingId: string, controller: AbortController, initialCursor = 0) => {
      let cursor = initialCursor;
      let disconnects = 0;
      const startedAt = Date.now();
      const handlers: StreamHandlers = {
        onAgent: (data) => {
          setState("agent-speaking");
          setMessages((previous) => {
            const index = previous.findIndex((item) => item.agent_id === data.agent_id);
            if (index < 0) return [...previous, data];
            return previous.map((item, itemIndex) => (itemIndex === index ? data : item));
          });
        },
        onConsolidation: (text) => setConsolidation(text),
        onDone: (id) => {
          setReportId(id);
          setState("completed");
          activeBriefingIdRef.current = null;
          forgetActive();
        },
        onError: (message) => {
          setError(message ?? "O briefing foi interrompido.");
          setState("error");
          activeBriefingIdRef.current = null;
          forgetActive();
        },
        onPartial: setPartialText,
        onProvider: (data) =>
          setTelemetry((current) => ({
            ...current,
            provider: data.provider ?? current.provider,
            model: data.model ?? current.model,
          })),
        onFirstToken: (data) =>
          setTelemetry((current) => ({
            ...current,
            provider: data.provider ?? current.provider,
            model: data.model ?? current.model,
            firstTokenMs: data.first_token_ms ?? current.firstTokenMs,
          })),
        onLlmCompleted: (data) =>
          setTelemetry((current) => ({
            ...current,
            provider: data.provider ?? current.provider,
            model: data.model ?? current.model,
            firstTokenMs: data.first_token_ms ?? current.firstTokenMs,
            durationMs: data.duration_ms ?? current.durationMs,
            inputTokens: data.input_tokens ?? current.inputTokens,
            outputTokens: data.output_tokens ?? current.outputTokens,
          })),
        onLlmDiagnostics: (data) =>
          setTelemetry((current) => ({
            ...current,
            provider: data.provider || current.provider,
            model: data.model || current.model,
            firstTokenMs: data.first_token_ms ?? current.firstTokenMs,
            durationMs: data.duration_ms ?? current.durationMs,
            inputTokens: data.input_tokens ?? current.inputTokens,
            outputTokens: data.output_tokens ?? current.outputTokens,
            tokensPerSecond: data.tokens_per_second ?? current.tokensPerSecond,
            attempts: data.attempts ?? current.attempts,
            fallbacks: data.fallbacks ?? current.fallbacks,
            statusCode: data.status_code ?? current.statusCode,
            strategy: data.strategy ?? current.strategy,
            contextChars: data.context_chars ?? current.contextChars,
            errorKind: data.error_kind || current.errorKind,
            errorMessage: data.error_message || current.errorMessage,
            retryAfter: data.retry_after ?? current.retryAfter,
          })),
        onBackendRouting: (data) =>
          setTelemetry((current) => ({
            ...current,
            internalAgentId: data.internal_agent_id ?? current.internalAgentId,
            routingMs: data.routing_ms ?? current.routingMs,
            routeSource: data.source ?? current.routeSource,
          })),
      };

      while (!controller.signal.aborted) {
        if (Date.now() - startedAt > 120_000) {
          handlers.onError(
            "A resposta excedeu o prazo total de 120 segundos. Tente novamente com um pedido menor."
          );
          controller.abort();
          return;
        }
        try {
          const result = await readSseStream(briefingId, handlers, controller.signal, cursor);
          cursor = result.lastEventId;
          if (result.terminal) return;

          const snapshot = await api.getBriefing(briefingId);
          applySnapshot(snapshot);
          cursor = Math.max(cursor, snapshot.last_event_sequence);
          if (snapshot.status === "completed" || snapshot.status === "error") return;
        } catch (caught) {
          if (controller.signal.aborted) return;
          disconnects += 1;
          if (disconnects >= 60) {
            handlers.onError((caught as Error).message || "Não foi possível retomar o briefing.");
            return;
          }
        }
        await wait(Math.min(5000, 500 * 2 ** Math.min(disconnects, 4)), controller.signal).catch(
          () => undefined
        );
      }
    },
    [applySnapshot]
  );

  const start = useCallback(
    async (
      command?: string,
      targetAgentId?: string,
      runMode: BriefingMode = "full",
      history: HistoryLine[] = []
    ) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setMessages([]);
      setConsolidation(null);
      setReportId(null);
      setError(null);
      setPartialText("");
      setTelemetry({
        provider: null,
        model: null,
        firstTokenMs: null,
        durationMs: null,
        inputTokens: null,
        outputTokens: null,
        tokensPerSecond: null,
        attempts: 0,
        fallbacks: [],
        statusCode: null,
        strategy: null,
        contextChars: null,
        errorKind: null,
        errorMessage: null,
        retryAfter: null,
        internalAgentId: null,
        routingMs: null,
        routeSource: null,
      });
      setMode(runMode);
      setState("running");
      lastRequestRef.current = { command, targetAgentId, mode: runMode, history };

      try {
        const response = await api.runBriefing(command, targetAgentId, runMode, history);
        activeBriefingIdRef.current = response.briefing_id;
        rememberActive(response.briefing_id);
        await connect(response.briefing_id, controller);
      } catch (caught) {
        if (!controller.signal.aborted) {
          setError((caught as Error).message);
          setState("error");
          activeBriefingIdRef.current = null;
          forgetActive();
        }
      }
    },
    [connect]
  );

  const retry = useCallback(async () => {
    const last = lastRequestRef.current;
    if (!last) return;
    await start(last.command, last.targetAgentId, last.mode, last.history);
  }, [start]);

  const cancel = useCallback(() => {
    const briefingId = activeBriefingIdRef.current;
    activeBriefingIdRef.current = null;
    abortRef.current?.abort();
    abortRef.current = null;
    forgetActive();
    setPartialText("");
    setState("idle");
    if (briefingId) {
      void api.cancelBriefing(briefingId).catch((caught) => {
        console.warn(
          "Briefing cancellation could not be confirmed",
          caught instanceof Error ? caught.message : "unknown"
        );
      });
    }
  }, []);

  useEffect(() => {
    // Atualizar a página nunca retoma nem dispara agentes sem um novo comando.
    // O job anterior permanece auditável no histórico do backend.
    forgetActive();
    return () => abortRef.current?.abort();
  }, []);

  return {
    state,
    messages,
    consolidation,
    reportId,
    error,
    mode,
    partialText,
    telemetry,
    start,
    retry,
    cancel,
  };
}
