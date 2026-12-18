import type { AuroraAlertLevel } from "../types/aurora";

type AudioContextCtor = new () => AudioContext;

const BEEP_SECONDS = 0.2;
const BEEP_GAP_SECONDS = 0.28;
const BEEP_PEAK_GAIN = 0.15;
const SILENT_GAIN = 0.0001;
const FREQUENCY_HZ: Record<"importante" | "urgente", number> = { importante: 880, urgente: 1040 };

let sharedContext: AudioContext | null = null;

function resolveContext(): AudioContext | null {
  if (sharedContext && sharedContext.state !== "closed") return sharedContext;
  const Ctor: AudioContextCtor | undefined =
    window.AudioContext ??
    (window as unknown as { webkitAudioContext?: AudioContextCtor }).webkitAudioContext;
  if (!Ctor) return null;
  sharedContext = new Ctor();
  return sharedContext;
}

function scheduleBeep(context: AudioContext, frequency: number, startAt: number) {
  const oscillator = context.createOscillator();
  const gain = context.createGain();
  oscillator.type = "sine";
  oscillator.frequency.value = frequency;
  gain.gain.setValueAtTime(SILENT_GAIN, startAt);
  gain.gain.exponentialRampToValueAtTime(BEEP_PEAK_GAIN, startAt + 0.02);
  gain.gain.exponentialRampToValueAtTime(SILENT_GAIN, startAt + BEEP_SECONDS);
  oscillator.connect(gain);
  gain.connect(context.destination);
  oscillator.start(startAt);
  oscillator.stop(startAt + BEEP_SECONDS);
}

/**
 * Bipe curto gerado por Web Audio (sem arquivo). `urgente` toca dois bipes.
 * Nunca lança: sem AudioContext, bloqueado por autoplay ou suspenso, só não toca.
 */
export async function playAlertSound(level: AuroraAlertLevel): Promise<void> {
  if (level === "info") return;
  try {
    const context = resolveContext();
    if (!context) return;
    if (context.state === "suspended") await context.resume();
    if (context.state !== "running") return;
    const frequency = FREQUENCY_HZ[level];
    const start = context.currentTime;
    scheduleBeep(context, frequency, start);
    if (level === "urgente") scheduleBeep(context, frequency, start + BEEP_GAP_SECONDS);
  } catch {
    // Áudio é um extra: autoplay bloqueado ou contexto inválido não pode quebrar o sino.
  }
}

/**
 * Navegadores só liberam áudio após um gesto do usuário: no primeiro clique/tecla
 * cria e retoma o contexto, para o primeiro alerta já poder tocar. Retorna o cleanup.
 */
export function primeAlertSound(): () => void {
  const events = ["pointerdown", "keydown"] as const;
  const unlock = () => {
    for (const name of events) window.removeEventListener(name, unlock);
    try {
      void resolveContext()
        ?.resume()
        .catch(() => undefined);
    } catch {
      // Sem Web Audio: o alerta segue só com o toast.
    }
  };
  for (const name of events) window.addEventListener(name, unlock);
  return () => {
    for (const name of events) window.removeEventListener(name, unlock);
  };
}

/** Só para testes: descarta o AudioContext compartilhado. */
export function resetAlertSoundForTests() {
  sharedContext = null;
}
