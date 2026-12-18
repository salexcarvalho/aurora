import { describe, expect, it } from "vitest";
import {
  ORB_BANDS,
  ORB_PARAMS,
  OrbSignal,
  cloneParams,
  deriveOrbAudio,
  easeParams,
  hexToRgb,
  resampleBands,
  simulatedTarget,
  synthSpeech,
} from "./orbModel";

describe("orbModel", () => {
  it("converte a paleta AURORA para RGB normalizado", () => {
    expect(hexToRgb("#2EE6C5")).toEqual([46 / 255, 230 / 255, 197 / 255]);
    expect(ORB_PARAMS.thinking.a).toEqual(hexToRgb("#8B5CF6"));
  });

  it("interpola parâmetros e cores suavemente até o estado-alvo", () => {
    const cur = cloneParams(ORB_PARAMS.idle);
    easeParams(cur, ORB_PARAMS.thinking, 0.1);
    // um passo: andou, mas não chegou
    expect(cur.swirl).toBeGreaterThan(0);
    expect(cur.swirl).toBeLessThan(1);
    for (let i = 0; i < 200; i += 1) easeParams(cur, ORB_PARAMS.thinking, 0.05);
    expect(cur.swirl).toBeCloseTo(1, 3);
    expect(cur.a[0]).toBeCloseTo(ORB_PARAMS.thinking.a[0], 3);
    // o original não é mutado
    expect(ORB_PARAMS.idle.swirl).toBe(0);
  });

  it("reamostra bandas de qualquer tamanho e satura em 0..1", () => {
    const out = resampleBands([0, 1, 2], new Float32Array(5));
    expect(Array.from(out)).toEqual([0, 0.5, 1, 1, 1]);
    expect(Array.from(resampleBands([], new Float32Array(3)))).toEqual([0, 0, 0]);
  });

  it("deriva nível e bandas do medidor do microfone (piso 0,08)", () => {
    expect(deriveOrbAudio(undefined)).toBeNull();
    expect(deriveOrbAudio([])).toBeNull();
    const silent = deriveOrbAudio(Array(14).fill(0.08))!;
    expect(silent.level).toBe(0);
    expect(silent.bands.every((b) => b === 0)).toBe(true);
    const loud = deriveOrbAudio(Array(14).fill(1))!;
    expect(loud.level).toBe(1);
    const mid = deriveOrbAudio([
      0.12, 0.3, 0.7, 1, 0.42, 0.2, 0.1, 0.3, 0.8, 0.5, 0.2, 0.1, 0.4, 0.6,
    ])!;
    expect(mid.level).toBeGreaterThan(0.3);
    expect(mid.level).toBeLessThan(1);
    expect(mid.bands).toHaveLength(14);
  });

  it("simula envelope de fala com sílabas e pausas", () => {
    const samples = Array.from({ length: 400 }, (_, i) => synthSpeech(i * 0.02));
    expect(Math.max(...samples)).toBeGreaterThan(0.6);
    expect(Math.min(...samples)).toBe(0);
    expect(simulatedTarget("idle", 1)).toBeLessThan(0.1);
  });

  it("OrbSignal segue o áudio externo quando presente e simula quando ausente", () => {
    const ext = new OrbSignal();
    for (let i = 0; i < 60; i += 1) ext.tick(i / 60, "listening", { level: 0.9, bands: [1, 1] });
    expect(ext.level).toBeGreaterThan(0.85);
    expect(ext.bands).toHaveLength(ORB_BANDS);
    expect(ext.bands[0]).toBeGreaterThan(0.9);

    const sim = new OrbSignal();
    const levels: number[] = [];
    for (let i = 0; i < 300; i += 1) levels.push(sim.tick(i / 60, "speaking"));
    expect(Math.max(...levels) - Math.min(...levels)).toBeGreaterThan(0.3);
  });
});
