import { getVoiceControls } from "./voiceControls";

export interface VoicePreferences {
  soundCues: boolean;
  clapEnabled: boolean;
  clapSensitivity: number;
  diagnosticEnabled: boolean;
}

export const VOICE_PREFERENCES_KEY = "aurora.voice.preferences.v1";
export const VOICE_PREFERENCES_EVENT = "aurora:voice-preferences";

export const DEFAULT_VOICE_PREFERENCES: VoicePreferences = {
  soundCues: true,
  clapEnabled: false,
  clapSensitivity: 0.68,
  diagnosticEnabled: false,
};

export const AURORA_BROWSER_VOICE_PROFILE = {
  rate: 0.96,
  pitch: 0.78,
  volume: 0.96,
} as const;

type VoiceCue = "activate" | "clap" | "response" | "standby" | "error";

const CUE_PATTERNS: Record<
  VoiceCue,
  Array<{
    frequency: number;
    delay: number;
    duration: number;
    gain: number;
    type: OscillatorType;
  }>
> = {
  activate: [
    // Assinatura original em ascensão: curta o bastante para a interface,
    // distinta de trilhas de cinema e sem qualquer amostra externa.
    { frequency: 110, delay: 0, duration: 0.52, gain: 0.038, type: "sine" },
    { frequency: 164.81, delay: 0.08, duration: 0.62, gain: 0.052, type: "sine" },
    { frequency: 246.94, delay: 0.2, duration: 0.58, gain: 0.043, type: "triangle" },
    { frequency: 329.63, delay: 0.38, duration: 0.48, gain: 0.036, type: "sine" },
    { frequency: 493.88, delay: 0.58, duration: 0.36, gain: 0.029, type: "triangle" },
    { frequency: 739.99, delay: 0.76, duration: 0.3, gain: 0.021, type: "sine" },
  ],
  clap: [
    { frequency: 220, delay: 0, duration: 0.14, gain: 0.045, type: "triangle" },
    { frequency: 440, delay: 0.08, duration: 0.18, gain: 0.036, type: "sine" },
  ],
  response: [
    { frequency: 196, delay: 0, duration: 0.1, gain: 0.026, type: "sine" },
    { frequency: 293.66, delay: 0.035, duration: 0.12, gain: 0.022, type: "triangle" },
  ],
  standby: [
    { frequency: 293.66, delay: 0, duration: 0.14, gain: 0.032, type: "sine" },
    { frequency: 174.61, delay: 0.06, duration: 0.18, gain: 0.026, type: "sine" },
  ],
  error: [
    { frequency: 185, delay: 0, duration: 0.18, gain: 0.034, type: "triangle" },
    { frequency: 138.59, delay: 0.08, duration: 0.22, gain: 0.028, type: "sine" },
  ],
};

function clampSensitivity(value: unknown) {
  const numeric = typeof value === "number" ? value : Number(value);
  return Number.isFinite(numeric)
    ? Math.min(1, Math.max(0.25, numeric))
    : DEFAULT_VOICE_PREFERENCES.clapSensitivity;
}

export function loadVoicePreferences(): VoicePreferences {
  if (typeof window === "undefined") return DEFAULT_VOICE_PREFERENCES;
  try {
    const raw = window.localStorage.getItem(VOICE_PREFERENCES_KEY);
    if (!raw) return DEFAULT_VOICE_PREFERENCES;
    const value = JSON.parse(raw) as Partial<VoicePreferences>;
    return {
      soundCues:
        typeof value.soundCues === "boolean"
          ? value.soundCues
          : DEFAULT_VOICE_PREFERENCES.soundCues,
      clapEnabled:
        typeof value.clapEnabled === "boolean"
          ? value.clapEnabled
          : DEFAULT_VOICE_PREFERENCES.clapEnabled,
      clapSensitivity: clampSensitivity(value.clapSensitivity),
      diagnosticEnabled:
        typeof value.diagnosticEnabled === "boolean"
          ? value.diagnosticEnabled
          : DEFAULT_VOICE_PREFERENCES.diagnosticEnabled,
    };
  } catch {
    return DEFAULT_VOICE_PREFERENCES;
  }
}

export function saveVoicePreferences(preferences: VoicePreferences) {
  if (typeof window === "undefined") return;
  const normalized: VoicePreferences = {
    soundCues: Boolean(preferences.soundCues),
    clapEnabled: Boolean(preferences.clapEnabled),
    clapSensitivity: clampSensitivity(preferences.clapSensitivity),
    diagnosticEnabled: Boolean(preferences.diagnosticEnabled),
  };
  window.localStorage.setItem(VOICE_PREFERENCES_KEY, JSON.stringify(normalized));
  window.dispatchEvent(new CustomEvent(VOICE_PREFERENCES_EVENT));
}

export function scoreBrazilianPortugueseVoice(voice: Pick<SpeechSynthesisVoice, "name" | "lang">) {
  const name = voice.name.toLowerCase();
  const lang = voice.lang.toLowerCase();
  let score = 0;
  if (lang.startsWith("pt-br")) score += 12;
  else if (lang.startsWith("pt")) score += 7;
  if (/natural|neural|online|premium/.test(name)) score += 4;
  if (/daniel|antonio|antônio|ricardo|felipe|faber|cadu|jeff|male|mascul/.test(name)) score += 6;
  if (/luciana|francisca|maria|female|feminina/.test(name)) score -= 4;
  if (/compact|espeak|festival/.test(name)) score -= 4;
  return score;
}

const NATURAL_VOICE_PATTERN = /natural|neural|online|google/i;

/**
 * Voz do navegador considerada natural (neural/online). Vozes locais compactas
 * (espeak, festival...) soam robóticas e nunca são usadas como fallback.
 */
export function isNaturalVoice(voice: Pick<SpeechSynthesisVoice, "name">) {
  return NATURAL_VOICE_PATTERN.test(voice.name);
}

/** Vozes pt-* naturais do navegador, da melhor para a pior; vazio = ficar só em texto. */
export function naturalPortugueseVoices<T extends Pick<SpeechSynthesisVoice, "name" | "lang">>(
  voices: readonly T[]
): T[] {
  return voices
    .filter((voice) => voice.lang.toLowerCase().startsWith("pt") && isNaturalVoice(voice))
    .sort((a, b) => scoreBrazilianPortugueseVoice(b) - scoreBrazilianPortugueseVoice(a));
}

/**
 * Assinatura sonora original, sintetizada no dispositivo com Web Audio.
 * Não usa amostras, músicas, vozes de terceiros ou arquivos externos.
 */
export async function playVoiceCue(cue: VoiceCue): Promise<boolean> {
  if (typeof window === "undefined" || !loadVoicePreferences().soundCues) return false;
  if (getVoiceControls().voiceSilenced) return false; // silêncio: nem sons de abertura
  const AudioContextClass =
    window.AudioContext ??
    (window as typeof window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AudioContextClass) return false;

  let context: AudioContext | null = null;
  try {
    context = new AudioContextClass();
    if (context.state === "suspended") await context.resume();
    const startedAt = context.currentTime + 0.015;
    const master = context.createGain();
    master.gain.setValueAtTime(0.0001, startedAt);
    master.gain.exponentialRampToValueAtTime(0.9, startedAt + 0.025);
    master.connect(context.destination);

    let duration = 0;
    for (const tone of CUE_PATTERNS[cue]) {
      const oscillator = context.createOscillator();
      const filter = context.createBiquadFilter();
      const gain = context.createGain();
      const toneStart = startedAt + tone.delay;
      const toneEnd = toneStart + tone.duration;
      duration = Math.max(duration, tone.delay + tone.duration);

      oscillator.type = tone.type;
      oscillator.frequency.setValueAtTime(tone.frequency, toneStart);
      oscillator.frequency.exponentialRampToValueAtTime(tone.frequency * 1.035, toneEnd);
      filter.type = "lowpass";
      filter.frequency.setValueAtTime(1_850, toneStart);
      filter.Q.setValueAtTime(0.7, toneStart);
      gain.gain.setValueAtTime(0.0001, toneStart);
      gain.gain.exponentialRampToValueAtTime(tone.gain, toneStart + 0.025);
      gain.gain.exponentialRampToValueAtTime(0.0001, toneEnd);

      oscillator.connect(filter).connect(gain).connect(master);
      oscillator.start(toneStart);
      oscillator.stop(toneEnd + 0.015);
    }

    master.gain.setValueAtTime(0.9, startedAt + Math.max(0.03, duration - 0.06));
    master.gain.exponentialRampToValueAtTime(0.0001, startedAt + duration + 0.04);
    await new Promise<void>((resolve) => window.setTimeout(resolve, (duration + 0.08) * 1_000));
    return true;
  } catch {
    return false;
  } finally {
    if (context && context.state !== "closed") void context.close().catch(() => undefined);
  }
}
