/**
 * Renderer Canvas 2D do núcleo AURORA: mesmo visual do renderer WebGL (esfera de
 * pontos com deformação por voz, malha, núcleo, 3 órbitas e anel de ticks) para
 * máquinas sem WebGL (ex.: Chrome com aceleração de hardware desligada).
 *
 * Tudo roda na CPU, então o custo é controlado: pontos e brilhos são sprites
 * pré-renderizados (`drawImage`), a soma de luz usa `globalCompositeOperation =
 * "lighter"` (sem ordenação) e a quantidade de pontos se ajusta ao tempo medido
 * por frame (`PointBudget`). Carregado só via `import()` dinâmico pelo AuroraOrb.
 */
import {
  ORB_BANDS,
  ORB_PARAMS,
  ORB_RINGS,
  ORB_VIEW,
  OrbSignal,
  cloneParams,
  easeParams,
  staticOrbLevel,
  type MutableOrbParams,
} from "./orbModel";
import type { OrbInput, OrbRenderer } from "./orbRenderer";
import { PointBudget, type BudgetOptions } from "./orbBudget";
import {
  DirectionSet,
  buildWireGrid,
  deformConsts,
  displace,
  eulerXYZ,
  fillFibonacci,
  newSample,
  smoothstep,
  type DeformConsts,
  type DeformFrame,
  type DeformSample,
} from "./orbCloud";
import { EDGE_STEPS, HUE_STEPS, SpriteBank, WHITE_STEPS, cssRgb, tintIndex } from "./orbSprites";

export type Orb2DOptions = {
  host: HTMLElement;
  getInput: () => OrbInput;
  /** Relógio de alta resolução (ms). Injetável para testar a degradação adaptativa. */
  now?: () => number;
  budget?: BudgetOptions;
};

export type OrbRenderer2D = OrbRenderer & {
  /** Pontos desenhados por frame (cai quando o frame passa do orçamento). */
  getPointCount(): number;
  /** Média de custo de desenho (ms) da última janela medida. */
  getFrameMs(): number;
};

/** Pontos do renderer WebGL (icosfera detail 30) — referência de densidade. */
const REF_POINTS = 9600;
/** Fração do tamanho do ponto que compensa ter menos pontos que o WebGL. */
const SIZE_COMP = 0.82;
/** Ganho de alpha que compensa a menor cobertura (menos pontos). */
const ALPHA_COMP = 2.9;
/** Teto do brilho multiplicativo (no shader a cor satura em 1 antes do blend). */
const BRIGHT_CAP = 2;
const RING_SEGS = 96;
const WIRE_CHUNK = 10;
const CORE_RADIUS = 0.42;
const CORE_STOPS = [0, 0.25, 0.5, 0.7, 0.85, 0.95, 1] as const;
const MIN_ALPHA = 0.008;
/** Abaixo desta fração dos pontos máximos a malha é cortada (CPU muito fraca). */
const WIRE_MIN_FRACTION = 0.45;
const DEBUG_EVERY = 30;
/** Linhas AA de 1 px saem mais fracas que as de 1 px de device do WebGL. */
const LINE_GAIN = 1.4;
/** Reforço do brilho central (o WebGL soma ~9,6 mil pontos sobrepostos ali). */
const CORE_GAIN = 1.25;
/** Lado do quadrado (fração do tamanho do ponto) que iguala a energia do sprite suave. */
const SQUARE_SCALE = 0.8;
/** A partir deste tamanho de ponto (px de device) os sprites suaves valem o custo. */
const SPRITE_MIN_DEVICE_PX = 4;
const TONES = HUE_STEPS * EDGE_STEPS * WHITE_STEPS;

type Ctx = CanvasRenderingContext2D;

type View = {
  w: number;
  h: number;
  pr: number;
  cx: number;
  cy: number;
  dist: number;
  focal: number;
  orbPx: number;
  /** Tamanho desejado do ponto (px CSS) e piso. */
  desired: number;
  minPx: number;
  gain: number;
  wireGain: number;
  lineWidth: number;
};

export function computeView(w: number, h: number, pr: number): View {
  const aspect = w / h;
  const visH = aspect >= 1 ? ORB_VIEW.fitRadius * 2 : (ORB_VIEW.fitRadius * 2) / aspect;
  const tanHalf = Math.tan((ORB_VIEW.fov * Math.PI) / 360);
  const dist = visH / 2 / tanHalf;
  const orbPx = h / visH;
  const desired = ORB_VIEW.refPointPx * (orbPx / ORB_VIEW.refOrbRadiusPx);
  const minPx = 1 / pr + 0.35;
  const actual = Math.max(desired, minPx);
  return {
    w,
    h,
    pr,
    cx: w / 2,
    cy: h / 2,
    dist,
    focal: h / 2 / tanHalf,
    orbPx,
    desired,
    minPx,
    gain: Math.min(1, (desired / actual) ** 2 * 1.15),
    wireGain: Math.min(1, Math.max(0.35, (orbPx * pr) / ORB_VIEW.refOrbRadiusPx)),
    lineWidth: Math.max(0.75, 1 / pr),
  };
}

type RingGeom = {
  rot: number[];
  /** Círculo projetado (x,y intercalados) — só muda no resize. */
  screen: Float32Array;
};

/** Pose por frame que independe do estado de áudio. */
type Pose = {
  rotY: number;
  spins: number[];
};

function toneIndex(s: DeformSample, t: number) {
  const k = 0.5 + 0.5 * Math.sin(s.qy * 2.6 + t * 0.4);
  const hue = Math.round(smoothstep(0.15, 0.85, k) * (HUE_STEPS - 1));
  const edge = Math.round(s.edge * s.edge * (EDGE_STEPS - 1));
  const white = Math.round(smoothstep(0.25, 0.55, s.disp) * (WHITE_STEPS - 1));
  return tintIndex(hue, edge, white);
}

class OrbScene {
  readonly canvas: HTMLCanvasElement;
  readonly budget: PointBudget;
  private readonly ctx: Ctx;
  private readonly getInput: () => OrbInput;
  private readonly signal = new OrbSignal();
  private readonly cur: MutableOrbParams;
  private readonly cloud: DirectionSet;
  private readonly wire = buildWireGrid(12, 32, 6, 56);
  private readonly wireX: Float32Array;
  private readonly wireY: Float32Array;
  private readonly wireA: Float32Array;
  private readonly wireTone: Uint8Array;
  private readonly sample = newSample();
  private readonly ptX: Float32Array;
  private readonly ptY: Float32Array;
  private readonly ptSize: Float32Array;
  private readonly ptAlpha: Float32Array;
  private readonly ptTone: Uint8Array;
  private readonly order: Uint16Array;
  private readonly tonesCount = new Uint32Array(TONES + 1);
  private readonly tonesCursor = new Uint32Array(TONES);
  private readonly rot = new Float64Array(9);
  private readonly bands16 = new Float32Array(16);
  private readonly pose: Pose = { rotY: 0, spins: ORB_RINGS.map(() => 0) };
  private rings: RingGeom[] = [];
  private view: View | null = null;
  private bank: SpriteBank | null = null;
  private spriteSize = 0;
  private simT = 0;

  constructor(canvas: HTMLCanvasElement, ctx: Ctx, getInput: () => OrbInput, budget: PointBudget) {
    this.canvas = canvas;
    this.ctx = ctx;
    this.getInput = getInput;
    this.budget = budget;
    this.cur = cloneParams(ORB_PARAMS[getInput().state]);
    this.cloud = new DirectionSet(budget.maxPoints);
    fillFibonacci(this.cloud, budget.pointCount);
    const max = budget.maxPoints;
    this.ptX = new Float32Array(max);
    this.ptY = new Float32Array(max);
    this.ptSize = new Float32Array(max);
    this.ptAlpha = new Float32Array(max);
    this.ptTone = new Uint8Array(max);
    this.order = new Uint16Array(max);
    const total = this.wire.dirs.capacity;
    this.wireX = new Float32Array(total);
    this.wireY = new Float32Array(total);
    this.wireA = new Float32Array(total);
    this.wireTone = new Uint8Array(total);
  }

  get pointCount() {
    return this.cloud.count;
  }

  get hasSize() {
    return this.view !== null;
  }

  /** Aplica o orçamento atual (pontos e resolução interna) à cena. */
  applyBudget() {
    if (this.cloud.count !== this.budget.pointCount)
      fillFibonacci(this.cloud, this.budget.pointCount);
    if (this.view && this.view.pr !== this.targetRatio()) {
      this.resize(this.view.w, this.view.h);
    } else this.ensureBank();
    this.publish();
  }

  publish() {
    this.canvas.dataset.auroraOrbPoints = String(this.cloud.count);
    this.canvas.dataset.auroraOrbScale = this.budget.resolutionScale.toFixed(2);
  }

  private targetRatio() {
    const dpr = Math.min(ORB_VIEW.maxDpr, window.devicePixelRatio || 1);
    return Math.max(0.5, dpr * this.budget.resolutionScale);
  }

  resize(w: number, h: number) {
    const pr = this.targetRatio();
    const view = computeView(w, h, pr);
    this.view = view;
    this.canvas.width = Math.max(1, Math.round(w * pr));
    this.canvas.height = Math.max(1, Math.round(h * pr));
    this.rings = ORB_RINGS.map((spec) => this.buildRing(spec, view));
    this.ensureBank();
  }

  private buildRing(spec: (typeof ORB_RINGS)[number], view: View): RingGeom {
    const rot = Array.from(eulerXYZ(spec.tiltX, 0, spec.tiltZ, new Float64Array(9)));
    const screen = new Float32Array((RING_SEGS + 1) * 2);
    for (let k = 0; k <= RING_SEGS; k += 1) {
      const phi = (k / RING_SEGS) * Math.PI * 2;
      const [x, y] = this.projectRing(
        rot,
        spec.radius * Math.cos(phi),
        spec.radius * Math.sin(phi),
        view
      );
      screen[k * 2] = x;
      screen[k * 2 + 1] = y;
    }
    return { rot, screen };
  }

  /** Projeta (x, 0, z) local do anel, já rotacionado pelo grupo, para a tela. */
  private projectRing(rot: ArrayLike<number>, x: number, z: number, v: View) {
    const wx = rot[0] * x + rot[2] * z;
    const wy = rot[3] * x + rot[5] * z;
    const wz = rot[6] * x + rot[8] * z;
    const k = v.focal / (v.dist - wz);
    return [v.cx + wx * k, v.cy - wy * k] as const;
  }

  /** Tamanho do ponto na tela (px CSS) já com a compensação de densidade. */
  private pointBase(v: View) {
    return v.desired * SIZE_COMP * Math.sqrt(REF_POINTS / Math.max(1, this.cloud.count));
  }

  private ensureBank() {
    const v = this.view;
    if (!v) return;
    const size = Math.round(this.pointBase(v) * v.pr * 1.6);
    if (this.bank && size === this.spriteSize) return;
    this.spriteSize = size;
    this.bank = new SpriteBank(size);
  }

  // ---------- Frame ----------

  draw(now: number, dt: number, staticFrame: boolean) {
    const v = this.view;
    if (!v) return;
    const input = this.getInput();
    const target = ORB_PARAMS[input.state];
    const tt = now / 1000;
    const level = this.advance(input, target, tt, dt, staticFrame);
    const cur = this.cur;
    const bank = this.bank;
    if (!bank) return;
    bank.update(cur.a, cur.b, cur.c);

    this.updatePose(tt, dt, level, staticFrame);
    const T = staticFrame ? 2.4 : this.simT;
    const frame = this.deformFrame(T, level);
    const consts = deformConsts(frame);

    const ctx = this.ctx;
    ctx.setTransform(v.pr, 0, 0, v.pr, 0, 0);
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
    ctx.clearRect(0, 0, v.w, v.h);
    ctx.globalCompositeOperation = "lighter";

    this.drawGlows(v, bank, level);
    this.drawCore(v, level, tt);
    this.drawPoints(v, bank, frame, consts, level);
    if (this.cloud.count >= this.budget.maxPoints * WIRE_MIN_FRACTION) {
      this.drawWire(v, bank, frame, consts, level);
    }
    this.drawRings(v, bank);
    this.drawTicks(v, tt, level);
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = "source-over";
  }

  /** Atualiza sinal de áudio, parâmetros interpolados e relógio de simulação. */
  private advance(
    input: OrbInput,
    target: (typeof ORB_PARAMS)[keyof typeof ORB_PARAMS],
    tt: number,
    dt: number,
    staticFrame: boolean
  ) {
    const signal = this.signal;
    let level: number;
    if (staticFrame) {
      Object.assign(this.cur, cloneParams(target));
      level = staticOrbLevel(input.state);
      signal.level = level;
      for (let i = 0; i < ORB_BANDS; i += 1)
        signal.bands[i] = level * (0.6 + 0.4 * Math.sin(1.7 * i));
    } else {
      level = signal.tick(tt, input.state, input.level === undefined ? undefined : input);
      easeParams(this.cur, target, dt);
    }
    this.simT += dt * (1 + level * 0.7);
    return level;
  }

  private updatePose(tt: number, dt: number, level: number, staticFrame: boolean) {
    const cur = this.cur;
    const pose = this.pose;
    pose.rotY = staticFrame ? 0.6 : pose.rotY + dt * cur.spin * (1 + level);
    const rotX = 0.32 + Math.sin(tt * 0.21) * 0.08 + cur.swirl * Math.sin(tt * 0.9) * 0.25;
    const rotZ = cur.swirl * Math.sin(tt * 0.6) * 0.15;
    eulerXYZ(rotX, pose.rotY, rotZ, this.rot);
    ORB_RINGS.forEach((spec, i) => {
      pose.spins[i] = staticFrame
        ? spec.speed * 4
        : pose.spins[i] + dt * spec.speed * (0.5 + cur.ring * 1.2 + level);
    });
  }

  private deformFrame(T: number, level: number): DeformFrame {
    const cur = this.cur;
    const bands = this.signal.bands;
    for (let i = 0; i < 16; i += 1) this.bands16[i] = (bands[i * 2] + bands[i * 2 + 1]) * 0.5;
    return {
      t: T,
      level,
      amp: cur.amp,
      freq: cur.freq,
      morph: cur.morph,
      swirl: cur.swirl,
      ripple: cur.ripple,
      pulse: cur.pulse,
      breath: cur.breath,
      bands: this.bands16,
      rot: this.rot,
    };
  }

  // ---------- Camadas ----------

  /**
   * Pontos. Em Chrome sem GPU o `drawImage` custa ~7 µs por chamada (medido: 4000
   * sprites ≈ 30 ms/frame) contra ~0,4 µs do `fillRect` com antialias, então os
   * pontos pequenos viram quadrados sub-pixel agrupados por tom (um `fillStyle` por
   * tom). Só pontos grandes (orbe maior que ~700 px) usam os sprites suaves.
   */
  private drawPoints(v: View, bank: SpriteBank, f: DeformFrame, k: DeformConsts, level: number) {
    const n = this.projectPoints(v, f, k, level);
    const base = this.pointBase(v);
    if (base * v.pr >= SPRITE_MIN_DEVICE_PX) this.paintSprites(bank, n);
    else this.paintSquares(bank, n);
  }

  /** Deforma e projeta todos os pontos; devolve a ordem por tom em `this.order`. */
  private projectPoints(v: View, f: DeformFrame, k: DeformConsts, level: number) {
    const s = this.sample;
    const cloud = this.cloud;
    const n = cloud.count;
    const base = this.pointBase(v);
    const gain = v.gain * ALPHA_COMP;
    const alphaLevel = 0.3 + level * 0.35;
    const counts = this.tonesCount;
    counts.fill(0);
    for (let i = 0; i < n; i += 1) {
      displace(cloud, i, f, k, s);
      const pos = Math.max(s.disp, 0);
      const scale = 1 + s.disp;
      const depth = v.dist - s.vz * scale;
      const inv = v.focal / depth;
      const bright = Math.min(BRIGHT_CAP, 0.85 + 2.2 * pos);
      const depthA = 0.18 + 0.82 * smoothstep(-0.7, 0.9, s.depth);
      const al = depthA * (alphaLevel + 0.22 * s.edge) * gain * bright;
      const tone = toneIndex(s, f.t);
      this.ptX[i] = v.cx + s.vx * scale * inv;
      this.ptY[i] = v.cy - s.vy * scale * inv;
      this.ptSize[i] = Math.max(v.minPx, base * (v.dist / depth) * (1 + pos * 2));
      this.ptAlpha[i] = al < MIN_ALPHA ? 0 : Math.min(1, al);
      this.ptTone[i] = tone;
      counts[tone + 1] += 1;
    }
    for (let t = 1; t < counts.length; t += 1) counts[t] += counts[t - 1];
    const cursor = this.tonesCursor;
    cursor.set(counts.subarray(0, cursor.length));
    for (let i = 0; i < n; i += 1) this.order[cursor[this.ptTone[i]]++] = i;
    return n;
  }

  private paintSquares(bank: SpriteBank, n: number) {
    const ctx = this.ctx;
    let tone = -1;
    for (let j = 0; j < n; j += 1) {
      const i = this.order[j];
      const al = this.ptAlpha[i];
      if (al === 0) continue;
      if (this.ptTone[i] !== tone) {
        tone = this.ptTone[i];
        ctx.fillStyle = bank.css[tone];
      }
      const size = this.ptSize[i] * SQUARE_SCALE;
      ctx.globalAlpha = al;
      ctx.fillRect(this.ptX[i] - size / 2, this.ptY[i] - size / 2, size, size);
    }
  }

  private paintSprites(bank: SpriteBank, n: number) {
    const ctx = this.ctx;
    for (let i = 0; i < n; i += 1) {
      const al = this.ptAlpha[i];
      if (al === 0) continue;
      const size = this.ptSize[i];
      ctx.globalAlpha = al;
      ctx.drawImage(
        bank.points[this.ptTone[i]],
        this.ptX[i] - size / 2,
        this.ptY[i] - size / 2,
        size,
        size
      );
    }
  }

  private drawWire(v: View, bank: SpriteBank, f: DeformFrame, k: DeformConsts, level: number) {
    const { dirs, strips } = this.wire;
    const s = this.sample;
    const gain = v.wireGain * 1.3;
    for (let i = 0; i < dirs.count; i += 1) {
      displace(dirs, i, f, k, s);
      const scale = 1.002 * (1 + s.disp);
      const inv = v.focal / (v.dist - s.vz * scale);
      this.wireX[i] = v.cx + s.vx * scale * inv;
      this.wireY[i] = v.cy - s.vy * scale * inv;
      const depthA = 0.06 + 0.94 * smoothstep(-0.5, 0.9, s.depth);
      this.wireA[i] = depthA * (0.05 + 0.12 * s.edge * s.edge + level * 0.08) * gain;
      this.wireTone[i] = toneIndex(s, f.t);
    }
    const ctx = this.ctx;
    ctx.lineWidth = v.lineWidth;
    for (const strip of strips) {
      for (let from = 0; from < strip.length - 1; from += WIRE_CHUNK) {
        this.strokeChunk(bank, strip.start + from, Math.min(strip.length - 1 - from, WIRE_CHUNK));
      }
    }
  }

  private strokeChunk(bank: SpriteBank, first: number, segments: number) {
    const ctx = this.ctx;
    const mid = first + (segments >> 1);
    ctx.globalAlpha = Math.min(1, this.wireA[mid]);
    ctx.strokeStyle = bank.css[this.wireTone[mid]];
    ctx.beginPath();
    ctx.moveTo(this.wireX[first], this.wireY[first]);
    for (let j = 1; j <= segments; j += 1) ctx.lineTo(this.wireX[first + j], this.wireY[first + j]);
    ctx.stroke();
  }

  private drawGlow(sprite: HTMLCanvasElement, v: View, sizeWorld: number, opacity: number) {
    const size = sizeWorld * v.orbPx;
    this.ctx.globalAlpha = Math.min(1, opacity);
    this.ctx.drawImage(sprite, v.cx - size / 2, v.cy - size / 2, size, size);
  }

  private drawGlows(v: View, bank: SpriteBank, level: number) {
    const cur = this.cur;
    this.drawGlow(bank.glowB, v, 4.4 + level * 0.8, 0.16 + level * 0.25);
    this.drawGlow(bank.glowA, v, (1.5 + level * 1.4) * cur.core, (0.55 + level * 0.45) * CORE_GAIN);
  }

  /** Núcleo fresnel: gradiente radial com `pow(cos, 2.2)` do fragment shader. */
  private drawCore(v: View, level: number, tt: number) {
    const cur = this.cur;
    const radius = CORE_RADIUS * (1 + level * 0.25 + Math.sin(tt * 1.4) * 0.02) * v.orbPx;
    const intensity = cur.core * (0.6 + level * 1.2) * 1.4;
    const ctx = this.ctx;
    const g = ctx.createRadialGradient(v.cx, v.cy, 0, v.cx, v.cy, radius);
    for (const rho of CORE_STOPS) {
      const c = Math.max(0, 1 - rho * rho) ** 1.1;
      const k = c * 0.32 * intensity;
      const rgb = [0, 1, 2].map((ch) => (cur.c[ch] + (cur.a[ch] - cur.c[ch]) * c) * k);
      const m = Math.max(rgb[0], rgb[1], rgb[2], 1e-4);
      g.addColorStop(rho, `rgba(${rgb.map((x) => byte255(x / m)).join(",")},${Math.min(1, m)})`);
    }
    ctx.globalAlpha = 1;
    ctx.fillStyle = g;
    ctx.fillRect(v.cx - radius, v.cy - radius, radius * 2, radius * 2);
  }

  private drawRings(v: View, bank: SpriteBank) {
    const cur = this.cur;
    const ctx = this.ctx;
    ctx.lineWidth = v.lineWidth;
    ORB_RINGS.forEach((spec, i) => {
      const geo = this.rings[i];
      const color = spec.dashed ? cur.c : cur.a;
      ctx.globalAlpha = Math.min(1, cur.ring * (spec.dashed ? 0.4 : 0.5) * LINE_GAIN);
      ctx.strokeStyle = cssRgb(color[0], color[1], color[2]);
      const dashing = spec.dashed;
      if (dashing) {
        ctx.setLineDash([0.05 * v.orbPx, 0.06 * v.orbPx]);
        ctx.lineDashOffset = this.pose.spins[i] * spec.radius * v.orbPx;
      }
      ctx.beginPath();
      ctx.moveTo(geo.screen[0], geo.screen[1]);
      for (let k = 1; k <= RING_SEGS; k += 1) ctx.lineTo(geo.screen[k * 2], geo.screen[k * 2 + 1]);
      ctx.stroke();
      if (dashing) ctx.setLineDash([]);
      if (spec.satellite) this.drawSatellite(v, bank, spec, geo, this.pose.spins[i]);
    });
  }

  private drawSatellite(
    v: View,
    bank: SpriteBank,
    spec: (typeof ORB_RINGS)[number],
    geo: RingGeom,
    spin: number
  ) {
    const lx = spec.radius * Math.cos(spin);
    const lz = -spec.radius * Math.sin(spin);
    const [x, y] = this.projectRing(geo.rot, lx, lz, v);
    const wz = geo.rot[6] * lx + geo.rot[8] * lz;
    const size = (0.16 * v.focal) / (v.dist - wz);
    this.ctx.globalAlpha = Math.min(1, 0.5 + this.cur.ring * 0.5);
    this.ctx.drawImage(bank.glowA, x - size / 2, y - size / 2, size, size);
  }

  /** Anel de 120 ticks no plano da tela — equalizador radial. */
  private drawTicks(v: View, tt: number, level: number) {
    const cur = this.cur;
    const ctx = this.ctx;
    const n = ORB_VIEW.ticks;
    const r0 = ORB_VIEW.tickRadius;
    const rot = tt * 0.04 + cur.swirl * tt * 0.2;
    const bands = this.signal.bands;
    const gainLen = 0.3 + cur.pulse * 0.7 + cur.ripple * 0.5;
    ctx.lineWidth = v.lineWidth;
    ctx.globalAlpha = Math.min(1, cur.ring * (0.35 + level * 0.5) * LINE_GAIN);
    ctx.strokeStyle = cssRgb(cur.a[0], cur.a[1], cur.a[2]);
    ctx.beginPath();
    for (let i = 0; i < n; i += 1) {
      const a = (i / n) * Math.PI * 2 + rot;
      const band = bands[Math.min(ORB_BANDS - 1, Math.floor(Math.abs((i / n) * 2 - 1) * 31))];
      const len = (i % 10 === 0 ? 0.05 : 0.02) + band * 0.3 * gainLen;
      const c = Math.cos(a);
      const s = Math.sin(a);
      ctx.moveTo(v.cx + c * r0 * v.orbPx, v.cy - s * r0 * v.orbPx);
      ctx.lineTo(v.cx + c * (r0 + len) * v.orbPx, v.cy - s * (r0 + len) * v.orbPx);
    }
    ctx.stroke();
  }
}

const byte255 = (v: number) => Math.round(Math.min(1, Math.max(0, v)) * 255);

export function createOrbRenderer2d(opts: Orb2DOptions): OrbRenderer2D {
  const { host, getInput } = opts;
  const clock = opts.now ?? (() => performance.now());

  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d") as Ctx | null;
  if (!ctx) throw new Error("Canvas 2D indisponível");
  canvas.style.display = "block";
  canvas.style.width = "100%";
  canvas.style.height = "100%";
  canvas.setAttribute("aria-hidden", "true");
  canvas.dataset.auroraOrbCanvas = "";
  canvas.dataset.auroraOrbMode = "canvas2d";
  host.appendChild(canvas);

  const budget = new PointBudget(opts.budget);
  const scene = new OrbScene(canvas, ctx, getInput, budget);
  scene.publish();

  let raf = 0;
  let running = false;
  let disposed = false;
  let last = 0;
  let frames = 0;

  const publishStats = () => {
    scene.publish();
    canvas.dataset.auroraOrbFrameMs = budget.averageDrawMs.toFixed(2);
  };

  const frame = (now: number) => {
    if (!running || disposed) return;
    const interval = last > 0 ? now - last : 0;
    const dt = Math.min(0.05, Math.max(0, interval / 1000));
    last = now;
    if (scene.hasSize) {
      const t0 = clock();
      scene.draw(now, dt, false);
      if (budget.record(clock() - t0, interval)) scene.applyBudget();
      frames += 1;
      if (frames % DEBUG_EVERY === 0) publishStats();
    }
    raf = requestAnimationFrame(frame);
  };

  const start = () => {
    if (running || disposed) return;
    running = true;
    last = 0;
    budget.reset();
    raf = requestAnimationFrame(frame);
  };

  const stop = () => {
    running = false;
    if (raf) cancelAnimationFrame(raf);
    raf = 0;
  };

  const resize = (w: number, h: number) => {
    if (disposed || w <= 0 || h <= 0) return;
    scene.resize(w, h);
    budget.reset();
  };

  const renderStatic = () => {
    if (disposed || !scene.hasSize) return;
    scene.draw(performance.now(), 0, true);
  };

  const dispose = () => {
    if (disposed) return;
    stop();
    disposed = true;
    canvas.remove();
  };

  return {
    canvas,
    resize,
    start,
    stop,
    renderStatic,
    dispose,
    getPointCount: () => scene.pointCount,
    getFrameMs: () => budget.averageDrawMs,
  };
}
