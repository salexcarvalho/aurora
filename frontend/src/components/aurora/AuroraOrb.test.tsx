import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { OrbRendererOptions } from "./orbRenderer";
import type { Orb2DOptions } from "./orbRenderer2d";

// jsdom não tem WebGL: o renderer real nunca roda aqui. Nos cenários "com
// WebGL" simulamos a detecção e trocamos o módulo do renderer por um mock.
const created: Array<{
  opts: OrbRendererOptions;
  resize: ReturnType<typeof vi.fn>;
  start: ReturnType<typeof vi.fn>;
  stop: ReturnType<typeof vi.fn>;
  renderStatic: ReturnType<typeof vi.fn>;
  dispose: ReturnType<typeof vi.fn>;
}> = [];
const created2d: Array<{
  opts: Orb2DOptions;
  resize: ReturnType<typeof vi.fn>;
  start: ReturnType<typeof vi.fn>;
  stop: ReturnType<typeof vi.fn>;
  renderStatic: ReturnType<typeof vi.fn>;
  dispose: ReturnType<typeof vi.fn>;
}> = [];
let failCreate = false;
let failCreate2d = false;

vi.mock("./orbRenderer", () => ({
  createOrbRenderer: (opts: OrbRendererOptions) => {
    if (failCreate) throw new Error("WebGL bloqueado");
    const r = {
      opts,
      canvas: document.createElement("canvas"),
      resize: vi.fn(),
      start: vi.fn(),
      stop: vi.fn(),
      renderStatic: vi.fn(),
      dispose: vi.fn(),
    };
    created.push(r);
    return r;
  },
}));

vi.mock("./orbRenderer2d", () => ({
  createOrbRenderer2d: (opts: Orb2DOptions) => {
    if (failCreate2d) throw new Error("Canvas 2D indisponível");
    const r = {
      opts,
      canvas: document.createElement("canvas"),
      resize: vi.fn(),
      start: vi.fn(),
      stop: vi.fn(),
      renderStatic: vi.fn(),
      dispose: vi.fn(),
    };
    created2d.push(r);
    return r;
  },
}));

import { AuroraOrb } from "./AuroraOrb";
import { resetCanvas2DDetectionForTests, resetWebGLDetectionForTests } from "./webglSupport";

function mockMatchMedia(reduced: boolean) {
  const listeners = new Set<() => void>();
  const mql = {
    matches: reduced,
    media: "(prefers-reduced-motion: reduce)",
    addEventListener: (_: string, fn: () => void) => listeners.add(fn),
    removeEventListener: (_: string, fn: () => void) => listeners.delete(fn),
  };
  vi.stubGlobal(
    "matchMedia",
    vi.fn(() => mql)
  );
  return {
    set(value: boolean) {
      mql.matches = value;
      listeners.forEach((fn) => fn());
    },
  };
}

function enableFakeWebGL() {
  vi.stubGlobal("WebGLRenderingContext", function WebGLRenderingContext() {});
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation((() => ({
    getExtension: () => ({ loseContext: () => undefined }),
  })) as never);
}

/** Canvas 2D disponível (e, se `webgl` for falso, nenhum WebGL). */
function enableFakeCanvas2D(webgl = false) {
  vi.stubGlobal("CanvasRenderingContext2D", function CanvasRenderingContext2D() {});
  if (webgl) vi.stubGlobal("WebGLRenderingContext", function WebGLRenderingContext() {});
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(((type: string) =>
    type === "2d" || webgl
      ? { getExtension: () => ({ loseContext: () => undefined }) }
      : null) as never);
}

beforeEach(() => {
  created.length = 0;
  created2d.length = 0;
  failCreate = false;
  failCreate2d = false;
  resetWebGLDetectionForTests();
  resetCanvas2DDetectionForTests();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  resetWebGLDetectionForTests();
  resetCanvas2DDetectionForTests();
});

describe("AuroraOrb — sem WebGL (jsdom)", () => {
  it("cai no gradiente CSS e expõe o estado com rótulo acessível", () => {
    render(<AuroraOrb state="speaking" />);
    const orb = screen.getByRole("img", { name: "Núcleo de voz AURORA — Falando" });
    expect(orb).toHaveAttribute("data-orb-state", "speaking");
    expect(orb).toHaveAttribute("data-orb-mode", "fallback");
    expect(screen.getByTestId("aurora-orb-fallback")).toBeInTheDocument();
    expect(created).toHaveLength(0);
  });

  it("mapeia cada estado em data-orb-state e no aria-label", () => {
    const { rerender } = render(<AuroraOrb state="idle" />);
    const orb = screen.getByTestId("aurora-orb");
    for (const [state, label] of [
      ["idle", "Em espera"],
      ["listening", "Ouvindo"],
      ["thinking", "Pensando"],
      ["speaking", "Falando"],
    ] as const) {
      rerender(<AuroraOrb state={state} />);
      expect(orb).toHaveAttribute("data-orb-state", state);
      expect(orb).toHaveAttribute("aria-label", `Núcleo de voz AURORA — ${label}`);
    }
  });

  it("indica a origem do áudio (externo × simulado)", () => {
    const { rerender } = render(<AuroraOrb state="listening" level={0.4} bands={[0.1, 0.5]} />);
    expect(screen.getByTestId("aurora-orb")).toHaveAttribute("data-audio-source", "external");
    rerender(<AuroraOrb state="speaking" />);
    expect(screen.getByTestId("aurora-orb")).toHaveAttribute("data-audio-source", "simulated");
  });

  it("respeita prefers-reduced-motion também no fallback", () => {
    mockMatchMedia(true);
    render(<AuroraOrb state="idle" />);
    expect(screen.getByTestId("aurora-orb")).toHaveAttribute("data-reduced-motion", "true");
  });
});

describe("AuroraOrb — com WebGL (renderer mockado)", () => {
  it("carrega o renderer sob demanda, anima e faz dispose no unmount", async () => {
    enableFakeWebGL();
    const { unmount } = render(<AuroraOrb state="thinking" level={0.3} />);
    expect(screen.getByTestId("aurora-orb")).toHaveAttribute("data-orb-mode", "loading");
    await waitFor(() =>
      expect(screen.getByTestId("aurora-orb")).toHaveAttribute("data-orb-mode", "webgl")
    );
    expect(created).toHaveLength(1);
    const r = created[0];
    expect(r.resize).toHaveBeenCalled();
    expect(r.start).toHaveBeenCalled();
    expect(r.opts.getInput()).toMatchObject({ state: "thinking", level: 0.3 });
    expect(screen.queryByTestId("aurora-orb-fallback")).toBeNull();

    unmount();
    expect(r.dispose).toHaveBeenCalledTimes(1);
  });

  it("entrega o estado/áudio mais recentes ao renderer sem recriá-lo", async () => {
    enableFakeWebGL();
    const { rerender } = render(<AuroraOrb state="idle" />);
    await waitFor(() => expect(created).toHaveLength(1));
    rerender(<AuroraOrb state="speaking" level={0.8} bands={[1, 0]} />);
    expect(created).toHaveLength(1);
    expect(created[0].opts.getInput()).toMatchObject({ state: "speaking", level: 0.8 });
  });

  it("pausa quando a aba fica oculta e retoma ao voltar", async () => {
    enableFakeWebGL();
    let visibility: DocumentVisibilityState = "visible";
    vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
    render(<AuroraOrb state="idle" />);
    await waitFor(() => expect(created).toHaveLength(1));
    const r = created[0];
    r.start.mockClear();

    visibility = "hidden";
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(r.stop).toHaveBeenCalled();

    visibility = "visible";
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(r.start).toHaveBeenCalled();
  });

  it("pausa fora da viewport (IntersectionObserver)", async () => {
    enableFakeWebGL();
    let ioCallback: IntersectionObserverCallback | null = null;
    const disconnect = vi.fn();
    vi.stubGlobal(
      "IntersectionObserver",
      class {
        constructor(cb: IntersectionObserverCallback) {
          ioCallback = cb;
        }
        observe() {}
        disconnect = disconnect;
      }
    );
    const { unmount } = render(<AuroraOrb state="idle" />);
    await waitFor(() => expect(created).toHaveLength(1));
    const r = created[0];
    act(() => ioCallback?.([{ isIntersecting: false } as IntersectionObserverEntry], {} as never));
    expect(r.stop).toHaveBeenCalled();
    unmount();
    expect(disconnect).toHaveBeenCalled();
  });

  it("com reduced-motion desenha frame estático e não inicia o loop", async () => {
    enableFakeWebGL();
    const media = mockMatchMedia(true);
    const { rerender } = render(<AuroraOrb state="idle" />);
    await waitFor(() => expect(created).toHaveLength(1));
    const r = created[0];
    expect(r.renderStatic).toHaveBeenCalled();
    expect(r.start).not.toHaveBeenCalled();

    r.renderStatic.mockClear();
    rerender(<AuroraOrb state="speaking" />);
    expect(r.renderStatic).toHaveBeenCalled();

    act(() => media.set(false));
    expect(r.start).toHaveBeenCalled();
  });

  it("mostra o fallback ao perder o contexto e recria o renderer na recuperação", async () => {
    enableFakeWebGL();
    render(<AuroraOrb state="listening" />);
    await waitFor(() => expect(created).toHaveLength(1));
    const first = created[0];

    act(() => first.opts.onContextLost?.());
    expect(screen.getByTestId("aurora-orb")).toHaveAttribute("data-orb-mode", "context-lost");
    expect(screen.getByTestId("aurora-orb-fallback")).toBeInTheDocument();

    act(() => first.opts.onContextRestored?.());
    await waitFor(() => expect(created).toHaveLength(2));
    expect(first.dispose).toHaveBeenCalledTimes(1);
    await waitFor(() =>
      expect(screen.getByTestId("aurora-orb")).toHaveAttribute("data-orb-mode", "webgl")
    );
  });

  it("cai no fallback se a criação do WebGL falhar e não houver Canvas 2D", async () => {
    enableFakeWebGL();
    failCreate = true;
    render(<AuroraOrb state="idle" />);
    await waitFor(() =>
      expect(screen.getByTestId("aurora-orb")).toHaveAttribute("data-orb-mode", "fallback")
    );
    expect(screen.getByTestId("aurora-orb-fallback")).toBeInTheDocument();
    expect(created2d).toHaveLength(0);
  });
});

describe("AuroraOrb — seleção de modo (WebGL → Canvas 2D → fallback)", () => {
  const modeOf = () => screen.getByTestId("aurora-orb").getAttribute("data-orb-mode");

  it("sem WebGL, mas com Canvas 2D → canvas2d", async () => {
    enableFakeCanvas2D();
    const { unmount } = render(<AuroraOrb state="speaking" level={0.4} />);
    expect(modeOf()).toBe("loading");
    await waitFor(() => expect(modeOf()).toBe("canvas2d"));
    expect(created).toHaveLength(0);
    expect(created2d).toHaveLength(1);
    const r = created2d[0];
    expect(r.resize).toHaveBeenCalled();
    expect(r.start).toHaveBeenCalled();
    expect(r.opts.getInput()).toMatchObject({ state: "speaking", level: 0.4 });
    expect(screen.queryByTestId("aurora-orb-fallback")).toBeNull();
    unmount();
    expect(r.dispose).toHaveBeenCalledTimes(1);
  });

  it("sem WebGL e sem Canvas 2D → fallback (gradiente CSS)", () => {
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation((() => null) as never);
    render(<AuroraOrb state="idle" />);
    expect(modeOf()).toBe("fallback");
    expect(screen.getByTestId("aurora-orb-fallback")).toBeInTheDocument();
    expect(created).toHaveLength(0);
    expect(created2d).toHaveLength(0);
  });

  it("com WebGL e Canvas 2D → prefere o WebGL", async () => {
    enableFakeCanvas2D(true);
    render(<AuroraOrb state="idle" />);
    await waitFor(() => expect(modeOf()).toBe("webgl"));
    expect(created).toHaveLength(1);
    expect(created2d).toHaveLength(0);
  });

  it("erro ao criar o WebGL → canvas2d", async () => {
    enableFakeCanvas2D(true);
    failCreate = true;
    render(<AuroraOrb state="idle" />);
    await waitFor(() => expect(modeOf()).toBe("canvas2d"));
    expect(created).toHaveLength(0);
    expect(created2d).toHaveLength(1);
    expect(screen.queryByTestId("aurora-orb-fallback")).toBeNull();
  });

  it("erro no WebGL e no Canvas 2D → fallback", async () => {
    enableFakeCanvas2D(true);
    failCreate = true;
    failCreate2d = true;
    render(<AuroraOrb state="idle" />);
    await waitFor(() => expect(modeOf()).toBe("fallback"));
    expect(screen.getByTestId("aurora-orb-fallback")).toBeInTheDocument();
  });

  it("contexto WebGL perdido sem voltar → migra para canvas2d e descarta o WebGL", async () => {
    enableFakeCanvas2D(true);
    render(<AuroraOrb state="listening" />);
    await waitFor(() => expect(created).toHaveLength(1));
    const gl = created[0];

    vi.useFakeTimers();
    act(() => gl.opts.onContextLost?.());
    expect(modeOf()).toBe("context-lost");
    expect(created2d).toHaveLength(0);
    act(() => {
      vi.advanceTimersByTime(3000);
    });
    vi.useRealTimers();

    await waitFor(() => expect(modeOf()).toBe("canvas2d"));
    expect(created2d).toHaveLength(1);
    expect(gl.dispose).toHaveBeenCalledTimes(1);
  });

  it("contexto WebGL restaurado a tempo → continua no WebGL (sem Canvas 2D)", async () => {
    enableFakeCanvas2D(true);
    render(<AuroraOrb state="listening" />);
    await waitFor(() => expect(created).toHaveLength(1));

    vi.useFakeTimers();
    act(() => created[0].opts.onContextLost?.());
    act(() => created[0].opts.onContextRestored?.());
    act(() => {
      vi.advanceTimersByTime(5000);
    });
    vi.useRealTimers();

    await waitFor(() => expect(created).toHaveLength(2));
    await waitFor(() => expect(modeOf()).toBe("webgl"));
    expect(created2d).toHaveLength(0);
  });

  it("renderer de software (SwiftShader) → canvas2d, sem criar o WebGL", async () => {
    enableFakeCanvas2D(true);
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(((type: string) => ({
      getExtension: (n: string) =>
        n === "WEBGL_debug_renderer_info"
          ? { UNMASKED_RENDERER_WEBGL: 1 }
          : { loseContext: () => undefined },
      getParameter: () => (type === "2d" ? "" : "Google SwiftShader"),
    })) as never);
    render(<AuroraOrb state="idle" />);
    await waitFor(() => expect(modeOf()).toBe("canvas2d"));
    expect(created).toHaveLength(0);
  });

  it("prefers-reduced-motion com WebGL e Canvas 2D → canvas2d estático", async () => {
    enableFakeCanvas2D(true);
    mockMatchMedia(true);
    render(<AuroraOrb state="idle" />);
    await waitFor(() => expect(modeOf()).toBe("canvas2d"));
    expect(created).toHaveLength(0);
  });

  it("override localStorage aurora.orb.mode='2d' força o canvas2d", async () => {
    enableFakeCanvas2D(true);
    window.localStorage.setItem("aurora.orb.mode", "2d");
    try {
      render(<AuroraOrb state="idle" />);
      await waitFor(() => expect(modeOf()).toBe("canvas2d"));
      expect(created).toHaveLength(0);
    } finally {
      window.localStorage.removeItem("aurora.orb.mode");
    }
  });

  it("segunda perda de contexto não recria o WebGL: migra direto para o canvas2d", async () => {
    enableFakeCanvas2D(true);
    render(<AuroraOrb state="listening" />);
    await waitFor(() => expect(created).toHaveLength(1));

    act(() => created[0].opts.onContextLost?.());
    act(() => created[0].opts.onContextRestored?.());
    await waitFor(() => expect(created).toHaveLength(2));
    await waitFor(() => expect(modeOf()).toBe("webgl"));

    const second = created[1];
    act(() => second.opts.onContextLost?.());
    expect(second.stop).toHaveBeenCalled();
    await waitFor(() => expect(modeOf()).toBe("canvas2d"));
    expect(created).toHaveLength(2);
    expect(second.dispose).toHaveBeenCalledTimes(1);
  });

  it("perda de contexto sem Canvas 2D → gradiente CSS e libera o renderer", async () => {
    enableFakeWebGL();
    render(<AuroraOrb state="listening" />);
    await waitFor(() => expect(created).toHaveLength(1));
    const gl = created[0];
    act(() => gl.opts.onContextLost?.());
    act(() => gl.opts.onContextRestored?.());
    await waitFor(() => expect(created).toHaveLength(2));
    const second = created[1];
    act(() => second.opts.onContextLost?.());
    await waitFor(() => expect(modeOf()).toBe("fallback"));
    expect(second.dispose).toHaveBeenCalledTimes(1);
  });

  it("o renderer 2D também pausa com a aba oculta e retoma ao voltar", async () => {
    enableFakeCanvas2D();
    let visibility: DocumentVisibilityState = "visible";
    vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
    render(<AuroraOrb state="idle" />);
    await waitFor(() => expect(created2d).toHaveLength(1));
    const r = created2d[0];
    r.start.mockClear();

    visibility = "hidden";
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(r.stop).toHaveBeenCalled();
    visibility = "visible";
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(r.start).toHaveBeenCalled();
  });

  it("o renderer 2D com reduced-motion desenha frame estático e não inicia o loop", async () => {
    enableFakeCanvas2D();
    mockMatchMedia(true);
    render(<AuroraOrb state="idle" />);
    await waitFor(() => expect(created2d).toHaveLength(1));
    expect(created2d[0].renderStatic).toHaveBeenCalled();
    expect(created2d[0].start).not.toHaveBeenCalled();
  });
});
