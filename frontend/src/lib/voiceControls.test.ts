// Silêncio e microfone mudo: sem síntese/áudio em silêncio, sem captura com o mic mudo.
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getVoiceControls, reloadVoiceControls, setVoiceControls, VOICE_CONTROLS_KEY } from "./voiceControls";
import { useVoice } from "./useVoice";

class FakeRecognition {
  static created = 0;
  continuous = false;
  interimResults = false;
  lang = "";
  maxAlternatives = 1;
  start = vi.fn();
  stop = vi.fn();
  abort = vi.fn();
  constructor() {
    FakeRecognition.created += 1;
  }
}

const spoken: unknown[] = [];

function synthesizeCalls(fetchMock: ReturnType<typeof vi.fn>) {
  return fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/tts/synthesize"));
}

beforeEach(() => {
  window.localStorage.clear();
  reloadVoiceControls();
  spoken.length = 0;
  FakeRecognition.created = 0;
  Object.defineProperty(window, "SpeechRecognition", { configurable: true, value: FakeRecognition });
  Object.defineProperty(window, "speechSynthesis", {
    configurable: true,
    value: {
      speaking: false,
      speak: (u: unknown) => spoken.push(u),
      cancel: vi.fn(),
      getVoices: () => [],
      onvoiceschanged: null,
    },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  delete window.SpeechRecognition;
  window.localStorage.clear();
  reloadVoiceControls();
});

describe("voiceControls — persistência", () => {
  it("grava no localStorage e relê o estado salvo", () => {
    setVoiceControls({ micMuted: true });
    expect(JSON.parse(window.localStorage.getItem(VOICE_CONTROLS_KEY) ?? "{}")).toEqual({
      micMuted: true,
      voiceSilenced: false,
    });
    window.localStorage.setItem(VOICE_CONTROLS_KEY, JSON.stringify({ voiceSilenced: true }));
    reloadVoiceControls();
    expect(getVoiceControls()).toEqual({ micMuted: false, voiceSilenced: true });
  });

  it("ignora JSON inválido sem lançar", () => {
    window.localStorage.setItem(VOICE_CONTROLS_KEY, "{quebrado");
    reloadVoiceControls();
    expect(getVoiceControls()).toEqual({ micMuted: false, voiceSilenced: false });
  });
});

describe("useVoice — modo silêncio", () => {
  it("não chama o synthesize nem toca nada", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: false, status: 503, json: async () => ({}) });
    vi.stubGlobal("fetch", fetchMock);
    setVoiceControls({ voiceSilenced: true });
    const { result } = renderHook(() => useVoice());

    act(() => result.current.speak("Bom dia, Usuário.", { agentId: "aurora" }));

    expect(synthesizeCalls(fetchMock)).toHaveLength(0);
    expect(spoken).toHaveLength(0);
    expect(result.current.speaking).toBe(false);
  });

  it("ativar no meio da fala aborta a síntese e esvazia a fila", async () => {
    let signal: AbortSignal | undefined;
    const fetchMock = vi.fn((_url: string, init?: RequestInit) => {
      if (!String(_url).endsWith("/tts/synthesize")) {
        return Promise.resolve({ ok: false, status: 503, json: async () => ({}) });
      }
      signal = init?.signal ?? undefined;
      return new Promise(() => undefined); // síntese que nunca termina
    });
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useVoice());

    act(() => {
      result.current.speak("Primeira fala longa para sintetizar.", { agentId: "aurora" });
      result.current.speak("Segunda fala na fila.", { agentId: "aurora" });
    });
    await waitFor(() => expect(result.current.speaking).toBe(true));

    act(() => setVoiceControls({ voiceSilenced: true }));

    await waitFor(() => expect(result.current.speaking).toBe(false));
    expect(signal?.aborted).toBe(true);
    expect(synthesizeCalls(fetchMock)).toHaveLength(1); // a 2ª fala da fila nunca foi sintetizada
  });
});

describe("useVoice — microfone mudo", () => {
  it("startListening não inicia captura", () => {
    setVoiceControls({ micMuted: true });
    const { result } = renderHook(() => useVoice());

    act(() => result.current.startListening());

    expect(FakeRecognition.created).toBe(0);
    expect(result.current.listening).toBe(false);
  });

  it("sem mudo a captura inicia normalmente", () => {
    const { result } = renderHook(() => useVoice());

    act(() => result.current.startListening());

    expect(FakeRecognition.created).toBe(1);
  });
});
