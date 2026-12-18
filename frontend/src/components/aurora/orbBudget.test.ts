import { describe, expect, it } from "vitest";
import {
  BUDGET_DEFAULTS,
  PointBudget,
  RESOLUTION_STEPS,
  clampPoints,
  isOverloaded,
} from "./orbBudget";

const WARMUP = 8;

/** Alimenta `n` frames iguais; devolve quantas vezes o orçamento mudou. */
function feed(budget: PointBudget, n: number, drawMs: number, intervalMs = 16.7) {
  let changes = 0;
  for (let i = 0; i < n; i += 1) if (budget.record(drawMs, intervalMs)) changes += 1;
  return changes;
}

describe("PointBudget", () => {
  it("começa com os pontos iniciais e escala 1", () => {
    const b = new PointBudget();
    expect(b.pointCount).toBe(BUDGET_DEFAULTS.initialPoints);
    expect(b.resolutionScale).toBe(1);
  });

  it("reduz os pontos quando a média passa de 12 ms", () => {
    const b = new PointBudget({ windowFrames: 5 });
    const changes = feed(b, WARMUP + 5, 20);
    expect(changes).toBe(1);
    expect(b.pointCount).toBeLessThan(BUDGET_DEFAULTS.initialPoints);
    expect(b.pointCount).toBeGreaterThanOrEqual(BUDGET_DEFAULTS.initialPoints * 0.6 - 1);
    expect(b.averageDrawMs).toBeCloseTo(20);
  });

  it("ignora o aquecimento e não mexe com frames rápidos", () => {
    const b = new PointBudget({ windowFrames: 5 });
    feed(b, WARMUP, 50); // aquecimento lento não conta
    expect(feed(b, 5, 2)).toBe(0);
    expect(b.pointCount).toBe(BUDGET_DEFAULTS.initialPoints);
  });

  it("respeita o mínimo e depois reduz a resolução interna", () => {
    const b = new PointBudget({ windowFrames: 4, minPoints: 1000, initialPoints: 1200 });
    feed(b, WARMUP + 4 * 12, 30);
    expect(b.pointCount).toBe(1000);
    expect(b.resolutionScale).toBe(RESOLUTION_STEPS[RESOLUTION_STEPS.length - 1]);
  });

  it("recupera resolução e pontos devagar quando há folga", () => {
    const b = new PointBudget({
      windowFrames: 4,
      minPoints: 1000,
      initialPoints: 1000,
      maxPoints: 2000,
    });
    feed(b, WARMUP + 4 * 4, 30);
    expect(b.resolutionScale).toBeLessThan(1);
    feed(b, 4 * 80, 1);
    expect(b.resolutionScale).toBe(1);
    expect(b.pointCount).toBeGreaterThan(1000);
  });

  it("reset descarta a janela em andamento", () => {
    const b = new PointBudget({ windowFrames: 5 });
    feed(b, WARMUP + 4, 30);
    b.reset();
    expect(feed(b, WARMUP + 4, 30)).toBe(0);
  });
});

describe("isOverloaded / clampPoints", () => {
  it("detecta custo de desenho acima do alvo", () => {
    expect(isOverloaded(13, 16.7, 16.7, 12)).toBe(true);
    expect(isOverloaded(5, 16.7, 16.7, 12)).toBe(false);
  });

  it("detecta intervalo bem acima do piso (raster fora do trecho medido)", () => {
    expect(isOverloaded(5, 40, 16.7, 12)).toBe(true);
    // monitor de 30 Hz: intervalo alto, mas é o piso.
    expect(isOverloaded(5, 33.4, 33.3, 12)).toBe(false);
  });

  it("limita e arredonda", () => {
    expect(clampPoints(10, 100, 200)).toBe(100);
    expect(clampPoints(999, 100, 200)).toBe(200);
    expect(clampPoints(150.6, 100, 200)).toBe(151);
  });
});
