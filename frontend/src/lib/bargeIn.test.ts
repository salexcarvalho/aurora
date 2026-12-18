import { describe, expect, it } from "vitest";
import { BARGE_IN_LEVEL, BARGE_IN_SAMPLES, BargeInDetector } from "./bargeIn";

const feedAll = (detector: BargeInDetector, levels: number[]) =>
  levels.map((level) => detector.feed(level));

describe("BargeInDetector", () => {
  it("interrompe após fala sustentada acima do limiar", () => {
    const detector = new BargeInDetector();
    const alto = Array(BARGE_IN_SAMPLES).fill(0.9);
    const resultados = feedAll(detector, alto);

    // Só a última amostra dispara: antes disso ainda não há certeza de fala.
    expect(resultados.slice(0, -1).every((r) => r === false)).toBe(true);
    expect(resultados[resultados.length - 1]).toBe(true);
  });

  it("não interrompe com pico isolado", () => {
    // Tosse, batida na mesa, uma sílaba do próprio TTS vazando.
    const detector = new BargeInDetector();
    expect(feedAll(detector, [0.9, 0.1, 0.9, 0.1, 0.9])).toEqual([
      false,
      false,
      false,
      false,
      false,
    ]);
  });

  it("não interrompe com eco baixo e contínuo do alto-falante", () => {
    // A própria voz do Aurora chega ao microfone bem mais fraca.
    const detector = new BargeInDetector();
    const eco = Array(20).fill(BARGE_IN_LEVEL - 0.05);
    expect(feedAll(detector, eco).some(Boolean)).toBe(false);
  });

  it("uma amostra baixa zera a sequência", () => {
    const detector = new BargeInDetector(0.5, 3);
    expect(feedAll(detector, [0.9, 0.9])).toEqual([false, false]);
    expect(detector.feed(0.1)).toBe(false); // zera
    expect(feedAll(detector, [0.9, 0.9])).toEqual([false, false]);
    expect(detector.feed(0.9)).toBe(true); // só agora completa três
  });

  it("exige nova sequência após interromper", () => {
    const detector = new BargeInDetector(0.5, 2);
    expect(feedAll(detector, [0.9, 0.9])).toEqual([false, true]);
    // A amostra seguinte não pode disparar de novo imediatamente.
    expect(detector.feed(0.9)).toBe(false);
    expect(detector.feed(0.9)).toBe(true);
  });

  it("reset limpa a sequência acumulada", () => {
    const detector = new BargeInDetector(0.5, 2);
    detector.feed(0.9);
    detector.reset();
    expect(detector.feed(0.9)).toBe(false);
  });

  it("aceita limiar e persistência customizados", () => {
    const sensivel = new BargeInDetector(0.2, 1);
    expect(sensivel.feed(0.25)).toBe(true);
  });

  it("trata o limiar como inclusivo", () => {
    const detector = new BargeInDetector(0.5, 1);
    expect(detector.feed(0.5)).toBe(true);
  });
});
