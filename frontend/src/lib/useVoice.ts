import { useCallback, useEffect, useRef, useState } from "react";
import { BargeInDetector } from "./bargeIn";
import { authorizedFetch } from "./api";
import {
  DEFAULT_NEURAL_PROVIDER,
  DEFAULT_NEURAL_VOICE,
  createChunkPipeline,
  fetchNeuralChunk,
  type NeuralChunk,
} from "./neuralSpeech";
import { splitSpeechChunks } from "./speechChunks";
import { getVoiceControls, useVoiceControls } from "./voiceControls";
import { AURORA_BROWSER_VOICE_PROFILE, naturalPortugueseVoices } from "./voiceIdentity";
import { normalizeVoiceInput, type VoiceEntity } from "./voiceGlossary";
import {
  INTERACTION_TIMEOUTS_MS,
  completeInteraction,
  ensureInteraction,
  failInteraction,
  recordInteractionEvent,
  updateInteraction,
} from "./interactionDiagnostics";

// Hook de voz: STT (reconhecimento) + TTS (síntese) via Web Speech API.
// Ver docs/specs/08-voice.md.

export interface VoiceApi {
  supported: boolean;
  listening: boolean;
  recognitionEngine: "checking" | "local" | "browser" | "unavailable";
  recognitionState: "idle" | "listening" | "recovering" | "denied" | "unavailable";
  lastRecognitionError: string | null;
  speaking: boolean;
  speakingAgentId: string | null;
  speakingLabel: string | null;
  ttsEngine: "idle" | "neural" | "browser" | "unavailable";
  lastTtsError: string | null;
  ttsProvider: "kokoro" | "edge" | "browser" | null;
  ttsVoice: string | null;
  ttsLanguage: string;
  ttsFallbackReason: string | null;
  ttsLatencyMs: number | null;
  transcript: string;
  normalizedTranscript: string;
  transcriptEntities: VoiceEntity[];
  sttLanguage: string;
  audioLevels: number[];
  startListening: () => void;
  stopListening: () => void;
  clearTranscript: () => void;
  speak: (text: string, options?: SpeakOptions) => void;
  cancelSpeech: () => void;
}

interface VoiceOptions {
  autoCommit?: boolean;
}

const SILENCE_COMMIT_MS = 850;
const COMMAND_DEDUPE_MS = 2_000;
const MAX_RECOGNITION_RETRIES = 3;
const RECOGNITION_RETRY_BASE_MS = 500;
// Motor real (kokoro ou edge) só é conhecido quando o backend responde (cabeçalho X-Jarvis-TTS-Provider).
const NEURAL_PROVIDER = "backend";
const NEURAL_ENGINE = "neural";
const NEURAL_CLIENT_TIMEOUT_MS = INTERACTION_TIMEOUTS_MS.tts;
const NO_NATURAL_VOICE_MESSAGE =
  "Voz do servidor indisponível e o navegador não tem voz natural; resposta só em texto.";
const LOCAL_STT_MAX_SEGMENT_MS = 8_000;
const LOCAL_STT_MIN_SEGMENT_MS = 650;
const LOCAL_STT_SILENCE_MS = 850;
const LOCAL_STT_VAD_POLL_MS = 100;
const LOCAL_STT_SPEECH_THRESHOLD = 0.12;
const LOCAL_STT_MIN_SPEECH_FRAMES = 2;
const LOCAL_STT_NOISE_MARGIN = 0.04;
const AUDIO_METER_BARS = 14;
const AUDIO_METER_FLOOR = 0.08;
const IDLE_AUDIO_LEVELS = Array.from({ length: AUDIO_METER_BARS }, () => AUDIO_METER_FLOOR);

const VOICE_FILLERS = new Set(["um", "hum", "humm", "hmm", "ahn", "ah", "ha", "han", "e", "eh"]);

/** Descarta hesitações isoladas que não constituem um comando. */
export function isFillerOnlyTranscript(text: string) {
  const tokens =
    text
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .match(/[a-z]+/g) ?? [];
  return tokens.length > 0 && tokens.every((token) => VOICE_FILLERS.has(token));
}

const FATAL_RECOGNITION_ERRORS = new Set(["not-allowed", "service-not-allowed", "audio-capture"]);

function recognitionErrorMessage(error: string) {
  const messages: Record<string, string> = {
    "not-allowed": "Acesso ao microfone negado. Libere a permissão no navegador e tente novamente.",
    "service-not-allowed": "O navegador bloqueou o serviço de reconhecimento de voz.",
    "audio-capture": "Nenhum microfone disponível para reconhecimento de voz.",
    network: "Falha de rede no reconhecimento de voz. Tentando recuperar.",
    "no-speech": "Nenhuma fala detectada. A escuta será retomada.",
    aborted: "O reconhecimento de voz foi interrompido.",
  };
  return messages[error] ?? `Falha no reconhecimento de voz (${error || "desconhecida"}).`;
}

async function getMicrophoneStream() {
  const request = navigator.mediaDevices.getUserMedia({
    audio: {
      channelCount: 1,
      sampleRate: 16_000,
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  });
  let timer = 0;
  try {
    return await Promise.race([
      request,
      new Promise<never>((_resolve, reject) => {
        timer = window.setTimeout(
          () => reject(new Error("O microfone não ficou pronto em 5 segundos.")),
          INTERACTION_TIMEOUTS_MS.microphone
        );
      }),
    ]);
  } catch (error) {
    // getUserMedia não aceita AbortSignal. Se concluir após o timeout, encerra
    // imediatamente as trilhas para não deixar o microfone preso.
    void request
      .then((stream) => stream.getTracks().forEach((track) => track.stop()))
      .catch(() => undefined);
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}

interface SpeakOptions {
  agentId?: string;
  label?: string;
  /**
   * Arma o microfone somente quando toda a fila de fala terminar.
   * Usado na saudação inicial para impedir que o STT capture a assinatura
   * sonora ou a própria voz do assistente.
   */
  listenAfter?: boolean;
}

interface SpeechItem extends SpeakOptions {
  text: string;
}

const AGENT_VOICE_PROFILE: Record<
  string,
  { rate: number; pitch: number; volume?: number; voiceOffset?: number }
> = {
  aurora: { ...AURORA_BROWSER_VOICE_PROFILE, voiceOffset: 0 },
  "bussola": { rate: 0.86, pitch: 0.72, voiceOffset: 0 },
  "atlas": { rate: 0.9, pitch: 0.84, voiceOffset: 0 },
  "pilar": { rate: 0.96, pitch: 0.92, voiceOffset: 0 },
  crivo: { rate: 0.82, pitch: 0.64, voiceOffset: 0 },
  "farol": { rate: 0.95, pitch: 1.1, voiceOffset: 0 },
  "eco": { rate: 1, pitch: 0.94, voiceOffset: 0 },
  cume: { rate: 0.94, pitch: 0.9, voiceOffset: 0 },
  alicerce: { rate: 0.84, pitch: 0.76, voiceOffset: 0 },
  "sentinela": { rate: 0.88, pitch: 0.78, voiceOffset: 0 },
  "vigia": { rate: 0.86, pitch: 0.84, voiceOffset: 0 },
  acervo: { rate: 0.9, pitch: 0.9, voiceOffset: 0 },
  lume: { rate: 1, pitch: 1.1, voiceOffset: 0 },
  sonda: { rate: 1, pitch: 0.9, voiceOffset: 0 },
  orbita: { rate: 0.96, pitch: 0.92, voiceOffset: 0 },
  "engrenagem": { rate: 1.02, pitch: 0.94, voiceOffset: 0 },
};

// Agentes com voz feminina. Todos falam pelo /tts/synthesize (Kokoro local, edge-tts de reserva); quando o
// backend devolve 503, o navegador só fala se houver voz natural, preferindo feminina aqui.
const FEMALE_BROWSER_VOICE_AGENTS = new Set(["farol", "lume", "aurora"]);

function getRecognition(): SpeechRecognition | null {
  const Ctor = window.SpeechRecognition ?? window.webkitSpeechRecognition;
  if (!Ctor) return null;
  const rec = new Ctor();
  rec.lang = "pt-BR";
  rec.continuous = true;
  rec.interimResults = true;
  rec.maxAlternatives = 1;
  return rec;
}

export function useVoice(onCommand?: (text: string) => void, options: VoiceOptions = {}): VoiceApi {
  const autoCommit = options.autoCommit ?? true;
  const recognitionSupported =
    typeof window !== "undefined" && !!(window.SpeechRecognition ?? window.webkitSpeechRecognition);
  const synthSupported = typeof window !== "undefined" && "speechSynthesis" in window;

  const [listening, setListening] = useState(false);
  const [localSttAvailable, setLocalSttAvailable] = useState(false);
  const [localSttChecked, setLocalSttChecked] = useState(false);
  const [recognitionEngine, setRecognitionEngine] =
    useState<VoiceApi["recognitionEngine"]>("checking");
  const [recognitionState, setRecognitionState] = useState<VoiceApi["recognitionState"]>(
    recognitionSupported ? "idle" : "unavailable"
  );
  const [lastRecognitionError, setLastRecognitionError] = useState<string | null>(null);
  const [speaking, setSpeaking] = useState(false);
  const [speakingAgentId, setSpeakingAgentId] = useState<string | null>(null);
  const [speakingLabel, setSpeakingLabel] = useState<string | null>(null);
  const [ttsEngine, setTtsEngine] = useState<VoiceApi["ttsEngine"]>("idle");
  const [lastTtsError, setLastTtsError] = useState<string | null>(null);
  const [ttsProvider, setTtsProvider] = useState<VoiceApi["ttsProvider"]>(null);
  const [ttsVoice, setTtsVoice] = useState<string | null>(null);
  const [ttsLanguage, setTtsLanguage] = useState("pt-BR");
  const [ttsFallbackReason, setTtsFallbackReason] = useState<string | null>(null);
  const [ttsLatencyMs, setTtsLatencyMs] = useState<number | null>(null);
  const [transcript, setTranscript] = useState("");
  const [normalizedTranscript, setNormalizedTranscript] = useState("");
  const [transcriptEntities, setTranscriptEntities] = useState<VoiceEntity[]>([]);
  const [sttLanguage, setSttLanguage] = useState("pt-BR");
  const [audioLevels, setAudioLevels] = useState<number[]>(IDLE_AUDIO_LEVELS);
  const recRef = useRef<SpeechRecognition | null>(null);
  const queueRef = useRef<SpeechItem[]>([]);
  const ptVoicesRef = useRef<SpeechSynthesisVoice[]>([]);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);
  const neuralAbortRef = useRef<AbortController | null>(null);
  const onCommandRef = useRef(onCommand);
  const pendingCommandRef = useRef("");
  const lastCommandRef = useRef<{ text: string; at: number } | null>(null);
  const silenceTimerRef = useRef<number | null>(null);
  const recognitionRestartTimerRef = useRef<number | null>(null);
  const recognitionRetryRef = useRef(0);
  const recognitionRestartDelayRef = useRef(250);
  const listeningRef = useRef(false);
  const speechPausedListeningRef = useRef(false);
  const pausedRecognitionEngineRef = useRef<"local" | "browser" | null>(null);
  const localRecorderRef = useRef<MediaRecorder | null>(null);
  const localStreamRef = useRef<MediaStream | null>(null);
  const localSegmentTimerRef = useRef<number | null>(null);
  const localVadTimerRef = useRef<number | null>(null);
  const discardLocalSegmentRef = useRef(false);
  const localWantListeningRef = useRef(false);
  const localUploadQueueRef = useRef<Promise<void>>(Promise.resolve());
  const audioContextRef = useRef<AudioContext | null>(null);
  const audioAnalyserRef = useRef<AnalyserNode | null>(null);
  const audioSourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const audioMeterStreamRef = useRef<MediaStream | null>(null);
  const audioMeterOwnsStreamRef = useRef(false);
  const audioMeterFrameRef = useRef<number | null>(null);
  const audioSignalLevelRef = useRef(AUDIO_METER_FLOOR);
  // Barge-in: o loop de análise roda em requestAnimationFrame e não enxerga o
  // estado do React, então o "está falando" e a ação vivem em refs.
  const speakingRef = useRef(false);
  const bargeInDetectorRef = useRef(new BargeInDetector());
  const bargeInActionRef = useRef<(() => void) | null>(null);
  const browserMeterPendingRef = useRef(false);
  // Garante UMA drenagem da fila por vez (sem sobreposição de áudio) e
  // invalida continuações pendentes após cancelamento.
  const drainingRef = useRef(false);
  const generationRef = useRef(0);
  const listenWhenQueueDrainsRef = useRef(false);

  useEffect(() => {
    onCommandRef.current = onCommand;
  }, [onCommand]);

  useEffect(() => {
    listeningRef.current = listening;
  }, [listening]);

  useEffect(() => {
    let cancelled = false;
    void authorizedFetch("/stt/status")
      .then(async (response) => {
        if (!response.ok) return false;
        const body = (await response.json()) as { available?: boolean };
        return Boolean(body.available);
      })
      .catch(() => false)
      .then((available) => {
        if (cancelled) return;
        const mediaAvailable =
          typeof MediaRecorder !== "undefined" && Boolean(navigator.mediaDevices?.getUserMedia);
        const local = available && mediaAvailable;
        setLocalSttAvailable(local);
        setLocalSttChecked(true);
        setRecognitionEngine(local ? "local" : recognitionSupported ? "browser" : "unavailable");
        if (!local && !recognitionSupported) setRecognitionState("unavailable");
      });
    return () => {
      cancelled = true;
    };
  }, [recognitionSupported]);

  // Seleciona só vozes pt naturais (Natural/Neural/Online/Google); nunca voz robótica.
  useEffect(() => {
    if (!synthSupported) return;
    const pick = () => {
      const voices = window.speechSynthesis.getVoices();
      ptVoicesRef.current = naturalPortugueseVoices(voices);
    };
    pick();
    window.speechSynthesis.onvoiceschanged = pick;
    return () => {
      if (window.speechSynthesis.onvoiceschanged === pick) {
        window.speechSynthesis.onvoiceschanged = null;
      }
    };
  }, [synthSupported]);

  const commitPendingCommand = useCallback(() => {
    const text = pendingCommandRef.current.trim();
    pendingCommandRef.current = "";
    if (!text) return;
    const now = Date.now();
    const last = lastCommandRef.current;
    if (last?.text === text && now - last.at <= COMMAND_DEDUPE_MS) return;
    lastCommandRef.current = { text, at: now };
    onCommandRef.current?.(text);
  }, []);

  const scheduleCommandCommit = useCallback(
    (delay = SILENCE_COMMIT_MS) => {
      if (silenceTimerRef.current) window.clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = window.setTimeout(commitPendingCommand, delay);
    },
    [commitPendingCommand]
  );

  const handleLocalTranscript = useCallback(
    (heard: string, language = "pt") => {
      const interpreted = normalizeVoiceInput(heard);
      if (!interpreted.original) return;
      if (isFillerOnlyTranscript(interpreted.original)) {
        pendingCommandRef.current = "";
        setTranscript("");
        setNormalizedTranscript("");
        setTranscriptEntities([]);
        if (silenceTimerRef.current) {
          window.clearTimeout(silenceTimerRef.current);
          silenceTimerRef.current = null;
        }
        recordInteractionEvent("transcription_rejected", "listening", {
          engine: "faster-whisper",
          reason: "filler-only",
        });
        return;
      }
      setLastRecognitionError(null);
      setTranscript(interpreted.original);
      setNormalizedTranscript(interpreted.normalized);
      setTranscriptEntities(interpreted.entities);
      setSttLanguage(language || "pt");
      updateInteraction({
        original_transcript: interpreted.original,
        normalized_transcript: interpreted.normalized,
        entities: interpreted.entities,
      });
      recordInteractionEvent("normalization_completed", "routing", {
        entities: interpreted.entities.length,
        language: language || "pt",
      });
      pendingCommandRef.current = interpreted.original;
      if (autoCommit) scheduleCommandCommit(250);
    },
    [autoCommit, scheduleCommandCommit]
  );

  const uploadLocalSegment = useCallback(
    (blob: Blob) => {
      if (!blob.size) return;
      ensureInteraction("voice");
      recordInteractionEvent("audio_blob_ready", "transcribing", { bytes: blob.size });
      localUploadQueueRef.current = localUploadQueueRef.current
        .catch(() => undefined)
        .then(async () => {
          const controller = new AbortController();
          const timeout = window.setTimeout(
            () => controller.abort(),
            INTERACTION_TIMEOUTS_MS.transcription
          );
          recordInteractionEvent("transcription_request_started", "transcribing", {
            engine: "faster-whisper",
          });
          let response: Response;
          try {
            response = await authorizedFetch("/stt/transcribe", {
              method: "POST",
              headers: { "Content-Type": blob.type || "audio/webm" },
              body: blob,
              signal: controller.signal,
            });
          } finally {
            window.clearTimeout(timeout);
          }
          if (!response.ok) {
            const detail = await response.json().catch(() => ({}));
            throw new Error(detail.detail ?? `STT local indisponível (${response.status}).`);
          }
          const body = (await response.json()) as { text?: string; language?: string };
          recordInteractionEvent("transcription_first_result", "transcribing", {
            engine: "faster-whisper",
          });
          recordInteractionEvent("transcription_completed", "routing", {
            engine: "faster-whisper",
            language: body.language ?? "pt",
          });
          handleLocalTranscript(body.text ?? "", body.language ?? "pt");
        })
        .catch((error) => {
          const message =
            error instanceof DOMException && error.name === "AbortError"
              ? "O STT local excedeu 15 segundos. Tente novamente."
              : error instanceof Error
                ? error.message
                : "Falha no STT local.";
          setLastRecognitionError(message);
          failInteraction(message, { stage: "transcription" });
        });
    },
    [handleLocalTranscript]
  );

  const stopAudioMeter = useCallback(() => {
    if (audioMeterFrameRef.current !== null) {
      window.cancelAnimationFrame(audioMeterFrameRef.current);
      audioMeterFrameRef.current = null;
    }
    audioSourceRef.current?.disconnect();
    audioSourceRef.current = null;
    audioAnalyserRef.current?.disconnect();
    audioAnalyserRef.current = null;
    if (audioMeterOwnsStreamRef.current) {
      audioMeterStreamRef.current?.getTracks().forEach((track) => track.stop());
    }
    audioMeterStreamRef.current = null;
    audioMeterOwnsStreamRef.current = false;
    const context = audioContextRef.current;
    audioContextRef.current = null;
    if (context && context.state !== "closed") void context.close().catch(() => undefined);
    audioSignalLevelRef.current = AUDIO_METER_FLOOR;
    setAudioLevels(IDLE_AUDIO_LEVELS);
  }, []);

  const startAudioMeter = useCallback(
    (stream: MediaStream, ownsStream: boolean) => {
      const AudioContextClass =
        window.AudioContext ??
        (window as typeof window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!AudioContextClass || typeof window.requestAnimationFrame !== "function") return;
      stopAudioMeter();
      const context = new AudioContextClass();
      const analyser = context.createAnalyser();
      analyser.fftSize = 256;
      analyser.smoothingTimeConstant = 0.78;
      const source = context.createMediaStreamSource(stream);
      source.connect(analyser);
      audioContextRef.current = context;
      audioAnalyserRef.current = analyser;
      audioSourceRef.current = source;
      audioMeterStreamRef.current = stream;
      audioMeterOwnsStreamRef.current = ownsStream;
      void context.resume().catch(() => undefined);

      const frequencies = new Uint8Array(analyser.frequencyBinCount);
      let lastPaint = 0;
      const sample = (timestamp: number) => {
        if (audioAnalyserRef.current !== analyser) return;
        analyser.getByteFrequencyData(frequencies);
        if (timestamp - lastPaint >= 45) {
          lastPaint = timestamp;
          const usableBins = Math.min(72, frequencies.length);
          const next = Array.from({ length: AUDIO_METER_BARS }, (_, index) => {
            const start = Math.floor((index / AUDIO_METER_BARS) ** 1.45 * usableBins);
            const end = Math.max(
              start + 1,
              Math.floor(((index + 1) / AUDIO_METER_BARS) ** 1.45 * usableBins)
            );
            let total = 0;
            for (let bin = start; bin < Math.min(end, usableBins); bin += 1)
              total += frequencies[bin];
            const average = total / Math.max(1, Math.min(end, usableBins) - start);
            return Math.min(1, Math.max(AUDIO_METER_FLOOR, average / 170));
          });
          audioSignalLevelRef.current = Math.max(...next);
          // Falou por cima do Aurora? Corta a fala e passa a ouvir.
          if (speakingRef.current && bargeInDetectorRef.current.feed(audioSignalLevelRef.current)) {
            bargeInActionRef.current?.();
          }
          setAudioLevels(next);
        }
        audioMeterFrameRef.current = window.requestAnimationFrame(sample);
      };
      audioMeterFrameRef.current = window.requestAnimationFrame(sample);
    },
    [stopAudioMeter]
  );

  const startBrowserAudioMeter = useCallback(async () => {
    if (
      !navigator.mediaDevices?.getUserMedia ||
      browserMeterPendingRef.current ||
      audioMeterStreamRef.current
    )
      return;
    browserMeterPendingRef.current = true;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      if (!recRef.current || speechPausedListeningRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      startAudioMeter(stream, true);
    } catch {
      // O reconhecimento mantém seu próprio tratamento de permissão. O medidor
      // visual é progressivo e não pode derrubar o STT quando indisponível.
    } finally {
      browserMeterPendingRef.current = false;
    }
  }, [startAudioMeter]);

  const stopLocalCapture = useCallback(() => {
    localWantListeningRef.current = false;
    if (localSegmentTimerRef.current) {
      window.clearTimeout(localSegmentTimerRef.current);
      localSegmentTimerRef.current = null;
    }
    if (localVadTimerRef.current) {
      window.clearInterval(localVadTimerRef.current);
      localVadTimerRef.current = null;
    }
    const recorder = localRecorderRef.current;
    localRecorderRef.current = null;
    if (recorder && recorder.state !== "inactive") {
      discardLocalSegmentRef.current = true;
      try {
        recorder.stop();
      } catch {
        /* já encerrado */
      }
    }
    stopAudioMeter();
    localStreamRef.current?.getTracks().forEach((track) => track.stop());
    localStreamRef.current = null;
  }, [stopAudioMeter]);

  const startLocalListening = useCallback(async () => {
    if (!localSttAvailable || localWantListeningRef.current) return false;
    localWantListeningRef.current = true;
    setLastRecognitionError(null);
    setRecognitionState("recovering");
    setRecognitionEngine("local");
    try {
      const stream = await getMicrophoneStream();
      if (!localWantListeningRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return true;
      }
      localStreamRef.current = stream;
      startAudioMeter(stream, false);
      recordInteractionEvent("microphone_ready", "armed", { engine: "local" });

      const recordSegment = () => {
        if (!localWantListeningRef.current || !localStreamRef.current) return;
        discardLocalSegmentRef.current = false;
        const preferred = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus"].find(
          (type) => MediaRecorder.isTypeSupported(type)
        );
        const recorder = preferred
          ? new MediaRecorder(localStreamRef.current, { mimeType: preferred })
          : new MediaRecorder(localStreamRef.current);
        const chunks: BlobPart[] = [];
        const startedAt = performance.now();
        let speechDetected = false;
        let consecutiveSpeechFrames = 0;
        let noiseFloor = AUDIO_METER_FLOOR;
        let lastSpeechAt = startedAt;
        localRecorderRef.current = recorder;
        recorder.ondataavailable = (event) => {
          if (event.data.size) chunks.push(event.data);
        };
        recorder.onerror = () => {
          setLastRecognitionError("Falha na captura de áudio local.");
          stopLocalCapture();
          setListening(false);
          setRecognitionState("unavailable");
        };
        recorder.onstop = () => {
          if (localSegmentTimerRef.current) {
            window.clearTimeout(localSegmentTimerRef.current);
            localSegmentTimerRef.current = null;
          }
          if (localVadTimerRef.current) {
            window.clearInterval(localVadTimerRef.current);
            localVadTimerRef.current = null;
          }
          recordInteractionEvent("recording_stopped", "transcribing", { engine: "local" });
          if (localRecorderRef.current === recorder) localRecorderRef.current = null;
          const discard = discardLocalSegmentRef.current;
          discardLocalSegmentRef.current = false;
          const hasSpeech = speechDetected || !audioAnalyserRef.current;
          if (!discard && hasSpeech && chunks.length) {
            uploadLocalSegment(new Blob(chunks, { type: recorder.mimeType || "audio/webm" }));
          }
          if (localWantListeningRef.current) recordSegment();
        };
        recorder.start();
        recordInteractionEvent("recording_started", "listening", { engine: "local" });
        localSegmentTimerRef.current = window.setTimeout(() => {
          localSegmentTimerRef.current = null;
          if (recorder.state !== "inactive") recorder.stop();
        }, LOCAL_STT_MAX_SEGMENT_MS);
        localVadTimerRef.current = window.setInterval(() => {
          if (recorder.state === "inactive") return;
          const now = performance.now();
          const signalLevel = audioSignalLevelRef.current;
          const adaptiveThreshold = Math.min(
            0.28,
            Math.max(LOCAL_STT_SPEECH_THRESHOLD, noiseFloor + LOCAL_STT_NOISE_MARGIN)
          );
          if (signalLevel >= adaptiveThreshold) {
            consecutiveSpeechFrames += 1;
            if (consecutiveSpeechFrames >= LOCAL_STT_MIN_SPEECH_FRAMES) {
              speechDetected = true;
              lastSpeechAt = now;
            }
            return;
          }
          consecutiveSpeechFrames = 0;
          if (!speechDetected) noiseFloor = noiseFloor * 0.9 + signalLevel * 0.1;
          if (
            speechDetected &&
            now - startedAt >= LOCAL_STT_MIN_SEGMENT_MS &&
            now - lastSpeechAt >= LOCAL_STT_SILENCE_MS
          ) {
            recorder.stop();
          }
        }, LOCAL_STT_VAD_POLL_MS);
      };

      recordSegment();
      setListening(true);
      setRecognitionState("listening");
      return true;
    } catch (error) {
      localWantListeningRef.current = false;
      const denied = error instanceof DOMException && error.name === "NotAllowedError";
      setListening(false);
      setRecognitionState(denied ? "denied" : "unavailable");
      setLastRecognitionError(
        denied
          ? "Acesso ao microfone negado. Libere a permissão e tente novamente."
          : "Não foi possível iniciar o STT local; usando o reconhecimento do navegador."
      );
      failInteraction(
        denied
          ? "Acesso ao microfone negado."
          : error instanceof Error
            ? error.message
            : "Não foi possível iniciar o STT local.",
        { stage: "microphone" }
      );
      return false;
    }
  }, [localSttAvailable, startAudioMeter, stopLocalCapture, uploadLocalSegment]);

  const startBrowserListening = useCallback(() => {
    if (!recognitionSupported || recRef.current) return;
    const rec = getRecognition();
    if (!rec) return;
    recRef.current = rec;
    recognitionRetryRef.current = 0;
    recognitionRestartDelayRef.current = 250;
    setLastRecognitionError(null);
    setRecognitionState("recovering");

    const stopAfterFailure = (state: "denied" | "unavailable", message: string) => {
      if (recognitionRestartTimerRef.current) {
        window.clearTimeout(recognitionRestartTimerRef.current);
        recognitionRestartTimerRef.current = null;
      }
      if (recRef.current === rec) recRef.current = null;
      setListening(false);
      setRecognitionState(state);
      setLastRecognitionError(message);
    };

    const scheduleRestart = () => {
      if (
        recRef.current !== rec ||
        speechPausedListeningRef.current ||
        recognitionRestartTimerRef.current
      ) {
        return;
      }
      recognitionRestartTimerRef.current = window.setTimeout(() => {
        recognitionRestartTimerRef.current = null;
        if (recRef.current !== rec || speechPausedListeningRef.current) return;
        try {
          rec.start();
        } catch {
          recognitionRetryRef.current += 1;
          if (recognitionRetryRef.current > MAX_RECOGNITION_RETRIES) {
            stopAfterFailure(
              "unavailable",
              "Não foi possível reiniciar o reconhecimento de voz após várias tentativas."
            );
            return;
          }
          setRecognitionState("recovering");
          recognitionRestartDelayRef.current = Math.min(
            RECOGNITION_RETRY_BASE_MS * 2 ** (recognitionRetryRef.current - 1),
            4_000
          );
          scheduleRestart();
        }
      }, recognitionRestartDelayRef.current);
    };

    rec.onresult = (ev: SpeechRecognitionEvent) => {
      let finalText = "";
      let interim = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        const r = ev.results[i];
        if (r.isFinal) finalText += r[0].transcript;
        else interim += r[0].transcript;
      }
      const heard = (finalText || interim).trim();
      if (!heard) return;
      if (isFillerOnlyTranscript(heard)) {
        pendingCommandRef.current = "";
        setTranscript("");
        setNormalizedTranscript("");
        setTranscriptEntities([]);
        if (silenceTimerRef.current) {
          window.clearTimeout(silenceTimerRef.current);
          silenceTimerRef.current = null;
        }
        recordInteractionEvent("transcription_rejected", "listening", {
          engine: "browser",
          reason: "filler-only",
        });
        return;
      }
      const interpreted = normalizeVoiceInput(heard);
      recognitionRetryRef.current = 0;
      recognitionRestartDelayRef.current = 250;
      setLastRecognitionError(null);
      setTranscript(interpreted.original);
      setNormalizedTranscript(interpreted.normalized);
      setTranscriptEntities(interpreted.entities);
      setSttLanguage("pt-BR");
      updateInteraction({
        original_transcript: interpreted.original,
        normalized_transcript: interpreted.normalized,
        entities: interpreted.entities,
      });
      recordInteractionEvent("transcription_first_result", "transcribing", { engine: "browser" });
      if (finalText.trim()) {
        recordInteractionEvent("transcription_completed", "routing", {
          engine: "browser",
          language: "pt-BR",
        });
        recordInteractionEvent("normalization_completed", "routing", {
          entities: interpreted.entities.length,
        });
      }
      pendingCommandRef.current = interpreted.original;
      if (autoCommit) {
        scheduleCommandCommit(finalText.trim() ? 250 : SILENCE_COMMIT_MS);
      }
    };
    rec.onerror = (event: SpeechRecognitionErrorEvent) => {
      stopAudioMeter();
      const error = event.error || "unknown";
      const message = recognitionErrorMessage(error);
      setListening(false);
      if (FATAL_RECOGNITION_ERRORS.has(error)) {
        stopAfterFailure(error === "not-allowed" ? "denied" : "unavailable", message);
        return;
      }
      if (error === "aborted" && speechPausedListeningRef.current) return;
      recognitionRetryRef.current += 1;
      if (recognitionRetryRef.current > MAX_RECOGNITION_RETRIES) {
        stopAfterFailure(
          "unavailable",
          "O reconhecimento de voz falhou repetidamente e foi interrompido. Tente ativá-lo novamente."
        );
        return;
      }
      recognitionRestartDelayRef.current = Math.min(
        RECOGNITION_RETRY_BASE_MS * 2 ** (recognitionRetryRef.current - 1),
        4_000
      );
      setRecognitionState("recovering");
      setLastRecognitionError(message);
      failInteraction(message, { stage: "transcription", engine: "browser" });
    };
    rec.onend = () => {
      stopAudioMeter();
      if (speechPausedListeningRef.current) return;
      setListening(false);
      scheduleRestart();
    };
    rec.onstart = () => {
      setListening(true);
      setRecognitionState("listening");
      recordInteractionEvent("microphone_ready", "armed", { engine: "browser" });
      recordInteractionEvent("recording_started", "listening", { engine: "browser" });
      void startBrowserAudioMeter();
    };
    try {
      rec.start();
      setRecognitionEngine("browser");
    } catch {
      stopAfterFailure("unavailable", "Não foi possível iniciar o reconhecimento de voz.");
    }
  }, [
    autoCommit,
    recognitionSupported,
    scheduleCommandCommit,
    startBrowserAudioMeter,
    stopAudioMeter,
  ]);

  const clearTranscript = useCallback(() => {
    pendingCommandRef.current = "";
    setTranscript("");
    setNormalizedTranscript("");
    setTranscriptEntities([]);
    if (silenceTimerRef.current) {
      window.clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = null;
    }
  }, []);

  const stopBrowserListening = useCallback(() => {
    if (recognitionRestartTimerRef.current) {
      window.clearTimeout(recognitionRestartTimerRef.current);
      recognitionRestartTimerRef.current = null;
    }
    const rec = recRef.current;
    recRef.current = null;
    speechPausedListeningRef.current = false;
    stopAudioMeter();
    setListening(false);
    setRecognitionState(recognitionSupported ? "idle" : "unavailable");
    if (rec) {
      rec.onend = null;
      try {
        rec.stop();
      } catch {
        /* já encerrado */
      }
    }
  }, [recognitionSupported, stopAudioMeter]);

  const startListening = useCallback(() => {
    if (getVoiceControls().micMuted) return; // microfone mudo: nenhuma captura
    ensureInteraction("voice");
    recordInteractionEvent("voice_activation_started", "armed", {
      preferred_engine: localSttAvailable ? "local" : "browser",
    });
    if (localSttAvailable) {
      void startLocalListening().then((started) => {
        if (!started && recognitionSupported) startBrowserListening();
      });
      return;
    }
    startBrowserListening();
  }, [localSttAvailable, recognitionSupported, startBrowserListening, startLocalListening]);

  const stopListening = useCallback(() => {
    if (listeningRef.current) {
      recordInteractionEvent("recording_stopped", "idle", { reason: "user" });
    }
    speechPausedListeningRef.current = false;
    pausedRecognitionEngineRef.current = null;
    stopLocalCapture();
    stopBrowserListening();
    setRecognitionEngine(
      localSttAvailable ? "local" : recognitionSupported ? "browser" : "unavailable"
    );
  }, [localSttAvailable, recognitionSupported, stopBrowserListening, stopLocalCapture]);

  const resumeListeningAfterSpeech = useCallback(() => {
    if (speechPausedListeningRef.current && pausedRecognitionEngineRef.current === "local") {
      speechPausedListeningRef.current = false;
      pausedRecognitionEngineRef.current = null;
      void startLocalListening();
      return true;
    }
    if (speechPausedListeningRef.current && recRef.current) {
      speechPausedListeningRef.current = false;
      pausedRecognitionEngineRef.current = null;
      setRecognitionState("recovering");
      try {
        recRef.current.start();
        return true;
      } catch {
        setRecognitionState("unavailable");
        setLastRecognitionError("Não foi possível retomar o reconhecimento após a fala.");
        return false;
      }
    }
    return false;
  }, [startLocalListening]);

  const pauseListeningForSpeech = useCallback(() => {
    clearTranscript();
    if (recognitionEngine === "local" && listeningRef.current) {
      speechPausedListeningRef.current = true;
      pausedRecognitionEngineRef.current = "local";
      stopLocalCapture();
      setListening(false);
      return;
    }
    if (recRef.current && listeningRef.current) {
      speechPausedListeningRef.current = true;
      pausedRecognitionEngineRef.current = "browser";
      setListening(false);
      stopAudioMeter();
      try {
        recRef.current.stop();
      } catch {
        /* noop */
      }
    }
  }, [clearTranscript, recognitionEngine, stopAudioMeter, stopLocalCapture]);

  const clearAudio = useCallback(() => {
    audioRef.current?.pause();
    audioRef.current = null;
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
    }
  }, []);

  const playNeuralBlob = useCallback(
    async (chunk: NeuralChunk, onStarted: () => void) => {
      const url = URL.createObjectURL(chunk.blob);
      audioUrlRef.current = url;
      const audio = new Audio(url);
      audioRef.current = audio;
      try {
        await new Promise<void>((resolve, reject) => {
          audio.onended = () => resolve();
          audio.onerror = () => reject(new Error("Falha ao tocar áudio da voz do servidor."));
          audio.play().then(onStarted).catch(reject);
        });
      } finally {
        clearAudio();
      }
    },
    [clearAudio]
  );

  // Fala em frases: a 1ª é sintetizada logo e as próximas são pré-buscadas enquanto toca.
  // Devolve o texto que ficou sem áudio neural (null = tudo falado) para o fallback do navegador.
  const playWithNeuralVoice = useCallback(
    async (item: SpeechItem): Promise<string | null> => {
      const chunks = splitSpeechChunks(item.text);
      if (!chunks.length) return null;
      const agentId = item.agentId ?? "aurora";
      const controller = new AbortController();
      neuralAbortRef.current = controller;
      const startedAt = performance.now();
      recordInteractionEvent("tts_request_started", "synthesizing", {
        provider: NEURAL_PROVIDER,
        chunks: chunks.length,
      });
      setTtsEngine(NEURAL_ENGINE);
      setTtsProvider(null);
      setTtsLanguage("pt-BR");
      setTtsFallbackReason(null);
      let timedOut = false;
      const pipeline = createChunkPipeline(chunks.length, (index) => {
        const timer = window.setTimeout(() => {
          timedOut = true;
          controller.abort();
        }, NEURAL_CLIENT_TIMEOUT_MS);
        return fetchNeuralChunk(chunks[index], agentId, controller.signal).finally(() =>
          window.clearTimeout(timer)
        );
      });
      let spoken = 0;
      let lastVoice = DEFAULT_NEURAL_VOICE;
      let lastProvider = DEFAULT_NEURAL_PROVIDER;
      try {
        for (; spoken < chunks.length; spoken += 1) {
          const chunk = await pipeline.get(spoken);
          lastVoice = chunk.voice;
          lastProvider = chunk.provider;
          setTtsVoice(chunk.voice);
          setTtsProvider(chunk.provider as VoiceApi["ttsProvider"]);
          recordInteractionEvent("first_audio_chunk_received", "synthesizing", {
            provider: chunk.provider,
            voice: chunk.voice,
            bytes: chunk.blob.size,
          });
          await playNeuralBlob(chunk, () => {
            if (spoken === 0) setTtsLatencyMs(Math.round(performance.now() - startedAt));
            recordInteractionEvent("audio_playback_started", "speaking", {
              provider: chunk.provider,
              voice: chunk.voice,
            });
          });
        }
        setTtsEngine(NEURAL_ENGINE);
        setLastTtsError(null);
        completeInteraction({ provider: lastProvider, voice: lastVoice });
        return null;
      } catch (error) {
        controller.abort();
        const aborted = error instanceof DOMException && error.name === "AbortError";
        if (aborted && !timedOut) return chunks.slice(spoken).join(" "); // cancelado pelo usuário
        const reason = timedOut
          ? `Voz do servidor excedeu ${Math.round(NEURAL_CLIENT_TIMEOUT_MS / 1000)} segundos.`
          : error instanceof Error
            ? error.message
            : "Voz do servidor falhou ao tocar áudio.";
        setLastTtsError(reason);
        setTtsFallbackReason(reason);
        return chunks.slice(spoken).join(" ");
      } finally {
        if (neuralAbortRef.current === controller) neuralAbortRef.current = null;
      }
    },
    [playNeuralBlob]
  );

  const playWithBrowserSpeech = useCallback(
    (item: SpeechItem, onDone: () => void) => {
      if (!synthSupported) return false;
      const profile = AGENT_VOICE_PROFILE[item.agentId ?? "aurora"] ?? AGENT_VOICE_PROFILE.aurora;
      const u = new SpeechSynthesisUtterance(item.text);
      u.lang = "pt-BR";
      const voices = ptVoicesRef.current;
      // Sem voz natural no navegador: não falar (só texto) em vez de soar robótico.
      if (!voices.length) return false;
      const isFemale = FEMALE_BROWSER_VOICE_AGENTS.has(item.agentId ?? "aurora");
      const selectedVoice = isFemale
        ? (voices.find((v) => /luciana|francisca|maria|thalita|female|feminina/i.test(v.name)) ??
          voices[0])
        : voices[(profile.voiceOffset ?? 0) % voices.length];
      u.voice = selectedVoice;
      u.rate = profile.rate;
      u.pitch = profile.pitch;
      u.volume = profile.volume ?? 0.96;
      const startedAt = performance.now();
      setTtsProvider("browser");
      setTtsVoice(selectedVoice.name);
      setTtsLanguage(selectedVoice.lang);
      recordInteractionEvent("tts_request_started", "synthesizing", {
        provider: "browser",
        voice: selectedVoice.name,
      });
      u.onstart = () => {
        recordInteractionEvent("first_audio_chunk_received", "synthesizing", {
          provider: "browser",
        });
        recordInteractionEvent("audio_playback_started", "speaking", {
          provider: "browser",
          voice: selectedVoice.name,
        });
      };
      u.onend = () => {
        setTtsLatencyMs(Math.round(performance.now() - startedAt));
        completeInteraction({ provider: "browser", voice: selectedVoice.name });
        onDone();
      };
      u.onerror = () => {
        const message = "A voz do navegador falhou durante a reprodução.";
        setLastTtsError(message);
        failInteraction(message, { stage: "tts", provider: "browser" });
        onDone();
      };
      window.speechSynthesis.speak(u);
      setTtsEngine("browser");
      return true;
    },
    [synthSupported]
  );

  const drain = useCallback(async () => {
    const generation = generationRef.current;
    const next = queueRef.current.shift();
    if (!next) {
      drainingRef.current = false;
      setSpeaking(false);
      setSpeakingAgentId(null);
      setSpeakingLabel(null);
      const resumed = resumeListeningAfterSpeech();
      if (listenWhenQueueDrainsRef.current) {
        listenWhenQueueDrainsRef.current = false;
        if (!resumed && !listeningRef.current) startListening();
      }
      return;
    }
    drainingRef.current = true;
    pauseListeningForSpeech();
    setSpeaking(true);
    setSpeakingAgentId(next.agentId ?? "aurora");
    setSpeakingLabel(next.label ?? null);
    const remaining = await playWithNeuralVoice(next);
    // Cancelado durante a reprodução: não continuar a fila antiga.
    if (generationRef.current !== generation) return;
    if (remaining === null) {
      void drain();
      return;
    }
    // Só o trecho sem áudio neural vai para a voz natural do navegador (ou fica em texto).
    const queuedBrowserSpeech = playWithBrowserSpeech({ ...next, text: remaining }, () => {
      if (generationRef.current === generation) void drain();
    });
    if (!queuedBrowserSpeech) {
      setTtsEngine("unavailable");
      setLastTtsError(NO_NATURAL_VOICE_MESSAGE);
      failInteraction(NO_NATURAL_VOICE_MESSAGE, { stage: "tts" });
      void drain();
    }
  }, [
    pauseListeningForSpeech,
    playWithBrowserSpeech,
    playWithNeuralVoice,
    resumeListeningAfterSpeech,
    startListening,
  ]);

  const speak = useCallback(
    (text: string, options?: SpeakOptions) => {
      if (!text.trim()) return;
      if (getVoiceControls().voiceSilenced) {
        // Silêncio: só texto na tela — sem síntese nem áudio; a conversa segue por voz se pedido.
        if (options?.listenAfter && !listeningRef.current) startListening();
        return;
      }
      if (options?.listenAfter) listenWhenQueueDrainsRef.current = true;
      queueRef.current.push({ text, ...options });
      // Só inicia uma nova drenagem se não houver fala em andamento — evita
      // duas reproduções simultâneas (corrida durante a síntese assíncrona).
      if (!drainingRef.current) void drain();
    },
    [drain, startListening]
  );

  const cancelSpeech = useCallback(() => {
    generationRef.current += 1;
    drainingRef.current = false;
    queueRef.current = [];
    listenWhenQueueDrainsRef.current = false;
    neuralAbortRef.current?.abort();
    neuralAbortRef.current = null;
    clearAudio();
    if (synthSupported) window.speechSynthesis.cancel();
    setSpeaking(false);
    setSpeakingAgentId(null);
    setSpeakingLabel(null);
    resumeListeningAfterSpeech();
  }, [clearAudio, resumeListeningAfterSpeech, synthSupported]);

  useEffect(() => {
    return () => {
      if (silenceTimerRef.current) window.clearTimeout(silenceTimerRef.current);
      if (recognitionRestartTimerRef.current) {
        window.clearTimeout(recognitionRestartTimerRef.current);
      }
      const rec = recRef.current;
      recRef.current = null;
      if (rec) {
        rec.onend = null;
        rec.onerror = null;
        rec.onresult = null;
        try {
          rec.stop();
        } catch {
          /* já encerrado */
        }
      }
      stopLocalCapture();
      neuralAbortRef.current?.abort();
      clearAudio();
      if (synthSupported) window.speechSynthesis.cancel();
    };
  }, [clearAudio, stopLocalCapture, synthSupported]);

  // Mantém o ref de "falando" em dia e arma a ação de interrupção.
  useEffect(() => {
    speakingRef.current = speaking;
    if (!speaking) bargeInDetectorRef.current.reset();
  }, [speaking]);

  const { micMuted, voiceSilenced } = useVoiceControls();
  // Silêncio no meio da fala: corta o áudio e esvazia a fila na hora.
  useEffect(() => {
    if (voiceSilenced) cancelSpeech();
  }, [voiceSilenced, cancelSpeech]);
  // Microfone mudo: encerra a captura em andamento.
  useEffect(() => {
    if (micMuted) stopListening();
  }, [micMuted, stopListening]);

  useEffect(() => {
    bargeInActionRef.current = () => {
      cancelSpeech();
      startListening();
    };
  }, [cancelSpeech, startListening]);

  return {
    supported: localSttAvailable || recognitionSupported,
    listening,
    recognitionEngine: localSttChecked ? recognitionEngine : "checking",
    recognitionState,
    lastRecognitionError,
    speaking,
    speakingAgentId,
    speakingLabel,
    ttsEngine,
    lastTtsError,
    ttsProvider,
    ttsVoice,
    ttsLanguage,
    ttsFallbackReason,
    ttsLatencyMs,
    transcript,
    normalizedTranscript,
    transcriptEntities,
    sttLanguage,
    audioLevels,
    startListening,
    stopListening,
    clearTranscript,
    speak,
    cancelSpeech,
  };
}
