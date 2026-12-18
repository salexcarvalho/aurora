import { useId, useMemo } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { BRAND } from "../config/brand";
import { AuroraOrb } from "./aurora/AuroraOrb";
import { deriveOrbAudio } from "./aurora/orbModel";

export type OrbState = "idle" | "listening" | "thinking" | "speaking";

const COLORS: Record<OrbState, string> = {
  idle: "from-sky-500/40 to-blue-700/40",
  listening: "from-cyan-400 to-sky-600",
  thinking: "from-violet-500 to-fuchsia-600",
  speaking: "from-emerald-400 to-sky-500",
};

function orbLabel(state: OrbState, speakerName: string) {
  switch (state) {
    case "listening":
      return "Ouvindo…";
    case "thinking":
      return `${speakerName} processando…`;
    case "speaking":
      return `${speakerName} respondendo…`;
    default:
      return `Toque para falar com ${speakerName}`;
  }
}

export function VoiceOrb({
  state,
  active,
  onToggle,
  transcript,
  speakerName = BRAND.orchestratorName,
  accentGradient,
  audioLevels,
}: Readonly<{
  state: OrbState;
  active: boolean;
  onToggle: () => void;
  transcript?: string;
  speakerName?: string;
  /** Gradiente (classes Tailwind) do agente ativo — sincroniza o orb com a cor dele. */
  accentGradient?: string;
  /** Espectro normalizado do microfone, usado durante a escuta. */
  audioLevels?: number[];
}>) {
  const animating = state === "listening" || state === "speaking" || state === "thinking";
  // O núcleo usa a paleta AURORA; o gradiente do agente ativo vira só um halo ambiente.
  const gradient = accentGradient ?? COLORS[state];
  const labelId = useId();
  // Espectro real do microfone só na escuta. Na fala, o orbe simula o envelope
  // (o TTS não expõe análise de áudio — voz neural/Web Speech).
  const micAudio = useMemo(
    () => (state === "listening" ? deriveOrbAudio(audioLevels) : null),
    [state, audioLevels]
  );
  return (
    <div className="flex w-full flex-col items-center select-none">
      <motion.button
        onClick={onToggle}
        whileHover={{ scale: 1.025 }}
        whileTap={{ scale: 0.975 }}
        className="design-voice-orb group relative w-[min(82vw,23rem)] rounded-full outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80 focus-visible:ring-offset-4 focus-visible:ring-offset-slate-950"
        aria-label={active ? "Pausar voz" : "Ativar voz"}
        aria-describedby={labelId}
        aria-pressed={active}
      >
        <span
          aria-hidden="true"
          data-testid="voice-orb-accent"
          className={`pointer-events-none absolute inset-[24%] rounded-full bg-gradient-to-br ${gradient} opacity-[0.14] blur-[48px]`}
        />
        <AuroraOrb
          state={state}
          level={micAudio?.level}
          bands={micAudio?.bands}
          className={`transition-opacity duration-500 ${active || animating ? "opacity-100" : "opacity-70"}`}
        />
        <span className="pointer-events-none absolute left-[9%] top-1/2 h-px w-[13%] bg-gradient-to-r from-transparent to-cyan-300/40" />
        <span className="pointer-events-none absolute right-[9%] top-1/2 h-px w-[13%] bg-gradient-to-l from-transparent to-cyan-300/40" />
      </motion.button>

      <div className="relative -mt-2 min-h-[5.4rem] w-full max-w-xl px-4 text-center">
        <div className="inline-flex items-center gap-2 rounded-full border border-cyan-300/15 bg-slate-950/70 px-3 py-1 backdrop-blur-xl">
          <motion.span
            className={`h-1.5 w-1.5 rounded-full ${animating ? "bg-emerald-300" : "bg-cyan-300/60"}`}
            animate={animating ? { opacity: [0.4, 1, 0.4] } : undefined}
            transition={{ duration: 1, repeat: Infinity }}
          />
          <span className="text-[10px] uppercase tracking-[0.28em] text-cyan-200/80">
            {speakerName}
          </span>
        </div>
        <motion.div
          key={state}
          id={labelId}
          initial={{ opacity: 0, y: 5 }}
          animate={{ opacity: 1, y: 0 }}
          className="mt-2 text-sm font-medium text-slate-100"
        >
          {orbLabel(state, speakerName)}
        </motion.div>
        <AnimatePresence mode="wait">
          {transcript && (
            <motion.div
              key={transcript}
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              className="mx-auto mt-2 line-clamp-2 max-w-lg text-xs italic leading-relaxed text-cyan-200/85"
            >
              “{transcript}”
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}
