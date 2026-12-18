import { useEffect, useState } from "react";
import { AuroraOrb } from "../components/aurora/AuroraOrb";
import { ORB_STATE_LABEL, type AuroraOrbState } from "../components/aurora/orbModel";
import { VoiceOrb } from "../components/VoiceOrb";

/**
 * Página de preview do núcleo AURORA (somente DEV, rota /dev/orb, sem login).
 * Query string: ?state=speaking&view=hud&mic=1 — útil para screenshots automáticas.
 */
const STATES: AuroraOrbState[] = ["idle", "listening", "thinking", "speaking"];
type View = "large" | "hud";

function readParams() {
  const q = new URLSearchParams(window.location.search);
  const state = q.get("state") as AuroraOrbState | null;
  return {
    state: state && STATES.includes(state) ? state : "idle",
    view: (q.get("view") === "hud" ? "hud" : "large") as View,
    mic: q.get("mic") === "1",
  };
}

/** Espectro de microfone simulado no mesmo formato do useVoice (14 barras, piso 0,08). */
function useFakeMic(enabled: boolean) {
  const [levels, setLevels] = useState<number[] | undefined>(undefined);
  useEffect(() => {
    if (!enabled) {
      setLevels(undefined);
      return;
    }
    const id = window.setInterval(() => {
      const t = performance.now() / 1000;
      const env = 0.35 + 0.65 * Math.abs(Math.sin(t * 2.2)) * Math.abs(Math.sin(t * 0.9));
      setLevels(
        Array.from({ length: 14 }, (_, i) =>
          Math.min(1, Math.max(0.08, env * (0.5 + 0.5 * Math.sin(t * 7 + i * 0.8))))
        )
      );
    }, 45);
    return () => window.clearInterval(id);
  }, [enabled]);
  return levels;
}

export function OrbPreview() {
  const [initial] = useState(readParams);
  const [state, setState] = useState<AuroraOrbState>(initial.state);
  const [view, setView] = useState<View>(initial.view);
  const [mic, setMic] = useState(initial.mic);
  const levels = useFakeMic(mic);

  return (
    <div
      className="fixed inset-0 overflow-hidden text-[#dbe7ff]"
      style={{
        background: "radial-gradient(ellipse at 50% 45%, #0b1630 0%, #050914 60%, #02040a 100%)",
      }}
    >
      <header className="absolute left-6 top-4 text-[13px]">
        <b className="text-[15px]">AuroraOrb · preview DEV</b>
        <span className="ml-3 text-[#7f93b8]">three.js lazy · {ORB_STATE_LABEL[state]}</span>
      </header>

      <main className="absolute inset-0 grid place-items-center pb-24">
        {view === "large" ? (
          <div className="w-[min(64vh,92vw)]">
            <AuroraOrb state={state} />
          </div>
        ) : (
          <div className="w-full max-w-2xl">
            <VoiceOrb
              state={state}
              active
              onToggle={() => undefined}
              audioLevels={levels}
              transcript={state === "listening" ? "Olá Aurora, o que temos hoje?" : undefined}
            />
          </div>
        )}
      </main>

      <nav className="absolute bottom-8 left-1/2 flex -translate-x-1/2 items-center gap-2 rounded-full border border-[#16294a] bg-[rgba(8,16,34,.7)] p-2 backdrop-blur">
        {STATES.map((s) => (
          <button
            key={s}
            type="button"
            data-preview-state={s}
            onClick={() => setState(s)}
            className={`whitespace-nowrap rounded-full border px-3.5 py-2 text-[13px] ${
              s === state
                ? "border-[#2d5a94] bg-[#12305a] text-white"
                : "border-transparent text-[#9fb3d6] hover:text-white"
            }`}
          >
            {ORB_STATE_LABEL[s]}
          </button>
        ))}
        <i className="mx-1 h-[22px] w-px bg-[#1d3355]" />
        <button
          type="button"
          data-preview-toggle="view"
          onClick={() => setView(view === "large" ? "hud" : "large")}
          className="whitespace-nowrap rounded-full px-3.5 py-2 text-[13px] text-[#7fe8d6]"
        >
          {view === "large" ? "Ver no VoiceOrb (HUD)" : "Ver grande"}
        </button>
        <button
          type="button"
          data-preview-toggle="mic"
          onClick={() => setMic(!mic)}
          className="whitespace-nowrap rounded-full px-3.5 py-2 text-[13px] text-[#7fe8d6]"
        >
          {mic ? "Mic simulado: on" : "Mic simulado: off"}
        </button>
      </nav>
    </div>
  );
}
