/** Chave do localStorage que força o backend do orbe: 'webgl' | '2d' | 'auto'. */
export const ORB_MODE_STORAGE_KEY = "aurora.orb.mode";

export type OrbModePreference = "webgl" | "2d" | "auto";
export type OrbBackend = "webgl" | "canvas2d";

/** Renderers de software (sem GPU): derrubam o processo GPU de alguns Chromes. */
const SOFTWARE_RENDERER = /swiftshader|llvmpipe|softpipe|software/i;

export function isSoftwareRenderer(name: string): boolean {
  return SOFTWARE_RENDERER.test(name);
}

type AnyGL = WebGLRenderingContext | WebGL2RenderingContext;

type WebGLProbe = {
  /** Algum contexto WebGL pôde ser criado. */
  supported: boolean;
  /** O contexto é de software (SwiftShader/llvmpipe) ou tem ressalva grave de desempenho. */
  software: boolean;
};

let webglProbe: WebGLProbe | null = null;

function tryContext(strict: boolean): AnyGL | null {
  const probe = document.createElement("canvas");
  const attrs = strict ? { failIfMajorPerformanceCaveat: true } : undefined;
  return (probe.getContext("webgl2", attrs) ?? probe.getContext("webgl", attrs)) as AnyGL | null;
}

/** Nome do renderer via WEBGL_debug_renderer_info ("" se a extensão não existir). */
function rendererName(gl: AnyGL): string {
  try {
    const ext = gl.getExtension("WEBGL_debug_renderer_info") as {
      UNMASKED_RENDERER_WEBGL?: number;
    } | null;
    if (!ext || typeof gl.getParameter !== "function" || ext.UNMASKED_RENDERER_WEBGL === undefined)
      return "";
    return String(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) ?? "");
  } catch {
    return "";
  }
}

function release(gl: AnyGL | null) {
  try {
    gl?.getExtension("WEBGL_lose_context")?.loseContext();
  } catch {
    return;
  }
}

function probeWebGL(): WebGLProbe {
  if (webglProbe) return webglProbe;
  let result: WebGLProbe = { supported: false, software: false };
  try {
    if (typeof window !== "undefined" && "WebGLRenderingContext" in window) {
      const gl = tryContext(false);
      if (gl) {
        let software = isSoftwareRenderer(rendererName(gl));
        release(gl);
        if (!software) {
          // Sem ressalva de desempenho = aceleração de verdade; com ela, é software.
          const strict = tryContext(true);
          software = !strict;
          release(strict);
        }
        result = { supported: true, software };
      }
    }
  } catch {
    result = { supported: false, software: false };
  }
  webglProbe = result;
  return result;
}

/** WebGL utilizável com aceleração (falso em jsdom, sem WebGL e com renderer de software). */
export function detectWebGL(): boolean {
  const probe = probeWebGL();
  return probe.supported && !probe.software;
}

/** Só para testes: zera o cache da detecção. */
export function resetWebGLDetectionForTests() {
  webglProbe = null;
}

/** Lê o override manual (localStorage); qualquer erro/valor inválido vira 'auto'. */
export function readOrbModePreference(): OrbModePreference {
  try {
    const value = window.localStorage.getItem(ORB_MODE_STORAGE_KEY);
    return value === "webgl" || value === "2d" ? value : "auto";
  } catch {
    return "auto";
  }
}

export type OrbBackendChoice = {
  backend: OrbBackend | null;
  /** O usuário forçou 'webgl': aceita renderer de software (sem failIfMajorPerformanceCaveat). */
  allowSoftware: boolean;
};

/**
 * Escolhe o backend inicial do orbe. Automático: WebGL só com GPU real e sem
 * prefers-reduced-motion; senão Canvas 2D; sem nenhum dos dois, gradiente CSS (null).
 */
export function selectOrbBackend(reducedMotion: boolean): OrbBackendChoice {
  const pref = readOrbModePreference();
  const canvas2d = detectCanvas2D();
  const fallback2d: OrbBackend | null = canvas2d ? "canvas2d" : null;
  const probe = probeWebGL();
  if (pref === "2d") return { backend: fallback2d, allowSoftware: false };
  if (pref === "webgl") {
    return { backend: probe.supported ? "webgl" : fallback2d, allowSoftware: probe.supported };
  }
  const hardware = probe.supported && !probe.software;
  if (hardware && !reducedMotion) return { backend: "webgl", allowSoftware: false };
  return { backend: fallback2d ?? (hardware ? "webgl" : null), allowSoftware: false };
}

let canvas2dSupport: boolean | null = null;

/** Detecta Canvas 2D (silencioso no jsdom, cujo getContext não é implementado). */
export function detectCanvas2D(): boolean {
  if (canvas2dSupport !== null) return canvas2dSupport;
  try {
    if (typeof window === "undefined" || !("CanvasRenderingContext2D" in window)) {
      canvas2dSupport = false;
      return false;
    }
    canvas2dSupport = !!document.createElement("canvas").getContext("2d");
  } catch {
    canvas2dSupport = false;
  }
  return canvas2dSupport;
}

/** Só para testes: zera o cache da detecção. */
export function resetCanvas2DDetectionForTests() {
  canvas2dSupport = null;
}
