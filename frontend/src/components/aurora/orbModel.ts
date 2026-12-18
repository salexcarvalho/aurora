/**
 * Modelo puro (sem three.js) do núcleo de voz AURORA: paleta, parâmetros por
 * estado, interpolação entre estados e envelope de áudio simulado. Fica fora do
 * renderer para ser testável no jsdom e reaproveitado pelo fallback CSS.
 */

export type AuroraOrbState = "idle" | "listening" | "thinking" | "speaking";

export type RGB = readonly [number, number, number];

export const AURORA_PALETTE = {
  teal: "#2EE6C5",
  green: "#5BFFA0",
  violet: "#8B5CF6",
  blue: "#3B82F6",
} as const;

export const ORB_STATE_LABEL: Record<AuroraOrbState, string> = {
  idle: "Em espera",
  listening: "Ouvindo",
  thinking: "Pensando",
  speaking: "Falando",
};

export function hexToRgb(hex: string): RGB {
  return [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255) as unknown as RGB;
}

const TEAL = hexToRgb(AURORA_PALETTE.teal);
const GREEN = hexToRgb(AURORA_PALETTE.green);
const VIOLET = hexToRgb(AURORA_PALETTE.violet);
const BLUE = hexToRgb(AURORA_PALETTE.blue);

export type OrbParams = {
  /** Cor dominante, secundária e de borda (fresnel). */
  a: RGB;
  b: RGB;
  c: RGB;
  amp: number;
  freq: number;
  morph: number;
  swirl: number;
  ripple: number;
  pulse: number;
  breath: number;
  spin: number;
  ring: number;
  core: number;
};

/** Valores idênticos aos do protótipo 001 · Esfera holográfica. */
export const ORB_PARAMS: Record<AuroraOrbState, OrbParams> = {
  idle: {
    a: TEAL,
    b: BLUE,
    c: VIOLET,
    amp: 0.028,
    freq: 1.3,
    morph: 0.08,
    swirl: 0,
    ripple: 0,
    pulse: 0,
    breath: 0.02,
    spin: 0.12,
    ring: 0.45,
    core: 0.7,
  },
  listening: {
    a: GREEN,
    b: TEAL,
    c: BLUE,
    amp: 0.07,
    freq: 1.8,
    morph: 0.3,
    swirl: 0,
    ripple: 1,
    pulse: 0,
    breath: 0.025,
    spin: 0.22,
    ring: 0.8,
    core: 0.9,
  },
  thinking: {
    a: VIOLET,
    b: BLUE,
    c: TEAL,
    amp: 0.12,
    freq: 2.3,
    morph: 1.0,
    swirl: 1,
    ripple: 0,
    pulse: 0,
    breath: 0.01,
    spin: 0.9,
    ring: 1.0,
    core: 0.85,
  },
  speaking: {
    a: TEAL,
    b: VIOLET,
    c: GREEN,
    amp: 0.09,
    freq: 1.6,
    morph: 0.4,
    swirl: 0,
    ripple: 0,
    pulse: 1,
    breath: 0.03,
    spin: 0.3,
    ring: 0.9,
    core: 1.2,
  },
};

/** Parâmetros mutáveis (estado interpolado do renderer). */
export type MutableOrbParams = {
  -readonly [K in keyof OrbParams]: OrbParams[K] extends RGB ? [number, number, number] : number;
};

export function cloneParams(p: OrbParams): MutableOrbParams {
  return { ...p, a: [...p.a], b: [...p.b], c: [...p.c] } as MutableOrbParams;
}

const NUMERIC_KEYS = [
  "amp",
  "freq",
  "morph",
  "swirl",
  "ripple",
  "pulse",
  "breath",
  "spin",
  "ring",
  "core",
] as const;
const COLOR_KEYS = ["a", "b", "c"] as const;

/** Aproxima `cur` de `target` com decaimento exponencial (≈0,4 s de constante). */
export function easeParams(cur: MutableOrbParams, target: OrbParams, dt: number) {
  const k = 1 - Math.exp(-dt * 2.4);
  for (const key of COLOR_KEYS) {
    for (let i = 0; i < 3; i += 1) cur[key][i] += (target[key][i] - cur[key][i]) * k;
  }
  for (const key of NUMERIC_KEYS) cur[key] += (target[key] - cur[key]) * k;
  return cur;
}

export const ORB_BANDS = 32;

/** Fala sintética (mesmo envelope do shell.js) para quando não há análise do TTS. */
export function synthSpeech(t: number) {
  const syl = Math.max(0, Math.sin(t * 9.5)) * (0.55 + 0.45 * Math.sin(t * 2.1));
  return Math.min(1, syl * (Math.sin(t * 0.7) > -0.6 ? 1 : 0.1));
}

/** Nível-alvo simulado por estado (sem áudio real). */
export function simulatedTarget(state: AuroraOrbState, t: number) {
  switch (state) {
    case "speaking":
      return synthSpeech(t);
    case "listening":
      return 0.18 + 0.12 * Math.abs(Math.sin(t * 3.3)) * Math.abs(Math.sin(t * 1.3));
    case "thinking":
      return 0.22 + 0.08 * Math.sin(t * 5);
    default:
      return 0.05 + 0.03 * Math.sin(t * 1.2);
  }
}

/** Reamostra bandas de qualquer tamanho para `out.length` por interpolação linear. */
export function resampleBands(src: ArrayLike<number>, out: Float32Array) {
  const n = src.length;
  if (!n) {
    out.fill(0);
    return out;
  }
  for (let i = 0; i < out.length; i += 1) {
    const x = out.length === 1 ? 0 : (i / (out.length - 1)) * (n - 1);
    const i0 = Math.floor(x);
    const i1 = Math.min(n - 1, i0 + 1);
    const f = x - i0;
    const v = src[i0] * (1 - f) + src[i1] * f;
    out[i] = Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : 0;
  }
  return out;
}

/**
 * Converte o espectro do microfone do useVoice (14 barras com piso 0,08,
 * normalizadas por 170) em nível + bandas na escala do protótipo (bytes do
 * AnalyserNode / 255, nível = média × 2,6).
 */
export function deriveOrbAudio(levels: readonly number[] | undefined, floor = 0.08) {
  if (!levels?.length) return null;
  const scale = 170 / 255;
  const bands = levels.map((v) =>
    Number.isFinite(v) ? Math.min(1, Math.max(0, ((v - floor) / (1 - floor)) * scale)) : 0
  );
  const mean = bands.reduce((acc, v) => acc + v, 0) / bands.length;
  return { level: Math.min(1, mean * 2.6), bands };
}

/**
 * Sinal de áudio do orbe a cada frame. Usa o áudio externo quando presente;
 * senão simula por estado (incluindo o envelope de fala). Mesmo ataque/
 * relaxamento do protótipo.
 */
export class OrbSignal {
  level = 0;
  readonly bands = new Float32Array(ORB_BANDS);
  private readonly ext = new Float32Array(ORB_BANDS);

  tick(
    t: number,
    state: AuroraOrbState,
    external?: { level?: number; bands?: ArrayLike<number> | null }
  ) {
    let target: number;
    if (external && typeof external.level === "number") {
      target = Math.min(1, Math.max(0, external.level));
      if (external.bands && external.bands.length) {
        resampleBands(external.bands, this.ext);
        for (let i = 0; i < ORB_BANDS; i += 1)
          this.bands[i] += (this.ext[i] - this.bands[i]) * 0.35;
      } else {
        for (let i = 0; i < ORB_BANDS; i += 1)
          this.bands[i] += (target * (0.6 + 0.4 * Math.sin(t * 4 + i)) - this.bands[i]) * 0.2;
      }
    } else {
      target = simulatedTarget(state, t);
      for (let i = 0; i < ORB_BANDS; i += 1)
        this.bands[i] += (target * (0.6 + 0.4 * Math.sin(t * 4 + i)) - this.bands[i]) * 0.2;
    }
    this.level += (target - this.level) * (target > this.level ? 0.35 : 0.08);
    return this.level;
  }
}

/** Câmera e densidade visual do protótipo (compartilhadas por WebGL e Canvas 2D). */
export const ORB_VIEW = {
  /** FOV vertical da câmera, em graus. */
  fov: 35,
  /** Raio (em unidades do mundo) que precisa caber no menor lado do container. */
  fitRadius: 1.84,
  /** Raio do orbe (px CSS) no protótipo em 1280×800 — referência de densidade visual. */
  refOrbRadiusPx: 144,
  /** Tamanho base do ponto (px CSS) no protótipo com esse raio. */
  refPointPx: 1.77,
  maxDpr: 2,
  ticks: 120,
  tickRadius: 1.24,
} as const;

export type OrbRingSpec = {
  radius: number;
  tiltX: number;
  tiltZ: number;
  dashed: boolean;
  speed: number;
  satellite: boolean;
};

/** Três órbitas inclinadas (a do meio tracejada); só as contínuas têm satélite. */
export const ORB_RINGS: readonly OrbRingSpec[] = [
  { radius: 1.42, tiltX: 0.38, tiltZ: 0.32, dashed: false, speed: 0.35, satellite: true },
  { radius: 1.6, tiltX: -0.28, tiltZ: -0.5, dashed: true, speed: -0.22, satellite: false },
  { radius: 1.5, tiltX: 1.15, tiltZ: 0.85, dashed: false, speed: 0.16, satellite: true },
];

/** Nível de áudio do frame estático (reduced-motion) por estado. */
export function staticOrbLevel(state: AuroraOrbState) {
  if (state === "speaking") return 0.35;
  return state === "idle" ? 0.05 : 0.2;
}
