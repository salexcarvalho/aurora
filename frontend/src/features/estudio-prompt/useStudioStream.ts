import { useEffect, useRef, useState } from "react";
import { auroraStudioApi } from "../../lib/auroraStudioApi";
import { SseHttpError, streamSse } from "../../lib/sseClient";
import { parseStudioEvent, type StudioEvent } from "./studioModel";

export type StreamConnection = "idle" | "live" | "lost" | "gone";

const MAX_FAILURES = 5;
const BASE_DELAY_MS = 500;
const MAX_DELAY_MS = 8000;

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = globalThis.setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        globalThis.clearTimeout(timer);
        resolve();
      },
      { once: true }
    );
  });
}

interface PumpOptions {
  sessionId: string;
  signal: AbortSignal;
  getLastEventId: () => number;
  /** Há rodada ativa: o fim limpo do stream vira reconexão. */
  shouldStayOpen: () => boolean;
  onEvent: (event: StudioEvent) => void;
  onConnection: (state: StreamConnection) => void;
}

/** Mantém o SSE do Estúdio aberto, reconectando com `Last-Event-ID` e backoff. */
async function pumpStudioEvents(options: PumpOptions): Promise<void> {
  const { sessionId, signal, getLastEventId, shouldStayOpen, onEvent, onConnection } = options;
  let failures = 0;
  while (!signal.aborted) {
    let received = false;
    try {
      await streamSse(auroraStudioApi.eventsPath(sessionId), {
        lastEventId: getLastEventId(),
        signal,
        onMessage: (message) => {
          received = true;
          const event = parseStudioEvent(message);
          if (event) onEvent(event);
        },
      });
      onConnection("idle");
      if (!shouldStayOpen()) return;
    } catch (error) {
      if (signal.aborted) return;
      if (error instanceof SseHttpError && error.status === 404) {
        onConnection("gone");
        return;
      }
    }
    failures = received ? 0 : failures + 1;
    if (failures >= MAX_FAILURES) {
      onConnection("lost");
      return;
    }
    await sleep(Math.min(MAX_DELAY_MS, BASE_DELAY_MS * 2 ** failures), signal);
  }
}

export interface StudioStreamOptions {
  sessionId: string | null;
  enabled: boolean;
  lastEventId: number;
  /** Id da rodada em andamento; mudar de id reabre o stream (nova rodada). */
  activeRoundId: string | null;
  onEvent: (event: StudioEvent) => void;
}

/**
 * Conexão SSE do Estúdio. Só conecta com sessão e `enabled`; `reconnect()`
 * recomeça depois de `lost`. O replay usa o `lastEventId` do estado.
 */
export function useStudioStream(options: StudioStreamOptions) {
  const { sessionId, enabled, lastEventId, activeRoundId, onEvent } = options;
  const [connection, setConnection] = useState<StreamConnection>("idle");
  const [nonce, setNonce] = useState(0);
  const lastIdRef = useRef(lastEventId);
  const activeRef = useRef(activeRoundId !== null);
  const onEventRef = useRef(onEvent);

  useEffect(() => {
    lastIdRef.current = lastEventId;
    activeRef.current = activeRoundId !== null;
    onEventRef.current = onEvent;
  });

  useEffect(() => {
    if (!sessionId || !enabled) return;
    const controller = new AbortController();
    setConnection("live");
    void pumpStudioEvents({
      sessionId,
      signal: controller.signal,
      getLastEventId: () => lastIdRef.current,
      shouldStayOpen: () => activeRef.current,
      onEvent: (event) => onEventRef.current(event),
      onConnection: setConnection,
    });
    return () => controller.abort();
  }, [sessionId, enabled, nonce, activeRoundId]);

  return { connection, reconnect: () => setNonce((value) => value + 1) };
}
