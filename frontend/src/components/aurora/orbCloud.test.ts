import { describe, expect, it } from "vitest";
import {
  DirectionSet,
  buildWireGrid,
  deformConsts,
  displace,
  eulerXYZ,
  fillFibonacci,
  newSample,
  smoothstep,
  type DeformFrame,
} from "./orbCloud";
import { snoise3 } from "./orbNoise";

const IDENTITY = [1, 0, 0, 0, 1, 0, 0, 0, 1];

function frame(over: Partial<DeformFrame> = {}): DeformFrame {
  return {
    t: 1.3,
    level: 0,
    amp: 0.028,
    freq: 1.3,
    morph: 0.08,
    swirl: 0,
    ripple: 0,
    pulse: 0,
    breath: 0.02,
    bands: new Float32Array(16),
    rot: IDENTITY,
    ...over,
  };
}

describe("snoise3", () => {
  it("é determinístico e fica em ~[-1, 1]", () => {
    expect(snoise3(0.3, 1.7, -2.1)).toBe(snoise3(0.3, 1.7, -2.1));
    let min = Infinity;
    let max = -Infinity;
    for (let i = 0; i < 4000; i += 1) {
      const v = snoise3(i * 0.137, i * 0.071 - 3, i * 0.053 + 1);
      min = Math.min(min, v);
      max = Math.max(max, v);
    }
    expect(min).toBeGreaterThan(-1.2);
    expect(max).toBeLessThan(1.2);
    expect(max - min).toBeGreaterThan(1);
  });
});

describe("geometria", () => {
  it("espiral de Fibonacci gera direções unitárias", () => {
    const set = fillFibonacci(new DirectionSet(500), 400);
    expect(set.count).toBe(400);
    for (let i = 0; i < set.count; i += 37) {
      expect(Math.hypot(set.x[i], set.y[i], set.z[i])).toBeCloseTo(1, 4);
    }
    expect(set.band1[10]).toBeGreaterThanOrEqual(set.band0[10]);
  });

  it("respeita a capacidade", () => {
    expect(fillFibonacci(new DirectionSet(10), 99).count).toBe(10);
  });

  it("malha: polilinhas cobrem todos os vértices", () => {
    const { dirs, strips } = buildWireGrid(4, 8, 2, 12);
    expect(strips).toHaveLength(6);
    expect(dirs.count).toBe(4 * 9 + 2 * 13);
    expect(Math.hypot(dirs.x[5], dirs.y[5], dirs.z[5])).toBeCloseTo(1, 4);
  });

  it("matriz de Euler XYZ é ortonormal e identidade em zero", () => {
    const id = eulerXYZ(0, 0, 0, new Float64Array(9));
    IDENTITY.forEach((v, i) => expect(id[i]).toBeCloseTo(v, 9));
    const m = eulerXYZ(0.3, 0.9, -0.4, new Float64Array(9));
    const row = (r: number) => Math.hypot(m[r * 3], m[r * 3 + 1], m[r * 3 + 2]);
    expect(row(0)).toBeCloseTo(1, 6);
    expect(row(1)).toBeCloseTo(1, 6);
    expect(row(2)).toBeCloseTo(1, 6);
  });

  it("smoothstep aceita bordas invertidas", () => {
    expect(smoothstep(0.5, 0.05, 0.05)).toBe(1);
    expect(smoothstep(0.5, 0.05, 0.5)).toBe(0);
  });
});

describe("displace", () => {
  const set = fillFibonacci(new DirectionSet(64), 64);

  it("em silêncio deforma pouco e mantém campos finitos", () => {
    const f = frame();
    const k = deformConsts(f);
    const s = newSample();
    for (let i = 0; i < set.count; i += 1) {
      displace(set, i, f, k, s);
      expect(Math.abs(s.disp)).toBeLessThan(0.2);
      expect(s.edge).toBeGreaterThanOrEqual(0);
      expect(s.edge).toBeLessThanOrEqual(1);
      expect(Number.isFinite(s.qy)).toBe(true);
    }
  });

  it("fala (pulso + bandas + nível) desloca bem mais que o repouso", () => {
    const rest = frame();
    const talk = frame({
      level: 0.8,
      pulse: 1,
      amp: 0.09,
      morph: 0.4,
      bands: new Float32Array(16).fill(0.7),
    });
    const s = newSample();
    const spread = (f: DeformFrame) => {
      const k = deformConsts(f);
      let sum = 0;
      for (let i = 0; i < set.count; i += 1) {
        displace(set, i, f, k, s);
        sum += Math.abs(s.disp);
      }
      return sum / set.count;
    };
    expect(spread(talk)).toBeGreaterThan(spread(rest) * 3);
  });
});
