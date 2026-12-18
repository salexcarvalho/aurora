import { useSyncExternalStore } from "react";

// Controles de voz do cockpit: microfone mudo e modo silêncio (a Aurora responde só em texto).
// Estado simples fora do React para o useVoice, o pill e o palco lerem a mesma fonte.

export interface VoiceControls {
  /** Microfone mudo: nada de captura/STT nem ativação por palmas. */
  micMuted: boolean;
  /** Silêncio: a Aurora responde em texto, sem síntese nem áudio algum. */
  voiceSilenced: boolean;
}

export const VOICE_CONTROLS_KEY = "aurora.voice.controls.v1";

const DEFAULT_CONTROLS: VoiceControls = { micMuted: false, voiceSilenced: false };

function readStored(): VoiceControls {
  try {
    const raw = globalThis.localStorage?.getItem(VOICE_CONTROLS_KEY);
    if (!raw) return DEFAULT_CONTROLS;
    const value = JSON.parse(raw) as Partial<VoiceControls>;
    return {
      micMuted: value.micMuted === true,
      voiceSilenced: value.voiceSilenced === true,
    };
  } catch {
    return DEFAULT_CONTROLS;
  }
}

function persist(controls: VoiceControls) {
  try {
    globalThis.localStorage?.setItem(VOICE_CONTROLS_KEY, JSON.stringify(controls));
  } catch {
    // Sem armazenamento (modo privado): vale só para esta sessão.
  }
}

let current: VoiceControls = readStored();
const listeners = new Set<() => void>();

export function getVoiceControls(): VoiceControls {
  return current;
}

export function setVoiceControls(patch: Partial<VoiceControls>) {
  const next = { ...current, ...patch };
  if (next.micMuted === current.micMuted && next.voiceSilenced === current.voiceSilenced) return;
  current = next;
  persist(next);
  for (const listener of listeners) listener();
}

/** Relê o armazenamento (usado em testes e quando outra aba altera o valor). */
export function reloadVoiceControls() {
  current = readStored();
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useVoiceControls(): VoiceControls {
  return useSyncExternalStore(subscribe, getVoiceControls, getVoiceControls);
}

if (typeof window !== "undefined") {
  window.addEventListener("storage", (event) => {
    if (event.key === VOICE_CONTROLS_KEY) reloadVoiceControls();
  });
}
