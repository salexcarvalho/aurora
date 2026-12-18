import { useEffect, useRef, useState } from "react";
import { ORB_STATE_LABEL, type AuroraOrbState } from "./orbModel";
import type { OrbInput, OrbRenderer, OrbRendererOptions } from "./orbRenderer";
import { detectCanvas2D, selectOrbBackend } from "./webglSupport";

export type AuroraOrbProps = Readonly<{
  state: AuroraOrbState;
  /** Nível de áudio 0..1. Ausente → o orbe simula o sinal do estado (inclusive a fala). */
  level?: number;
  /** Espectro 0..1 (qualquer tamanho; é reamostrado). */
  bands?: readonly number[] | Float32Array;
  className?: string;
}>;

/** Ordem de preferência: WebGL (GPU real) → Canvas 2D → gradiente CSS (sem backend). */
type Backend = "webgl" | "canvas2d";

/**
 * pending: carregando o chunk do renderer · lost: contexto WebGL perdido (aguarda
 * restore) · fallback: gradiente CSS (nem WebGL nem Canvas 2D disponíveis).
 */
type Mode = "pending" | "webgl" | "canvas2d" | "lost" | "fallback";

const MODE_ATTR: Record<Mode, string> = {
  pending: "loading",
  webgl: "webgl",
  canvas2d: "canvas2d",
  lost: "context-lost",
  fallback: "fallback",
};

/** Tempo que o contexto WebGL perdido tem para voltar antes de migrar para o Canvas 2D. */
const CONTEXT_RESTORE_GRACE_MS = 2500;

/** Quantas vezes um contexto WebGL perdido pode ser recriado antes de migrar para o 2D. */
const MAX_CONTEXT_RESTORES = 1;

const CANVAS_MASK = "radial-gradient(circle closest-side, #000 82%, transparent 100%)";

type RendererFactory = (opts: OrbRendererOptions) => OrbRenderer;

/** Carrega o renderer do backend sob demanda (three.js só entra no chunk WebGL). */
function loadFactory(backend: Backend): Promise<RendererFactory> {
  if (backend === "webgl") return import("./orbRenderer").then((m) => m.createOrbRenderer);
  return import("./orbRenderer2d").then((m) => m.createOrbRenderer2d);
}

function usePrefersReducedMotion() {
  const query = "(prefers-reduced-motion: reduce)";
  const [reduced, setReduced] = useState(
    () => typeof window !== "undefined" && !!window.matchMedia?.(query).matches
  );
  useEffect(() => {
    const mql = window.matchMedia?.(query);
    if (!mql) return;
    const onChange = () => setReduced(mql.matches);
    onChange();
    mql.addEventListener?.("change", onChange);
    return () => mql.removeEventListener?.("change", onChange);
  }, []);
  return reduced;
}

type Visibility = { page: boolean; viewport: boolean };

/** Liga/desliga o loop conforme visibilidade da aba, viewport e reduced-motion. */
function syncRenderer(r: OrbRenderer | null, { page, viewport }: Visibility, reduced: boolean) {
  if (!r) return;
  if (reduced) {
    r.stop();
    r.renderStatic();
  } else if (page && viewport) r.start();
  else r.stop();
}

/** Observa tamanho, viewport e visibilidade da aba; devolve a função de limpeza. */
function observeContainer(
  container: HTMLElement,
  getRenderer: () => OrbRenderer | null,
  isReduced: () => boolean,
  visibility: Visibility,
  sync: () => void
) {
  const cleanups: Array<() => void> = [];
  if (typeof ResizeObserver !== "undefined") {
    const ro = new ResizeObserver((entries) => {
      const box = entries[entries.length - 1]?.contentRect;
      if (!box) return;
      getRenderer()?.resize(box.width, box.height);
      if (isReduced()) getRenderer()?.renderStatic();
    });
    ro.observe(container);
    cleanups.push(() => ro.disconnect());
  }
  if (typeof IntersectionObserver !== "undefined") {
    const io = new IntersectionObserver((entries) => {
      const entry = entries[entries.length - 1];
      if (!entry) return;
      visibility.viewport = entry.isIntersecting;
      sync();
    });
    io.observe(container);
    cleanups.push(() => io.disconnect());
  }
  const onVisibility = () => {
    visibility.page = document.visibilityState !== "hidden";
    sync();
  };
  document.addEventListener("visibilitychange", onVisibility);
  cleanups.push(() => document.removeEventListener("visibilitychange", onVisibility));
  visibility.page = document.visibilityState !== "hidden";
  return () => cleanups.forEach((fn) => fn());
}

/**
 * Núcleo de voz AURORA — esfera holográfica. Usa WebGL (three.js carregado sob
 * demanda) só com GPU real e sem prefers-reduced-motion; com renderer de software
 * (SwiftShader/llvmpipe), sem WebGL, com reduced-motion ou se o contexto não voltar,
 * usa o renderer Canvas 2D com o mesmo visual. Override: localStorage `aurora.orb.mode`. Só sem nenhum dos dois mostra
 * um gradiente CSS animado; com prefers-reduced-motion, desenha um único frame estático.
 */
export function AuroraOrb({ state, level, bands, className }: AuroraOrbProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const hostRef = useRef<HTMLDivElement>(null);
  const rendererRef = useRef<OrbRenderer | null>(null);
  const inputRef = useRef<OrbInput>({ state, level, bands });
  const reducedMotion = usePrefersReducedMotion();
  const reducedRef = useRef(reducedMotion);
  const [choice] = useState(() => selectOrbBackend(reducedMotion));
  const allowSoftwareRef = useRef(choice.allowSoftware);
  const [backend, setBackend] = useState<Backend | null>(choice.backend);
  const restoresRef = useRef(0);
  const [mode, setMode] = useState<Mode>(() => (backend ? "pending" : "fallback"));
  // Incrementa para recriar o renderer depois de um webglcontextrestored.
  const [epoch, setEpoch] = useState(0);
  const visibilityRef = useRef<Visibility>({ page: true, viewport: true });
  const syncRef = useRef<() => void>(() => undefined);

  inputRef.current = { state, level, bands };

  // Cria o renderer do backend atual (import dinâmico) e cuida do ciclo de vida.
  useEffect(() => {
    if (!backend) return;
    const host = hostRef.current;
    const container = containerRef.current;
    if (!host || !container) return;
    let cancelled = false;
    let renderer: OrbRenderer | null = null;
    let lostTimer: ReturnType<typeof setTimeout> | undefined;
    let stopObserving: () => void = () => undefined;

    /** Para o loop e libera o renderer (canvas, geometrias, contexto) — idempotente. */
    const release = () => {
      stopObserving();
      stopObserving = () => undefined;
      rendererRef.current = null;
      renderer?.dispose();
      renderer = null;
    };

    /** Sem este backend: tenta o Canvas 2D; se também não houver, gradiente CSS. */
    const degrade = () => {
      if (cancelled) return;
      clearTimeout(lostTimer);
      release();
      if (backend === "webgl" && detectCanvas2D()) {
        setMode("pending");
        setBackend("canvas2d");
      } else {
        setMode("fallback");
      }
    };

    const sync = () => syncRenderer(rendererRef.current, visibilityRef.current, reducedRef.current);
    syncRef.current = sync;

    loadFactory(backend)
      .then((create) => {
        if (cancelled) return;
        renderer = create({
          host,
          getInput: () => inputRef.current,
          allowSoftware: allowSoftwareRef.current,
          onContextLost: () => {
            if (cancelled) return;
            renderer?.stop();
            // Só uma tentativa de restore: a segunda perda migra direto para o 2D.
            if (restoresRef.current >= MAX_CONTEXT_RESTORES) return degrade();
            setMode("lost");
            lostTimer = setTimeout(degrade, CONTEXT_RESTORE_GRACE_MS);
          },
          onContextRestored: () => {
            if (cancelled) return;
            clearTimeout(lostTimer);
            if (restoresRef.current >= MAX_CONTEXT_RESTORES) return degrade();
            restoresRef.current += 1;
            setMode("pending");
            setEpoch((e) => e + 1);
          },
        });
        rendererRef.current = renderer;
        const rect = container.getBoundingClientRect();
        renderer.resize(rect.width, rect.height);
        stopObserving = observeContainer(
          container,
          () => rendererRef.current,
          () => reducedRef.current,
          visibilityRef.current,
          sync
        );
        setMode(backend);
        sync();
      })
      .catch(degrade);

    return () => {
      cancelled = true;
      clearTimeout(lostTimer);
      syncRef.current = () => undefined;
      release();
    };
  }, [epoch, backend]);

  // Reduced-motion: alterna entre loop e frame estático.
  useEffect(() => {
    reducedRef.current = reducedMotion;
    syncRef.current();
  }, [reducedMotion]);

  // Em reduced-motion, cada mudança de estado redesenha o frame estático.
  useEffect(() => {
    if (reducedMotion) rendererRef.current?.renderStatic();
  }, [state, reducedMotion]);

  const showFallback = mode !== "webgl" && mode !== "canvas2d";
  const label = `Núcleo de voz AURORA — ${ORB_STATE_LABEL[state]}`;

  return (
    <div
      ref={containerRef}
      role="img"
      aria-label={label}
      data-testid="aurora-orb"
      data-orb-state={state}
      data-orb-mode={MODE_ATTR[mode]}
      data-reduced-motion={reducedMotion ? "true" : "false"}
      data-audio-source={typeof level === "number" ? "external" : "simulated"}
      className={`aurora-orb relative isolate aspect-square w-full ${className ?? ""}`}
    >
      {showFallback && (
        <div
          className="aurora-orb-fallback pointer-events-none absolute inset-0"
          data-testid="aurora-orb-fallback"
          aria-hidden="true"
        >
          <span className="aurora-orb-fallback__halo" />
          <span className="aurora-orb-fallback__ring" />
          <span className="aurora-orb-fallback__sphere" />
          <span className="aurora-orb-fallback__core" />
        </div>
      )}
      <div
        ref={hostRef}
        className="pointer-events-none absolute inset-0"
        style={{
          opacity: showFallback ? 0 : 1,
          transition: "opacity 400ms ease",
          // O halo do núcleo é maior que o quadro: a máscara radial evita a borda
          // quadrada do canvas quando o glow cresce com a voz.
          maskImage: CANVAS_MASK,
          WebkitMaskImage: CANVAS_MASK,
        }}
        aria-hidden="true"
      />
    </div>
  );
}
