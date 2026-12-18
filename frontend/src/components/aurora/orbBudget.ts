/**
 * Orçamento de frame do renderer Canvas 2D: mede o custo de cada frame e ajusta a
 * quantidade de pontos para manter ~60 fps em CPU fraca (ex.: Intel UHD sem GPU).
 * Lógica pura (sem DOM) para ser testável com relógio injetado.
 */

export type BudgetOptions = {
  /** Média de custo por frame (ms) acima da qual os pontos são reduzidos. */
  targetMs?: number;
  minPoints?: number;
  maxPoints?: number;
  initialPoints?: number;
  /** Frames por janela de avaliação. */
  windowFrames?: number;
};

export const BUDGET_DEFAULTS = {
  targetMs: 12,
  minPoints: 1200,
  maxPoints: 5000,
  initialPoints: 4200,
  windowFrames: 24,
} as const;

/** Escalas de resolução interna (fração do DPR) usadas depois de esgotar os pontos. */
export const RESOLUTION_STEPS = [1, 0.75, 0.55] as const;

/** Frames ignorados após (re)início: o JIT e o cache de sprites ainda estão aquecendo. */
const WARMUP_FRAMES = 8;
const SHRINK_FLOOR = 0.6;
const GROW_STEP = 1.12;
/** Só cresce se a média projetada ficar abaixo desta fração do alvo. */
const GROW_HEADROOM = 0.7;
/** Janelas "boas" seguidas exigidas antes de crescer (evita oscilar). */
const GROW_PATIENCE = 4;

export function clampPoints(n: number, min: number, max: number) {
  return Math.round(Math.min(max, Math.max(min, n)));
}

/**
 * Sobrecarga = custo de desenho acima do alvo OU intervalo entre frames bem acima do
 * piso observado (o raster do canvas software roda fora do trecho medido).
 */
export function isOverloaded(
  avgDrawMs: number,
  avgIntervalMs: number,
  baselineIntervalMs: number,
  targetMs: number
) {
  if (avgDrawMs > targetMs) return true;
  return avgIntervalMs > 22 && avgIntervalMs > baselineIntervalMs * 1.35;
}

export class PointBudget {
  readonly targetMs: number;
  readonly minPoints: number;
  readonly maxPoints: number;
  private readonly windowFrames: number;
  private points: number;
  private step = 0;
  private frames = 0;
  private warm = 0;
  private sumDraw = 0;
  private sumInterval = 0;
  private baseline = Infinity;
  private calm = 0;
  private lastAvgDraw = 0;

  constructor(opts: BudgetOptions = {}) {
    this.targetMs = opts.targetMs ?? BUDGET_DEFAULTS.targetMs;
    this.minPoints = opts.minPoints ?? BUDGET_DEFAULTS.minPoints;
    this.maxPoints = opts.maxPoints ?? BUDGET_DEFAULTS.maxPoints;
    this.windowFrames = opts.windowFrames ?? BUDGET_DEFAULTS.windowFrames;
    this.points = clampPoints(
      opts.initialPoints ?? BUDGET_DEFAULTS.initialPoints,
      this.minPoints,
      this.maxPoints
    );
  }

  get pointCount() {
    return this.points;
  }

  /** Fração do DPR em que o canvas deve renderizar (1 = nítido; cai só em CPU muito fraca). */
  get resolutionScale() {
    return RESOLUTION_STEPS[this.step];
  }

  /** Média de custo de desenho (ms) da última janela avaliada. */
  get averageDrawMs() {
    return this.lastAvgDraw;
  }

  /** Reinicia a janela (ao parar/retomar o loop ou redimensionar). */
  reset() {
    this.frames = 0;
    this.warm = 0;
    this.sumDraw = 0;
    this.sumInterval = 0;
    this.baseline = Infinity;
    this.calm = 0;
  }

  /**
   * Registra um frame. Devolve `true` quando a quantidade de pontos ou a resolução
   * interna mudou. `intervalMs` é o tempo desde o frame anterior (0 se desconhecido).
   */
  record(drawMs: number, intervalMs: number): boolean {
    if (this.warm < WARMUP_FRAMES) {
      this.warm += 1;
      return false;
    }
    this.sumDraw += drawMs;
    this.sumInterval += intervalMs;
    if (intervalMs > 4) this.baseline = Math.min(this.baseline, intervalMs);
    this.frames += 1;
    if (this.frames < this.windowFrames) return false;

    const avgDraw = this.sumDraw / this.frames;
    const avgInterval = this.sumInterval / this.frames;
    this.lastAvgDraw = avgDraw;
    this.sumDraw = 0;
    this.sumInterval = 0;
    this.frames = 0;
    return this.evaluate(avgDraw, avgInterval);
  }

  private evaluate(avgDraw: number, avgInterval: number): boolean {
    const before = this.points;
    const beforeStep = this.step;
    if (isOverloaded(avgDraw, avgInterval, this.baseline, this.targetMs)) {
      this.calm = 0;
      this.shrink(avgDraw, avgInterval);
    } else {
      this.calm += 1;
      this.grow(avgDraw);
    }
    return this.points !== before || this.step !== beforeStep;
  }

  /** Reduz pontos; com os pontos no mínimo, reduz a resolução interna. */
  private shrink(avgDraw: number, avgInterval: number) {
    if (this.points <= this.minPoints) {
      this.step = Math.min(RESOLUTION_STEPS.length - 1, this.step + 1);
      return;
    }
    const over = Math.max(avgDraw / this.targetMs, avgInterval / Math.max(1, this.baseline) / 1.35);
    const factor = Math.max(SHRINK_FLOOR, Math.min(0.9, 0.95 / over));
    this.points = clampPoints(this.points * factor, this.minPoints, this.maxPoints);
  }

  /** Recupera primeiro a resolução e depois os pontos, devagar e só com folga. */
  private grow(avgDraw: number) {
    const projected = avgDraw * GROW_STEP;
    if (this.calm < GROW_PATIENCE || projected >= this.targetMs * GROW_HEADROOM) return;
    this.calm = 0;
    if (this.step > 0) this.step -= 1;
    else if (this.points < this.maxPoints) {
      this.points = clampPoints(this.points * GROW_STEP, this.minPoints, this.maxPoints);
    }
  }
}
