/**
 * Geometria e deformação do renderer Canvas 2D: esfera de pontos (Fibonacci),
 * grade da malha, matriz de rotação e a mesma função de deslocamento do vertex
 * shader (`displaced` em shaders.ts), portada para JS.
 */
import { snoise3 } from "./orbNoise";

const HALF_PI = Math.PI / 2;
const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));
const BAND_SLOTS = 16;

/** Direções unitárias + dados estáticos de banda (longitude → espectro). */
export class DirectionSet {
  count = 0;
  readonly x: Float32Array;
  readonly y: Float32Array;
  readonly z: Float32Array;
  readonly band0: Uint8Array;
  readonly band1: Uint8Array;
  readonly bandFrac: Float32Array;

  constructor(capacity: number) {
    this.x = new Float32Array(capacity);
    this.y = new Float32Array(capacity);
    this.z = new Float32Array(capacity);
    this.band0 = new Uint8Array(capacity);
    this.band1 = new Uint8Array(capacity);
    this.bandFrac = new Float32Array(capacity);
  }

  get capacity() {
    return this.x.length;
  }

  set(i: number, x: number, y: number, z: number) {
    this.x[i] = x;
    this.y[i] = y;
    this.z[i] = z;
    const bi = (Math.abs(Math.atan2(z, x)) / Math.PI) * (BAND_SLOTS - 1);
    const b0 = Math.floor(bi);
    this.band0[i] = b0;
    this.band1[i] = Math.min(b0 + 1, BAND_SLOTS - 1);
    this.bandFrac[i] = bi - b0;
  }
}

/** Preenche `set` com `n` pontos distribuídos uniformemente (espiral de Fibonacci). */
export function fillFibonacci(set: DirectionSet, n: number) {
  const count = Math.min(n, set.capacity);
  for (let i = 0; i < count; i += 1) {
    const y = 1 - (2 * (i + 0.5)) / count;
    const r = Math.sqrt(Math.max(0, 1 - y * y));
    const phi = i * GOLDEN_ANGLE;
    set.set(i, Math.cos(phi) * r, y, Math.sin(phi) * r);
  }
  set.count = count;
  return set;
}

/**
 * Malha da esfera: meridianos e paralelos como polilinhas. `strips` guarda o
 * índice inicial e o tamanho de cada polilinha dentro do `DirectionSet`.
 */
export type WireGrid = { dirs: DirectionSet; strips: Array<{ start: number; length: number }> };

export function buildWireGrid(meridians = 16, meridianSegs = 32, parallels = 8, parallelSegs = 64) {
  const total = meridians * (meridianSegs + 1) + parallels * (parallelSegs + 1);
  const dirs = new DirectionSet(total);
  const strips: WireGrid["strips"] = [];
  let n = 0;
  for (let m = 0; m < meridians; m += 1) {
    const lon = (m / meridians) * Math.PI * 2;
    strips.push({ start: n, length: meridianSegs + 1 });
    for (let s = 0; s <= meridianSegs; s += 1) {
      const lat = -HALF_PI + (s / meridianSegs) * Math.PI;
      const c = Math.cos(lat);
      dirs.set(n, Math.cos(lon) * c, Math.sin(lat), Math.sin(lon) * c);
      n += 1;
    }
  }
  for (let p = 1; p <= parallels; p += 1) {
    const lat = -HALF_PI + (p / (parallels + 1)) * Math.PI;
    const c = Math.cos(lat);
    strips.push({ start: n, length: parallelSegs + 1 });
    for (let s = 0; s <= parallelSegs; s += 1) {
      const lon = (s / parallelSegs) * Math.PI * 2;
      dirs.set(n, Math.cos(lon) * c, Math.sin(lat), Math.sin(lon) * c);
      n += 1;
    }
  }
  dirs.count = n;
  return { dirs, strips } satisfies WireGrid;
}

/** Matriz 3×3 (linha a linha) de uma rotação Euler XYZ — mesma convenção do three.js. */
export function eulerXYZ(rx: number, ry: number, rz: number, out: Float64Array | number[]) {
  const a = Math.cos(rx);
  const b = Math.sin(rx);
  const c = Math.cos(ry);
  const d = Math.sin(ry);
  const e = Math.cos(rz);
  const f = Math.sin(rz);
  const ae = a * e;
  const af = a * f;
  const be = b * e;
  const bf = b * f;
  out[0] = c * e;
  out[1] = -c * f;
  out[2] = d;
  out[3] = af + be * d;
  out[4] = ae - bf * d;
  out[5] = -b * c;
  out[6] = bf - ae * d;
  out[7] = be + af * d;
  out[8] = a * c;
  return out;
}

/** Parâmetros de deformação do frame (uniforms do shader). */
export type DeformFrame = {
  t: number;
  level: number;
  amp: number;
  freq: number;
  morph: number;
  swirl: number;
  ripple: number;
  pulse: number;
  breath: number;
  /** 16 bandas (média de pares das 32). */
  bands: ArrayLike<number>;
  /** Rotação do orbe (3×3, linha a linha). */
  rot: ArrayLike<number>;
};

/** Saída reutilizável de `displace` (sem alocar por ponto). */
export type DeformSample = {
  disp: number;
  /** Fresnel 0..1 (0 = de frente, 1 = na borda). */
  edge: number;
  /** z da direção no espaço da câmera (1 = voltado para a câmera). */
  depth: number;
  /** Coordenada vertical que modula a cor (q.y + ruído). */
  qy: number;
  /** Direção rotacionada para o espaço da câmera. */
  vx: number;
  vy: number;
  vz: number;
};

export const newSample = (): DeformSample => ({
  disp: 0,
  edge: 0,
  depth: 0,
  qy: 0,
  vx: 0,
  vy: 0,
  vz: 0,
});

/** Constantes por frame derivadas dos uniforms (hoisting do que não depende do ponto). */
export type DeformConsts = {
  noiseAmp: number;
  morphAmp: number;
  bandGain: number;
  rippleAmp: number;
  pulseAmp: number;
  breathTerm: number;
  twist: boolean;
  useMorph: boolean;
  useWave: boolean;
};

export function deformConsts(f: DeformFrame): DeformConsts {
  return {
    noiseAmp: f.amp * (1 + f.level * 2.4),
    morphAmp: f.morph * 0.07,
    bandGain: 0.06 + 0.32 * f.pulse + 0.14 * f.ripple,
    rippleAmp: f.ripple * (0.03 + 0.13 * f.level),
    pulseAmp: f.pulse * (0.015 + 0.1 * f.level),
    breathTerm: f.breath * Math.sin(f.t * 1.4) + f.level * 0.1,
    twist: f.swirl > 1e-3,
    useMorph: f.morph * 0.07 > 1e-3,
    useWave: f.ripple > 1e-3 || f.pulse > 1e-3,
  };
}

function waveTerm(f: DeformFrame, k: DeformConsts, edge: number, th: number) {
  const ripple = k.rippleAmp * edge * edge * Math.sin(th * 9 + f.t * 7);
  return ripple + k.pulseAmp * Math.sin(th * 6 - f.t * 9);
}

/** Porte de `displaced()` (shaders.ts): calcula o deslocamento radial do ponto `i`. */
export function displace(
  set: DirectionSet,
  i: number,
  f: DeformFrame,
  k: DeformConsts,
  out: DeformSample
) {
  const dx = set.x[i];
  const dy = set.y[i];
  const dz = set.z[i];
  const r = f.rot;
  const vz = r[6] * dx + r[7] * dy + r[8] * dz;
  out.vx = r[0] * dx + r[1] * dy + r[2] * dz;
  out.vy = r[3] * dx + r[4] * dy + r[5] * dz;
  out.vz = vz;

  let qx = dx;
  let qz = dz;
  if (k.twist) {
    const tw = f.swirl * 1.3 * Math.sin(dy * 3 + f.t * 1.6);
    const c = Math.cos(tw);
    const s = Math.sin(tw);
    qx = c * dx - s * dz;
    qz = s * dx + c * dz;
  }
  const t = f.t;
  const fq = f.freq;
  const n = snoise3(qx * fq, dy * fq + t * 0.35, qz * fq + t * 0.2);
  let disp = n * k.noiseAmp + k.breathTerm;
  if (k.useMorph) {
    const f2 = fq * 2.3;
    disp += snoise3(qx * f2 + t * 0.55, dy * f2 - t * 0.3, qz * f2) * k.morphAmp;
  }
  const band =
    f.bands[set.band0[i]] * (1 - set.bandFrac[i]) + f.bands[set.band1[i]] * set.bandFrac[i];
  disp += band * k.bandGain;

  const th = Math.acos(Math.min(1, Math.abs(vz)));
  const edge = th / HALF_PI;
  if (k.useWave) disp += waveTerm(f, k, edge, th);

  out.disp = disp;
  out.edge = edge;
  out.depth = vz;
  out.qy = dy + n * 0.35;
}

export const smoothstep = (e0: number, e1: number, x: number) => {
  const t = Math.min(1, Math.max(0, (x - e0) / (e1 - e0)));
  return t * t * (3 - 2 * t);
};
