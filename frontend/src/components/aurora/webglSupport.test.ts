import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ORB_MODE_STORAGE_KEY,
  detectWebGL,
  isSoftwareRenderer,
  readOrbModePreference,
  resetCanvas2DDetectionForTests,
  resetWebGLDetectionForTests,
  selectOrbBackend,
} from "./webglSupport";

const UNMASKED = 0x9246;

type FakeGl = {
  getExtension: (name: string) => unknown;
  getParameter: (p: number) => string;
};

function fakeGl(renderer: string): FakeGl {
  return {
    getExtension: (name) =>
      name === "WEBGL_debug_renderer_info"
        ? { UNMASKED_RENDERER_WEBGL: UNMASKED }
        : { loseContext: () => undefined },
    getParameter: () => renderer,
  };
}

/** `strictNull`: contexto criado com failIfMajorPerformanceCaveat devolve null. */
function stubContexts(opts: { gl: FakeGl | null; strictNull?: boolean; canvas2d?: boolean }) {
  vi.stubGlobal("WebGLRenderingContext", function WebGLRenderingContext() {});
  vi.stubGlobal("CanvasRenderingContext2D", function CanvasRenderingContext2D() {});
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(((
    type: string,
    attrs?: { failIfMajorPerformanceCaveat?: boolean }
  ) => {
    if (type === "2d") return opts.canvas2d === false ? null : {};
    if (attrs?.failIfMajorPerformanceCaveat && opts.strictNull) return null;
    return opts.gl;
  }) as never);
}

function setPreference(value: string | null) {
  if (value === null) window.localStorage.removeItem(ORB_MODE_STORAGE_KEY);
  else window.localStorage.setItem(ORB_MODE_STORAGE_KEY, value);
}

beforeEach(() => {
  resetWebGLDetectionForTests();
  resetCanvas2DDetectionForTests();
  setPreference(null);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  setPreference(null);
  resetWebGLDetectionForTests();
  resetCanvas2DDetectionForTests();
});

describe("isSoftwareRenderer", () => {
  it.each(["Google SwiftShader", "llvmpipe (LLVM 15)", "Mesa Software Rasterizer"])(
    "reconhece %s como software",
    (name) => expect(isSoftwareRenderer(name)).toBe(true)
  );

  it("não confunde GPU real com software", () => {
    expect(isSoftwareRenderer("ANGLE (NVIDIA GeForce RTX 4050)")).toBe(false);
  });
});

describe("detectWebGL", () => {
  it("getContext devolvendo null → sem WebGL", () => {
    stubContexts({ gl: null });
    expect(detectWebGL()).toBe(false);
  });

  it("renderer SwiftShader → tratado como sem GPU", () => {
    stubContexts({ gl: fakeGl("ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device))") });
    expect(detectWebGL()).toBe(false);
  });

  it("contexto recusado com failIfMajorPerformanceCaveat → software", () => {
    stubContexts({ gl: fakeGl("ANGLE (Intel)"), strictNull: true });
    expect(detectWebGL()).toBe(false);
  });

  it("GPU real → WebGL utilizável", () => {
    stubContexts({ gl: fakeGl("ANGLE (NVIDIA GeForce RTX 4050)") });
    expect(detectWebGL()).toBe(true);
  });
});

describe("selectOrbBackend", () => {
  it("getContext null (sem WebGL) com Canvas 2D → canvas2d", () => {
    stubContexts({ gl: null });
    expect(selectOrbBackend(false).backend).toBe("canvas2d");
  });

  it("SwiftShader com Canvas 2D → canvas2d", () => {
    stubContexts({ gl: fakeGl("SwiftShader") });
    expect(selectOrbBackend(false)).toEqual({ backend: "canvas2d", allowSoftware: false });
  });

  it("SwiftShader sem Canvas 2D → gradiente CSS (null)", () => {
    stubContexts({ gl: fakeGl("SwiftShader"), canvas2d: false });
    expect(selectOrbBackend(false).backend).toBeNull();
  });

  it("prefers-reduced-motion com GPU real → canvas2d", () => {
    stubContexts({ gl: fakeGl("NVIDIA") });
    expect(selectOrbBackend(true).backend).toBe("canvas2d");
  });

  it("GPU real, sem reduced-motion → webgl", () => {
    stubContexts({ gl: fakeGl("NVIDIA") });
    expect(selectOrbBackend(false).backend).toBe("webgl");
  });

  it("override '2d' vence a GPU real", () => {
    stubContexts({ gl: fakeGl("NVIDIA") });
    setPreference("2d");
    expect(selectOrbBackend(false).backend).toBe("canvas2d");
  });

  it("override 'webgl' aceita software e ignora reduced-motion", () => {
    stubContexts({ gl: fakeGl("SwiftShader") });
    setPreference("webgl");
    expect(selectOrbBackend(true)).toEqual({ backend: "webgl", allowSoftware: true });
  });

  it("override 'webgl' sem WebGL cai no canvas2d", () => {
    stubContexts({ gl: null });
    setPreference("webgl");
    expect(selectOrbBackend(false).backend).toBe("canvas2d");
  });
});

describe("readOrbModePreference", () => {
  it("valor inválido ou ausente → auto", () => {
    expect(readOrbModePreference()).toBe("auto");
    setPreference("qualquer");
    expect(readOrbModePreference()).toBe("auto");
  });

  it("lê 'webgl' e '2d'", () => {
    setPreference("webgl");
    expect(readOrbModePreference()).toBe("webgl");
    setPreference("2d");
    expect(readOrbModePreference()).toBe("2d");
  });

  it("localStorage indisponível → auto (sem lançar)", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("bloqueado");
    });
    expect(readOrbModePreference()).toBe("auto");
  });
});
