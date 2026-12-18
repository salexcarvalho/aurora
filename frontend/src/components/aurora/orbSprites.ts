/**
 * Sprites pré-renderizados do renderer Canvas 2D. Cada ponto/brilho do orbe é um
 * `drawImage` de um sprite pequeno (nada de `arc()` por ponto). Os sprites de
 * ponto formam um banco de tons (matiz × borda × branco) refeito só quando a
 * paleta do estado muda.
 */
import type { RGB } from "./orbModel";
import { smoothstep } from "./orbCloud";

/** Níveis do banco de tons: a→b (matiz), →c (borda/fresnel) e →branco (picos). */
export const HUE_STEPS = 10;
export const EDGE_STEPS = 4;
export const WHITE_STEPS = 3;
/** Peso máximo da mistura com `c` na borda e com branco nos picos (como no shader). */
export const EDGE_MIX = 0.55;
export const WHITE_MIX = 0.22;
/** Branco fixo: no WebGL a soma de ~9,6 mil pontos sobrepostos satura em tom claro. */
const WHITE_BASE = 0.3;

const GLOW_SIZE = 128;
const MIN_SPRITE = 6;
const MAX_SPRITE = 24;
/** Mudança mínima de cor (por canal) que justifica refazer os sprites. */
const COLOR_EPSILON = 0.012;

type Ctx = CanvasRenderingContext2D;

function makeCanvas(size: number): { canvas: HTMLCanvasElement; ctx: Ctx | null } {
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  return { canvas, ctx: canvas.getContext("2d") as Ctx | null };
}

const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
const byte = (v: number) => Math.round(Math.min(1, Math.max(0, v)) * 255);

export const cssRgb = (r: number, g: number, b: number) => `rgb(${byte(r)},${byte(g)},${byte(b)})`;

/** Máscara de alpha do ponto: `smoothstep(0.5, 0.05, d)` do fragment shader. */
function pointMask(size: number) {
  const { canvas, ctx } = makeCanvas(size);
  if (!ctx) return canvas;
  const g = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  const stops = 8;
  for (let i = 0; i <= stops; i += 1) {
    const d = (i / stops) * 0.5;
    g.addColorStop(i / stops, `rgba(255,255,255,${smoothstep(0.5, 0.05, d).toFixed(3)})`);
  }
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, size, size);
  return canvas;
}

/** Máscara do brilho (mesmo gradiente do `glowTexture` do renderer WebGL). */
function glowMask() {
  const { canvas, ctx } = makeCanvas(GLOW_SIZE);
  if (!ctx) return canvas;
  const h = GLOW_SIZE / 2;
  const g = ctx.createRadialGradient(h, h, 0, h, h, h);
  g.addColorStop(0, "rgba(255,255,255,1)");
  g.addColorStop(0.18, "rgba(255,255,255,0.55)");
  g.addColorStop(0.45, "rgba(255,255,255,0.12)");
  g.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, GLOW_SIZE, GLOW_SIZE);
  return canvas;
}

/** Tinge `mask` com a cor (r,g,b em 0..1) mantendo o alpha da máscara. */
function tintInto(target: HTMLCanvasElement, mask: HTMLCanvasElement, rgb: RGB | number[]) {
  const ctx = target.getContext("2d") as Ctx | null;
  if (!ctx) return;
  ctx.globalCompositeOperation = "source-over";
  ctx.globalAlpha = 1;
  ctx.clearRect(0, 0, target.width, target.height);
  ctx.fillStyle = cssRgb(rgb[0], rgb[1], rgb[2]);
  ctx.fillRect(0, 0, target.width, target.height);
  ctx.globalCompositeOperation = "destination-in";
  ctx.drawImage(mask, 0, 0, target.width, target.height);
  ctx.globalCompositeOperation = "source-over";
}

type Palette = { a: number[]; b: number[]; c: number[] };

function paletteChanged(prev: Palette | null, next: Palette) {
  if (!prev) return true;
  for (const key of ["a", "b", "c"] as const) {
    for (let i = 0; i < 3; i += 1) {
      if (Math.abs(prev[key][i] - next[key][i]) > COLOR_EPSILON) return true;
    }
  }
  return false;
}

export class SpriteBank {
  /** Sprites de ponto: índice = `tintIndex(h, e, w)`. */
  readonly points: HTMLCanvasElement[] = [];
  /** Cores CSS (matiz/borda) para linhas da malha, mesmo índice dos pontos. */
  readonly css: string[] = [];
  /** Brilho do núcleo e satélites (cor `a`) e halo (cor `b`). */
  readonly glowA: HTMLCanvasElement;
  readonly glowB: HTMLCanvasElement;
  private readonly masks: { point: HTMLCanvasElement; glow: HTMLCanvasElement };
  private palette: Palette | null = null;

  constructor(pointSize: number) {
    const size = Math.min(MAX_SPRITE, Math.max(MIN_SPRITE, Math.round(pointSize)));
    this.masks = { point: pointMask(size), glow: glowMask() };
    for (let i = 0; i < HUE_STEPS * EDGE_STEPS * WHITE_STEPS; i += 1) {
      this.points.push(makeCanvas(size).canvas);
      this.css.push("rgb(255,255,255)");
    }
    this.glowA = makeCanvas(GLOW_SIZE).canvas;
    this.glowB = makeCanvas(GLOW_SIZE).canvas;
  }

  /** Refaz os sprites se a paleta mudou. Devolve `true` quando refez. */
  update(a: number[], b: number[], c: number[]) {
    const next = { a: [...a], b: [...b], c: [...c] };
    if (!paletteChanged(this.palette, next)) return false;
    this.palette = next;
    const tmp: number[] = [0, 0, 0];
    for (let w = 0; w < WHITE_STEPS; w += 1) {
      const wm = WHITE_BASE + (w / (WHITE_STEPS - 1)) * WHITE_MIX;
      for (let e = 0; e < EDGE_STEPS; e += 1) {
        const em = (e / (EDGE_STEPS - 1)) * EDGE_MIX;
        for (let h = 0; h < HUE_STEPS; h += 1) {
          const ht = h / (HUE_STEPS - 1);
          for (let ch = 0; ch < 3; ch += 1) {
            const mixed = lerp(lerp(a[ch], b[ch], ht), c[ch], em);
            tmp[ch] = lerp(mixed, 1, wm);
          }
          const idx = tintIndex(h, e, w);
          tintInto(this.points[idx], this.masks.point, tmp);
          this.css[idx] = cssRgb(tmp[0], tmp[1], tmp[2]);
        }
      }
    }
    tintInto(this.glowA, this.masks.glow, a);
    tintInto(this.glowB, this.masks.glow, b);
    return true;
  }
}

export const tintIndex = (hue: number, edge: number, white: number) =>
  (white * EDGE_STEPS + edge) * HUE_STEPS + hue;
