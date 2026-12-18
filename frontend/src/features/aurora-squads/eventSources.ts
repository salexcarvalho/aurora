import type { SquadEvent, SquadEventListener, SquadEventSource } from "./types";

/**
 * Fonte determinística para a prévia. Os eventos são emitidos sob demanda
 * (`emitNext`/`emitAll`); `play` usa timer apenas quando chamado explicitamente.
 */
export class MockSquadEventSource implements SquadEventSource {
  private readonly listeners = new Set<SquadEventListener>();
  private cursor = 0;
  private timer: ReturnType<typeof setInterval> | null = null;
  private closed = false;

  constructor(private readonly events: readonly SquadEvent[]) {}

  subscribe(listener: SquadEventListener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  get remaining(): number {
    return this.events.length - this.cursor;
  }

  /** Emite o próximo evento; devolve `false` quando não há mais eventos ou a fonte foi fechada. */
  emitNext(): boolean {
    if (this.closed || this.cursor >= this.events.length) return false;
    const event = this.events[this.cursor];
    this.cursor += 1;
    this.listeners.forEach((listener) => listener(event));
    return true;
  }

  emitAll(): void {
    while (this.emitNext()) {
      // emitNext avança o cursor até esgotar os eventos
    }
  }

  /** Reproduz os eventos em intervalos regulares; opcional e nunca usado pelos testes. */
  play(intervalMs: number): void {
    this.stop();
    this.timer = setInterval(() => {
      if (!this.emitNext()) this.stop();
    }, intervalMs);
  }

  stop(): void {
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
  }

  close(): void {
    this.stop();
    this.closed = true;
    this.listeners.clear();
  }
}

const NOT_IMPLEMENTED = "não implementado: conecte a fonte real antes de usar";

/**
 * Contrato para SSE. Não abre conexão: a implementação futura deve usar `EventSource`
 * com o endpoint autenticado do backend (sse-starlette) e converter cada mensagem em `SquadEvent`.
 */
export function createSseEventSource(_url: string): SquadEventSource {
  throw new Error(`SSE ${NOT_IMPLEMENTED}`);
}

/**
 * Contrato para WebSocket. Não abre conexão: a implementação futura deve validar o formato
 * de cada mensagem e convertê-la em `SquadEvent`.
 */
export function createWebSocketEventSource(_url: string): SquadEventSource {
  throw new Error(`WebSocket ${NOT_IMPLEMENTED}`);
}
