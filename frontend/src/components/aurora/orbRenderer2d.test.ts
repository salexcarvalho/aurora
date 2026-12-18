import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BUDGET_DEFAULTS } from "./orbBudget";
import { computeView, createOrbRenderer2d } from "./orbRenderer2d";
import type { OrbInput } from "./orbRenderer";

type Fake = Record<string, any>;

/** Contexto 2D falso: qualquer método vira vi.fn; propriedades são gravadas. */
function fakeContext() {
  const store: Fake = {};
  const ctx = new Proxy(store, {
    get(target, prop: string) {
      if (!(prop in target)) {
        target[prop] = vi.fn(() =>
          prop === "createRadialGradient" ? { addColorStop: vi.fn() } : undefined
        );
      }
      return target[prop];
    },
    set(target, prop: string, value) {
      target[prop] = value;
      return true;
    },
  });
  return { ctx, store };
}

let rafQueue: Array<(t: number) => void> = [];
let fake: ReturnType<typeof fakeContext>;

/** Roda `n` frames de 16,7 ms a partir do instante `from`. */
function runFrames(n: number, from = 1000) {
  let t = from;
  for (let i = 0; i < n; i += 1) {
    const cb = rafQueue.shift();
    if (!cb) break;
    t += 16.7;
    cb(t);
  }
}

const input =
  (state: OrbInput["state"] = "speaking"): (() => OrbInput) =>
  () => ({ state });

beforeEach(() => {
  rafQueue = [];
  fake = fakeContext();
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation((() => fake.ctx) as never);
  vi.stubGlobal("requestAnimationFrame", (cb: (t: number) => void) => rafQueue.push(cb));
  vi.stubGlobal("cancelAnimationFrame", () => {
    rafQueue = [];
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("createOrbRenderer2d", () => {
  it("anexa o canvas ao host e expõe a interface de OrbRenderer", () => {
    const host = document.createElement("div");
    const r = createOrbRenderer2d({ host, getInput: input() });
    expect(host.contains(r.canvas)).toBe(true);
    expect(r.canvas.dataset.auroraOrbMode).toBe("canvas2d");
    for (const fn of ["start", "stop", "resize", "renderStatic", "dispose"] as const) {
      expect(typeof r[fn]).toBe("function");
    }
    r.dispose();
    expect(host.contains(r.canvas)).toBe(false);
  });

  it("lança erro quando o Canvas 2D não existe (o AuroraOrb cai no gradiente)", () => {
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation((() => null) as never);
    expect(() =>
      createOrbRenderer2d({ host: document.createElement("div"), getInput: input() })
    ).toThrow(/Canvas 2D/);
  });

  it("desenha frames de todos os estados sem lançar erro", () => {
    const host = document.createElement("div");
    for (const state of ["idle", "listening", "thinking", "speaking"] as const) {
      const r = createOrbRenderer2d({ host, getInput: input(state) });
      r.resize(500, 500);
      expect(r.canvas.width).toBe(500);
      r.start();
      expect(() => runFrames(12)).not.toThrow();
      r.stop();
      r.dispose();
    }
    expect(fake.store.drawImage).toBeDefined();
    expect(fake.store.fillRect).toHaveBeenCalled();
    expect(fake.store.stroke).toHaveBeenCalled();
    expect(fake.store.globalCompositeOperation).toBe("source-over");
  });

  it("usa composição aditiva durante o desenho e limpa o frame", () => {
    const ops: string[] = [];
    const r = createOrbRenderer2d({ host: document.createElement("div"), getInput: input() });
    Object.defineProperty(fake.store, "globalCompositeOperation", {
      configurable: true,
      get: () => ops[ops.length - 1],
      set: (v: string) => ops.push(v),
    });
    r.resize(400, 400);
    r.renderStatic();
    expect(ops).toContain("lighter");
    expect(fake.store.clearRect).toHaveBeenCalledWith(0, 0, 400, 400);
  });

  it("renderStatic desenha um frame sem iniciar o loop", () => {
    const r = createOrbRenderer2d({ host: document.createElement("div"), getInput: input("idle") });
    r.renderStatic(); // sem tamanho ainda: ignora
    expect(fake.ctx.clearRect).not.toHaveBeenCalled();
    r.resize(300, 300);
    r.renderStatic();
    expect(fake.ctx.clearRect).toHaveBeenCalledWith(0, 0, 300, 300);
    expect(rafQueue).toHaveLength(0);
  });

  it("pausa e retoma o loop; dispose cancela tudo", () => {
    const r = createOrbRenderer2d({ host: document.createElement("div"), getInput: input() });
    r.resize(300, 300);
    r.start();
    expect(rafQueue).toHaveLength(1);
    r.stop();
    expect(rafQueue).toHaveLength(0);
    r.start();
    r.dispose();
    runFrames(2);
    expect(fake.ctx.clearRect).not.toHaveBeenCalled();
    r.resize(100, 100); // após dispose: ignorado
    expect(r.canvas.width).toBe(300);
  });

  it("degrada: frames lentos reduzem a quantidade de pontos", () => {
    let clock = 0;
    const slow = () => {
      clock += 20; // cada leitura avança 20 ms → frame "custa" 20 ms
      return clock;
    };
    const r = createOrbRenderer2d({
      host: document.createElement("div"),
      getInput: input(),
      now: slow,
      budget: { windowFrames: 4 },
    });
    r.resize(500, 500);
    expect(r.getPointCount()).toBe(BUDGET_DEFAULTS.initialPoints);
    r.start();
    runFrames(8 + 4 * 6);
    expect(r.getPointCount()).toBeLessThan(BUDGET_DEFAULTS.initialPoints);
    expect(r.getPointCount()).toBeGreaterThanOrEqual(BUDGET_DEFAULTS.minPoints);
    expect(r.getFrameMs()).toBeCloseTo(20);
    expect(r.canvas.dataset.auroraOrbPoints).toBe(String(r.getPointCount()));
  });

  it("frames rápidos mantêm (ou recuperam) os pontos", () => {
    let clock = 0;
    const fast = () => {
      clock += 1;
      return clock;
    };
    const r = createOrbRenderer2d({
      host: document.createElement("div"),
      getInput: input(),
      now: fast,
      budget: { windowFrames: 4 },
    });
    r.resize(500, 500);
    r.start();
    runFrames(8 + 4 * 6);
    expect(r.getPointCount()).toBeGreaterThanOrEqual(BUDGET_DEFAULTS.initialPoints);
  });

  it("limita o DPR a 2 e reduz a resolução interna sob carga extrema", () => {
    vi.stubGlobal("devicePixelRatio", 3);
    let clock = 0;
    const r = createOrbRenderer2d({
      host: document.createElement("div"),
      getInput: input(),
      now: () => (clock += 40),
      budget: { windowFrames: 3, minPoints: 1000, initialPoints: 1000 },
    });
    r.resize(400, 400);
    expect(r.canvas.width).toBe(800);
    r.start();
    runFrames(8 + 3 * 5);
    expect(r.canvas.width).toBeLessThan(800);
    expect(Number(r.canvas.dataset.auroraOrbScale)).toBeLessThan(1);
  });
});

describe("computeView", () => {
  it("orbe de 512 px tem ~139 px de raio (como o protótipo 1280x800)", () => {
    const v = computeView(512, 512, 1);
    expect(v.orbPx).toBeCloseTo(139.1, 0);
    expect(v.cx).toBe(256);
    expect(v.gain).toBeLessThanOrEqual(1);
  });

  it("orbe pequeno trava o ponto no piso e compensa o alpha", () => {
    const v = computeView(120, 120, 1);
    expect(v.desired).toBeLessThan(v.minPx);
    expect(v.gain).toBeLessThan(1);
  });
});
