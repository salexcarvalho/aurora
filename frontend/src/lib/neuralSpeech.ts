import type { TTSEngineStatus, TTSStatus } from "../types";
import { authorizedFetch } from "./api";

export const DEFAULT_NEURAL_VOICE = "pt-BR-ThalitaMultilingualNeural";
/** Quantas frases além da atual ficam sendo sintetizadas em paralelo. */
export const PREFETCH_AHEAD = 1;

/** Motor que o backend usou de fato (cabeçalho X-Jarvis-TTS-Provider); sem o cabeçalho, edge (legado). */
export const DEFAULT_NEURAL_PROVIDER = "edge";

export interface NeuralChunk {
  blob: Blob;
  voice: string;
  provider: string;
}

export class NeuralTtsError extends Error {}

/** Pede ao backend (Kokoro local, edge-tts de reserva) o áudio de uma frase. 503 vira NeuralTtsError com o motivo. */
export async function fetchNeuralChunk(
  text: string,
  agentId: string,
  signal: AbortSignal
): Promise<NeuralChunk> {
  const res = await authorizedFetch("/tts/synthesize", {
    method: "POST",
    signal,
    body: JSON.stringify({ text, agent_id: agentId }),
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new NeuralTtsError(detail.detail ?? `Voz do servidor indisponível (${res.status})`);
  }
  const blob = await res.blob();
  return {
    blob,
    voice: res.headers.get("X-Jarvis-TTS-Voice") ?? DEFAULT_NEURAL_VOICE,
    provider: res.headers.get("X-Jarvis-TTS-Provider") ?? DEFAULT_NEURAL_PROVIDER,
  };
}

const ENGINE_LABELS: Record<string, string> = {
  kokoro: "voz local (Kokoro)",
  edge: "voz online (edge)",
};

export function engineLabel(engine: string): string {
  return ENGINE_LABELS[engine] ?? `voz ${engine}`;
}

function healthyLabel(item: TTSEngineStatus | undefined, suffix = ""): string | null {
  return item?.healthy ? `${engineLabel(item.engine)}${suffix}` : null;
}

/**
 * Texto de status da voz do servidor. Com o motor principal no ar mostra só ele; se só a reserva
 * responde, mostra a reserva (a voz continua funcionando); sem motor, o navegador assume.
 */
export function describeTtsStatus(status: TTSStatus): string {
  if (!status.enabled) return "navegador";
  return (
    healthyLabel(status.primary) ??
    healthyLabel(status.fallback, " · reserva") ??
    (status.primary ? "navegador" : "voz neural pronta")
  );
}

export interface ChunkPipeline<T> {
  /** Resultado do trecho `index`; já dispara o pré-carregamento dos seguintes. */
  get: (index: number) => Promise<T>;
}

/**
 * Busca os trechos em ordem com até `ahead` à frente do que está tocando. A ordem
 * de reprodução é garantida porque o consumidor aguarda `get(i)` sequencialmente.
 * O pré-carregamento dos seguintes só começa quando o trecho atual chega: o Kokoro roda em CPU
 * e sínteses em paralelo disputam o mesmo processador, atrasando justamente a frase que vai tocar.
 */
export function createChunkPipeline<T>(
  count: number,
  fetchAt: (index: number) => Promise<T>,
  ahead = PREFETCH_AHEAD
): ChunkPipeline<T> {
  const started = new Map<number, Promise<T>>();
  const ensure = (index: number) => {
    for (let i = 0; i <= Math.min(index, count - 1); i += 1) {
      if (!started.has(i)) {
        const promise = fetchAt(i);
        promise.catch(() => undefined); // erro é tratado por quem consome o trecho
        started.set(i, promise);
      }
    }
  };
  return {
    get(index) {
      ensure(index);
      const current = started.get(index) as Promise<T>;
      void current.then(
        () => ensure(index + ahead),
        () => undefined // falha: quem consome decide; não adianta pré-buscar o que vem depois
      );
      return current;
    },
  };
}
