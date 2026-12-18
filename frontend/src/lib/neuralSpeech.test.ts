import { describe, expect, it, vi } from "vitest";
import type { TTSStatus } from "../types";
import { createChunkPipeline, describeTtsStatus, engineLabel } from "./neuralSpeech";

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

describe("createChunkPipeline", () => {
  it("pede só o 1º trecho e pré-busca o seguinte quando ele chega, sem passar do limite", async () => {
    const sources = Array.from({ length: 4 }, () => deferred<string>());
    const fetchAt = vi.fn((i: number) => sources[i].promise);
    const pipeline = createChunkPipeline(4, fetchAt, 1);

    const first = pipeline.get(0);
    expect(fetchAt.mock.calls.map(([i]) => i)).toEqual([0]); // não disputa CPU com o 2º
    sources[0].resolve("a");
    await first;
    expect(fetchAt.mock.calls.map(([i]) => i)).toEqual([0, 1]);

    sources[1].resolve("b");
    await pipeline.get(1);
    expect(fetchAt.mock.calls.map(([i]) => i)).toEqual([0, 1, 2]);

    sources[2].resolve("c");
    sources[3].resolve("d");
    await pipeline.get(2);
    await pipeline.get(3);
    await pipeline.get(3);
    expect(fetchAt).toHaveBeenCalledTimes(4);
  });

  it("falha do trecho atual não dispara pré-busca dos seguintes", async () => {
    const fetchAt = vi.fn((i: number) =>
      i === 0 ? Promise.reject(new Error("503")) : Promise.resolve("ok")
    );
    const pipeline = createChunkPipeline(3, fetchAt, 1);

    await expect(pipeline.get(0)).rejects.toThrow("503");
    await Promise.resolve();
    expect(fetchAt.mock.calls.map(([i]) => i)).toEqual([0]);
  });

  it("cancelamento (AbortError) interrompe a fila: nada novo é pedido após o abort", async () => {
    const controller = new AbortController();
    const fetchAt = vi.fn(
      (i: number) =>
        new Promise<string>((resolve, reject) => {
          controller.signal.addEventListener("abort", () =>
            reject(new DOMException("abort", "AbortError"))
          );
          if (i === 0) resolve("a");
        })
    );
    const pipeline = createChunkPipeline(3, fetchAt, 1);

    await pipeline.get(0); // 0 chega e dispara a pré-busca do 1
    controller.abort();
    await expect(pipeline.get(1)).rejects.toMatchObject({ name: "AbortError" });
    await Promise.resolve();
    expect(fetchAt.mock.calls.map(([i]) => i)).toEqual([0, 1]);
  });

  it("entrega na ordem mesmo se o trecho seguinte terminar antes", async () => {
    const first = deferred<string>();
    const second = deferred<string>();
    const sources = [first, second];
    const pipeline = createChunkPipeline(2, (i) => sources[i].promise, 1);
    const played: string[] = [];

    const consumer = (async () => {
      for (let i = 0; i < 2; i += 1) played.push(await pipeline.get(i));
    })();
    second.resolve("segundo");
    await Promise.resolve();
    expect(played).toEqual([]);
    first.resolve("primeiro");
    await consumer;
    expect(played).toEqual(["primeiro", "segundo"]);
  });

  it("falha do trecho pré-buscado só aparece quando ele é consumido", async () => {
    const pipeline = createChunkPipeline(
      2,
      (i) => (i === 1 ? Promise.reject(new Error("503")) : Promise.resolve("ok")),
      1
    );
    await expect(pipeline.get(0)).resolves.toBe("ok");
    await expect(pipeline.get(1)).rejects.toThrow("503");
  });
});

describe("describeTtsStatus", () => {
  const base: TTSStatus = {
    enabled: true,
    engine: "kokoro",
    default_voice: "pf_dora",
    profiles: [],
    cache_entries: 0,
    problems: [],
  };
  const kokoro = (healthy: boolean) => ({ engine: "kokoro", healthy, voice: "pf_dora" });
  const edge = (healthy: boolean) => ({
    engine: "edge",
    healthy,
    voice: "pt-BR-ThalitaMultilingualNeural",
  });

  it("mostra a voz local quando o Kokoro está no ar", () => {
    expect(describeTtsStatus({ ...base, primary: kokoro(true), fallback: edge(true) })).toBe(
      "voz local (Kokoro)"
    );
  });

  it("mostra a reserva (e não 'indisponível') quando só o edge responde", () => {
    expect(describeTtsStatus({ ...base, primary: kokoro(false), fallback: edge(true) })).toBe(
      "voz online (edge) · reserva"
    );
  });

  it("com o edge como principal e o Kokoro de reserva", () => {
    const status = { ...base, engine: "edge", primary: edge(true), fallback: kokoro(true) };
    expect(describeTtsStatus(status)).toBe("voz online (edge)");
  });

  it("sem motor no servidor o navegador assume", () => {
    expect(describeTtsStatus({ ...base, enabled: false })).toBe("navegador");
    expect(describeTtsStatus({ ...base, primary: kokoro(false), fallback: edge(false) })).toBe(
      "navegador"
    );
  });

  it("backend sem primary/fallback (versão antiga) mantém o texto legado", () => {
    expect(describeTtsStatus(base)).toBe("voz neural pronta");
  });

  it("nome de motor desconhecido não quebra", () => {
    expect(engineLabel("outro")).toBe("voz outro");
  });
});
