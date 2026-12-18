// Testa a fila de fala do useVoice: execução sequencial (sem sobreposição),
// identidade do agente falante e drenagem mesmo com erro de síntese.
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { isFillerOnlyTranscript, useVoice } from "./useVoice";

interface FakeUtterance {
  text: string;
  rate?: number;
  pitch?: number;
  volume?: number;
  onend?: () => void;
  onerror?: () => void;
}

const spoken: FakeUtterance[] = [];

interface FakeVoice {
  name: string;
  lang: string;
}

const NATURAL_VOICE: FakeVoice = {
  name: "Microsoft Francisca Online (Natural) - Portuguese (Brazil)",
  lang: "pt-BR",
};
let browserVoices: FakeVoice[] = [];

function installSpeechSynthesis() {
  Object.defineProperty(window, "speechSynthesis", {
    configurable: true,
    value: {
      speaking: false,
      speak: (u: FakeUtterance) => spoken.push(u),
      cancel: vi.fn(),
      getVoices: () => browserVoices,
      onvoiceschanged: null,
    },
  });
}

class FakeRecognition {
  static instance: FakeRecognition | null = null;
  lang = "";
  continuous = false;
  interimResults = false;
  maxAlternatives = 1;
  onresult: ((ev: SpeechRecognitionEvent) => void) | null = null;
  onerror: ((ev: SpeechRecognitionErrorEvent) => void) | null = null;
  onend: (() => void) | null = null;
  onstart: (() => void) | null = null;
  start = vi.fn(() => this.onstart?.());
  stop = vi.fn();
  abort = vi.fn();

  constructor() {
    FakeRecognition.instance = this;
  }
}

function recognitionResult(text: string, isFinal = true): SpeechRecognitionEvent {
  return {
    resultIndex: 0,
    results: {
      length: 1,
      item: () => ({
        isFinal,
        length: 1,
        item: () => ({ transcript: text, confidence: 1 }),
        0: { transcript: text, confidence: 1 },
      }),
      0: {
        isFinal,
        length: 1,
        item: () => ({ transcript: text, confidence: 1 }),
        0: { transcript: text, confidence: 1 },
      },
    },
  } as unknown as SpeechRecognitionEvent;
}

beforeEach(() => {
  spoken.length = 0;
  browserVoices = [NATURAL_VOICE];
  // Voz neural (edge) indisponível → força o caminho Web Speech (determinístico no teste).
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({ ok: false, status: 503, json: async () => ({}) })
  );
  vi.stubGlobal(
    "SpeechSynthesisUtterance",
    class {
      text: string;
      lang = "";
      rate = 1;
      pitch = 1;
      volume = 1;
      voice: unknown = null;
      onend?: () => void;
      onerror?: () => void;
      constructor(text: string) {
        this.text = text;
      }
    }
  );
  installSpeechSynthesis();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  delete window.SpeechRecognition;
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: undefined });
  FakeRecognition.instance = null;
});

describe("useVoice — STT local progressivo", () => {
  it("prefere o backend local e envia um bloco de áudio sem depender do SpeechRecognition", async () => {
    let meterFrame: FrameRequestCallback | null = null;
    vi.stubGlobal(
      "requestAnimationFrame",
      vi.fn((callback: FrameRequestCallback) => {
        meterFrame = callback;
        return 1;
      })
    );
    vi.stubGlobal("cancelAnimationFrame", vi.fn());
    vi.stubGlobal(
      "AudioContext",
      class {
        state: AudioContextState = "running";
        createAnalyser() {
          return {
            fftSize: 256,
            smoothingTimeConstant: 0,
            frequencyBinCount: 128,
            getByteFrequencyData: (data: Uint8Array) => data.fill(170),
            disconnect: vi.fn(),
          };
        }
        createMediaStreamSource() {
          return { connect: vi.fn(), disconnect: vi.fn() };
        }
        resume = vi.fn().mockResolvedValue(undefined);
        close = vi.fn().mockResolvedValue(undefined);
      }
    );
    class FakeMediaRecorder {
      static instance: FakeMediaRecorder | null = null;
      static isTypeSupported = () => true;
      state: RecordingState = "inactive";
      mimeType = "audio/webm;codecs=opus";
      ondataavailable: ((event: BlobEvent) => void) | null = null;
      onstop: (() => void) | null = null;
      onerror: (() => void) | null = null;
      constructor(_stream: MediaStream, _options?: MediaRecorderOptions) {
        FakeMediaRecorder.instance = this;
      }
      start() {
        this.state = "recording";
      }
      stop() {
        this.state = "inactive";
        this.ondataavailable?.({ data: new Blob(["audio"], { type: this.mimeType }) } as BlobEvent);
        this.onstop?.();
      }
    }
    const track = { stop: vi.fn() };
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [track] }) },
    });
    vi.stubGlobal("MediaRecorder", FakeMediaRecorder);
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/stt/status")) {
        return { ok: true, status: 200, json: async () => ({ available: true }) } as Response;
      }
      if (url.endsWith("/api/stt/transcribe")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({ text: "abrir agenda", language: "pt", duration_seconds: 1 }),
        } as Response;
      }
      return { ok: false, status: 503, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => useVoice(undefined, { autoCommit: false }));
    await waitFor(() => expect(result.current.recognitionEngine).toBe("local"));

    act(() => result.current.startListening());
    await waitFor(() => expect(result.current.listening).toBe(true));
    act(() => meterFrame?.(100));
    act(() => meterFrame?.(200));
    expect(result.current.audioLevels.some((level) => level >= 0.95)).toBe(true);
    await act(async () => {
      await new Promise((resolve) => window.setTimeout(resolve, 250));
    });
    const firstSegment = FakeMediaRecorder.instance!;
    act(() => firstSegment.stop());
    await waitFor(() => expect(result.current.transcript).toBe("abrir agenda"));
    act(() => result.current.stopListening());
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/stt/transcribe",
      expect.objectContaining({ method: "POST", body: expect.any(Blob) })
    );
    expect(track.stop).toHaveBeenCalled();
  });

  it("descarta o bloco parcial ao pausar o microfone para o Aurora falar", async () => {
    class FakeMediaRecorder {
      static isTypeSupported = () => true;
      state: RecordingState = "inactive";
      mimeType = "audio/webm;codecs=opus";
      ondataavailable: ((event: BlobEvent) => void) | null = null;
      onstop: (() => void) | null = null;
      onerror: (() => void) | null = null;
      constructor(_stream: MediaStream, _options?: MediaRecorderOptions) {}
      start() {
        this.state = "recording";
      }
      stop() {
        this.state = "inactive";
        this.ondataavailable?.({
          data: new Blob(["partial"], { type: this.mimeType }),
        } as BlobEvent);
        this.onstop?.();
      }
    }
    const getUserMedia = vi.fn().mockResolvedValue({ getTracks: () => [{ stop: vi.fn() }] });
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia },
    });
    vi.stubGlobal("MediaRecorder", FakeMediaRecorder);
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/stt/status")) {
        return { ok: true, status: 200, json: async () => ({ available: true }) } as Response;
      }
      return { ok: false, status: 503, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => useVoice());
    await waitFor(() => expect(result.current.recognitionEngine).toBe("local"));
    act(() => result.current.startListening());
    await waitFor(() => expect(result.current.listening).toBe(true));

    act(() => result.current.speak("Resposta do Aurora.", { agentId: "aurora" }));
    await waitFor(() => expect(spoken).toHaveLength(1));
    expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith("/api/stt/transcribe"))).toBe(
      false
    );

    act(() => spoken[0].onend?.());
    await waitFor(() => expect(getUserMedia).toHaveBeenCalledTimes(2));
    act(() => result.current.stopListening());
    expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith("/api/stt/transcribe"))).toBe(
      false
    );
  });
});

describe("useVoice — fila de fala sequencial", () => {
  it("só arma o microfone depois que a saudação inicial termina", async () => {
    Object.defineProperty(window, "SpeechRecognition", {
      configurable: true,
      value: FakeRecognition,
    });
    const { result } = renderHook(() => useVoice());

    act(() =>
      result.current.speak("Aurora online.", {
        agentId: "aurora",
        listenAfter: true,
      })
    );
    await waitFor(() => expect(spoken).toHaveLength(1));
    expect(FakeRecognition.instance).toBeNull();

    act(() => spoken[0].onend?.());
    await waitFor(() => expect(FakeRecognition.instance?.start).toHaveBeenCalledTimes(1));
  });

  it("mantém a identidade grave e controlada do Aurora em uma especialização", async () => {
    const { result } = renderHook(() => useVoice());

    act(() =>
      result.current.speak("Analisando a arquitetura.", { agentId: "aurora", label: "Arquitetura" })
    );

    await waitFor(() => expect(spoken).toHaveLength(1));
    expect(spoken[0].rate).toBe(0.96);
    expect(spoken[0].pitch).toBe(0.78);
    expect(spoken[0].volume).toBe(0.96);
  });

  it("fala um agente por vez: o próximo só começa após o término do anterior", async () => {
    const { result } = renderHook(() => useVoice());

    act(() => {
      result.current.speak("Resumo do Atlas.", {
        agentId: "atlas",
        label: "Atlas",
      });
      result.current.speak("Resumo do Acervo.", { agentId: "acervo", label: "Acervo" });
    });

    // apenas o primeiro áudio toca; o segundo aguarda na fila (sem sobreposição)
    await waitFor(() => expect(spoken).toHaveLength(1));
    expect(spoken[0].text).toBe("Resumo do Atlas.");
    expect(result.current.speakingAgentId).toBe("atlas");

    // término do primeiro libera o segundo
    act(() => spoken[0].onend?.());
    await waitFor(() => expect(spoken).toHaveLength(2));
    expect(spoken[1].text).toBe("Resumo do Acervo.");
    await waitFor(() => expect(result.current.speakingAgentId).toBe("acervo"));

    // fim da fila: ninguém falando
    act(() => spoken[1].onend?.());
    await waitFor(() => expect(result.current.speakingAgentId).toBeNull());
  });

  it("erro de síntese não trava a fila: o próximo agente ainda fala", async () => {
    const { result } = renderHook(() => useVoice());

    act(() => {
      result.current.speak("Primeiro.", { agentId: "atlas" });
      result.current.speak("Segundo.", { agentId: "acervo" });
    });

    await waitFor(() => expect(spoken).toHaveLength(1));
    act(() => spoken[0].onerror?.());

    await waitFor(() => expect(spoken).toHaveLength(2));
    expect(spoken[1].text).toBe("Segundo.");
  });

  it("cancelSpeech limpa a fila e o estado do falante", async () => {
    const { result } = renderHook(() => useVoice());

    act(() => {
      result.current.speak("Primeiro.", { agentId: "atlas" });
      result.current.speak("Segundo.", { agentId: "acervo" });
    });
    await waitFor(() => expect(result.current.speaking).toBe(true));

    act(() => result.current.cancelSpeech());
    expect(result.current.speaking).toBe(false);
    expect(result.current.speakingAgentId).toBeNull();

    // término tardio do primeiro áudio não dispara o segundo (fila vazia)
    act(() => spoken[0]?.onend?.());
    await new Promise((r) => setTimeout(r, 20));
    expect(spoken).toHaveLength(1);
  });
});

describe("useVoice — qualidade da transcrição", () => {
  it("rejeita hesitações isoladas sem bloquear comandos que começam por 'um'", () => {
    expect(isFillerOnlyTranscript("Um Um Um um")).toBe(true);
    expect(isFillerOnlyTranscript("hum... ahn, é")).toBe(true);
    expect(isFillerOnlyTranscript("um projeto novo")).toBe(false);
    expect(isFillerOnlyTranscript("abrir o VS Code")).toBe(false);
  });
});

describe("useVoice — recuperação do reconhecimento", () => {
  it("interrompe sem loop quando o navegador nega o microfone", () => {
    Object.defineProperty(window, "SpeechRecognition", {
      configurable: true,
      value: FakeRecognition,
    });
    const { result } = renderHook(() => useVoice());

    act(() => result.current.startListening());
    const recognition = FakeRecognition.instance!;
    expect(result.current.recognitionState).toBe("listening");

    act(() => {
      recognition.onerror?.({
        error: "not-allowed",
        message: "",
        type: "error",
      } as SpeechRecognitionErrorEvent);
      recognition.onend?.();
    });

    expect(result.current.recognitionState).toBe("denied");
    expect(result.current.lastRecognitionError).toContain("microfone negado");
    expect(recognition.start).toHaveBeenCalledTimes(1);
  });

  it("limita as tentativas de recuperação após erros transitórios", () => {
    vi.useFakeTimers();
    Object.defineProperty(window, "SpeechRecognition", {
      configurable: true,
      value: FakeRecognition,
    });
    const { result } = renderHook(() => useVoice());

    act(() => result.current.startListening());
    const recognition = FakeRecognition.instance!;
    for (const delay of [500, 1_000, 2_000]) {
      act(() => {
        recognition.onerror?.({
          error: "network",
          message: "",
          type: "error",
        } as SpeechRecognitionErrorEvent);
        recognition.onend?.();
        vi.advanceTimersByTime(delay);
      });
    }
    act(() => {
      recognition.onerror?.({
        error: "network",
        message: "",
        type: "error",
      } as SpeechRecognitionErrorEvent);
      recognition.onend?.();
      vi.runOnlyPendingTimers();
    });

    expect(result.current.recognitionState).toBe("unavailable");
    expect(result.current.lastRecognitionError).toContain("falhou repetidamente");
    expect(recognition.start).toHaveBeenCalledTimes(4);
  });

  it("suprime somente duplicatas imediatas do mesmo comando", () => {
    vi.useFakeTimers();
    Object.defineProperty(window, "SpeechRecognition", {
      configurable: true,
      value: FakeRecognition,
    });
    const onCommand = vi.fn();
    const { result } = renderHook(() => useVoice(onCommand));

    act(() => result.current.startListening());
    const recognition = FakeRecognition.instance!;
    act(() => {
      recognition.onresult?.(recognitionResult("abrir visual studio code"));
      vi.advanceTimersByTime(250);
      recognition.onresult?.(recognitionResult("abrir visual studio code"));
      vi.advanceTimersByTime(250);
    });
    expect(onCommand).toHaveBeenCalledTimes(1);

    act(() => {
      vi.advanceTimersByTime(2_001);
      recognition.onresult?.(recognitionResult("abrir visual studio code"));
      vi.advanceTimersByTime(250);
    });
    expect(onCommand).toHaveBeenCalledTimes(2);
  });
});

describe("useVoice — fallback do navegador quando o backend responde 503", () => {
  it("Aurora caem na voz natural feminina do navegador, não na masculina", async () => {
    browserVoices = [
      { name: "Microsoft Antonio Online (Natural)", lang: "pt-BR" },
      { name: "Microsoft Francisca Online (Natural)", lang: "pt-BR" },
    ];

    const { result } = renderHook(() => useVoice());
    act(() => result.current.speak("Bom dia.", { agentId: "aurora" }));

    await waitFor(() => expect(spoken).toHaveLength(1));
    expect((spoken[0] as FakeUtterance & { voice?: { name: string } }).voice?.name).toBe(
      "Microsoft Francisca Online (Natural)"
    );
    expect(result.current.ttsProvider).toBe("browser");
  });

  it("ignora vozes robóticas: sem voz natural, não fala e mantém só o texto", async () => {
    browserVoices = [
      { name: "eSpeak Portuguese", lang: "pt-BR" },
      { name: "Microsoft Daniel Desktop", lang: "pt-BR" },
    ];

    const { result } = renderHook(() => useVoice());
    act(() => result.current.speak("Bom dia.", { agentId: "aurora" }));

    await waitFor(() => expect(result.current.ttsEngine).toBe("unavailable"));
    expect(spoken).toHaveLength(0);
    expect(result.current.lastTtsError).toMatch(/só em texto/);
  });

  it("aceita voz Google como natural", async () => {
    browserVoices = [{ name: "Google português do Brasil", lang: "pt-BR" }];

    const { result } = renderHook(() => useVoice());
    act(() => result.current.speak("Bom dia.", { agentId: "alicerce" }));

    await waitFor(() => expect(spoken).toHaveLength(1));
  });

  it("não fala com voz natural de outro idioma", async () => {
    browserVoices = [{ name: "Microsoft Jenny Online (Natural)", lang: "en-US" }];

    const { result } = renderHook(() => useVoice());
    act(() => result.current.speak("Bom dia.", { agentId: "aurora" }));

    await waitFor(() => expect(result.current.ttsEngine).toBe("unavailable"));
    expect(spoken).toHaveLength(0);
  });
});

describe("useVoice — voz neural do backend", () => {
  it("usa o áudio do edge para qualquer agente e não aciona o navegador", async () => {
    const blob = new Blob(["mp3"], { type: "audio/mpeg" });
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      blob: async () => blob,
      headers: new Headers({ "X-Jarvis-TTS-Voice": "pt-BR-AntonioNeural" }),
    });
    vi.stubGlobal("fetch", fetchMock);
    URL.createObjectURL = vi.fn(() => "blob:fake");
    URL.revokeObjectURL = vi.fn();
    vi.stubGlobal(
      "Audio",
      class {
        onended?: () => void;
        onerror?: () => void;
        pause = vi.fn();
        play() {
          queueMicrotask(() => this.onended?.());
          return Promise.resolve();
        }
      }
    );

    const { result } = renderHook(() => useVoice());
    act(() => result.current.speak("Resumo do Alicerce.", { agentId: "alicerce" }));

    await waitFor(() => expect(result.current.ttsVoice).toBe("pt-BR-AntonioNeural"));
    expect(result.current.ttsProvider).toBe("edge");
    expect(spoken).toHaveLength(0);
    const call = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/tts/synthesize"));
    expect(JSON.parse(call?.[1].body as string).agent_id).toBe("alicerce");
  });

  it("expõe o motor real (kokoro) vindo do cabeçalho X-Jarvis-TTS-Provider", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      blob: async () => new Blob(["mp3"], { type: "audio/mpeg" }),
      headers: new Headers({ "X-Jarvis-TTS-Voice": "pf_dora", "X-Jarvis-TTS-Provider": "kokoro" }),
    });
    vi.stubGlobal("fetch", fetchMock);
    URL.createObjectURL = vi.fn(() => "blob:fake");
    URL.revokeObjectURL = vi.fn();
    vi.stubGlobal(
      "Audio",
      class {
        onended?: () => void;
        onerror?: () => void;
        pause = vi.fn();
        play() {
          queueMicrotask(() => this.onended?.());
          return Promise.resolve();
        }
      }
    );

    const { result } = renderHook(() => useVoice());
    act(() => result.current.speak("Bom dia.", { agentId: "aurora" }));

    await waitFor(() => expect(result.current.ttsVoice).toBe("pf_dora"));
    expect(result.current.ttsProvider).toBe("kokoro");
    expect(spoken).toHaveLength(0);
  });

  function stubInstantAudio() {
    URL.createObjectURL = vi.fn(() => "blob:fake");
    URL.revokeObjectURL = vi.fn();
    vi.stubGlobal(
      "Audio",
      class {
        onended?: () => void;
        onerror?: () => void;
        pause = vi.fn();
        play() {
          queueMicrotask(() => this.onended?.());
          return Promise.resolve();
        }
      }
    );
  }

  function okResponse(voice = "pt-BR-ThalitaMultilingualNeural") {
    return {
      ok: true,
      status: 200,
      blob: async () => new Blob(["mp3"], { type: "audio/mpeg" }),
      headers: new Headers({ "X-Jarvis-TTS-Voice": voice }),
    };
  }

  const TEXT = "Primeira frase do resumo. Segunda frase do resumo. Terceira frase do resumo.";

  it("sintetiza por frase: 1 requisição por frase, em ordem, e nada vai ao navegador", async () => {
    const sent: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        if (String(url).endsWith("/tts/synthesize"))
          sent.push(JSON.parse(init.body as string).text);
        return okResponse();
      })
    );
    stubInstantAudio();

    const { result } = renderHook(() => useVoice());
    act(() => result.current.speak(TEXT, { agentId: "aurora" }));

    await waitFor(() => expect(sent).toHaveLength(3));
    expect(sent).toEqual([
      "Primeira frase do resumo.",
      "Segunda frase do resumo.",
      "Terceira frase do resumo.",
    ]);
    await waitFor(() => expect(result.current.speaking).toBe(false));
    expect(spoken).toHaveLength(0);
    expect(result.current.ttsLatencyMs).not.toBeNull();
  });

  it("começa a tocar a 1ª frase sem esperar a síntese das seguintes", async () => {
    let releaseSecond: () => void = () => undefined;
    const playStarted: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        if (!String(url).endsWith("/tts/synthesize")) return okResponse();
        const text = JSON.parse(init.body as string).text as string;
        if (text.startsWith("Segunda")) await new Promise<void>((r) => (releaseSecond = r));
        return okResponse();
      })
    );
    URL.createObjectURL = vi.fn(() => "blob:fake");
    URL.revokeObjectURL = vi.fn();
    vi.stubGlobal(
      "Audio",
      class {
        onended?: () => void;
        onerror?: () => void;
        pause = vi.fn();
        play() {
          playStarted.push("play");
          queueMicrotask(() => this.onended?.());
          return Promise.resolve();
        }
      }
    );

    const { result } = renderHook(() => useVoice());
    act(() => result.current.speak(TEXT, { agentId: "alicerce" }));

    await waitFor(() => expect(playStarted).toHaveLength(1));
    expect(result.current.ttsLatencyMs).not.toBeNull();
    releaseSecond();
    await waitFor(() => expect(playStarted).toHaveLength(3));
  });

  it("falha numa frase do meio: o restante vai para a voz natural do navegador", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        if (!String(url).endsWith("/tts/synthesize")) return okResponse();
        const text = JSON.parse(init.body as string).text as string;
        if (text.startsWith("Segunda")) {
          return { ok: false, status: 503, json: async () => ({ detail: "edge fora" }) };
        }
        return okResponse();
      })
    );
    stubInstantAudio();

    const { result } = renderHook(() => useVoice());
    act(() => result.current.speak(TEXT, { agentId: "aurora" }));

    await waitFor(() => expect(spoken).toHaveLength(1));
    expect(spoken[0].text).toBe("Segunda frase do resumo. Terceira frase do resumo.");
    expect(result.current.lastTtsError).toBe("edge fora");
  });
});
