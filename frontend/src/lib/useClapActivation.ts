import { useEffect, useRef, useState } from "react";
import { useVoiceControls } from "./voiceControls";

export type ClapActivationStatus =
  | "disabled"
  | "requesting"
  | "armed"
  | "suspended"
  | "triggered"
  | "denied"
  | "unsupported"
  | "error";

export interface ClapSample {
  peak: number;
  rms: number;
  at: number;
}

export class DoubleClapDetector {
  private firstClapAt: number | null = null;
  private cooldownUntil = 0;
  private waitingForRelease = false;
  private noiseFloor = 0.018;

  constructor(private readonly sensitivity = 0.68) {}

  process({ peak, rms, at }: ClapSample): "candidate" | "activated" | null {
    const normalizedSensitivity = Math.min(1, Math.max(0.25, this.sensitivity));
    // O limiar anterior (0,24 na sensibilidade padrão) ignorava palmas reais
    // capturadas por microfones de notebook mais distantes. Mantemos o limiar
    // adaptativo, mas usamos o fator de crista para separar palmas de voz/ruído.
    const baseThreshold = 0.11 + (1 - normalizedSensitivity) * 0.16;
    const threshold = Math.max(baseThreshold, this.noiseFloor * 4.6);

    if (peak < threshold * 0.55) this.waitingForRelease = false;
    if (peak < threshold) this.noiseFloor = this.noiseFloor * 0.97 + rms * 0.03;
    if (at < this.cooldownUntil || this.waitingForRelease) return null;

    const crestFactor = peak / Math.max(0.001, rms);
    const transient =
      peak >= threshold &&
      rms >= Math.max(this.noiseFloor * 1.8, threshold * 0.13) &&
      peak - rms >= 0.055 &&
      crestFactor >= 2.1;
    if (!transient) {
      if (this.firstClapAt !== null && at - this.firstClapAt > 1_050) this.firstClapAt = null;
      return null;
    }

    this.waitingForRelease = true;
    if (this.firstClapAt === null || at - this.firstClapAt > 900) {
      this.firstClapAt = at;
      return "candidate";
    }

    const interval = at - this.firstClapAt;
    if (interval < 180) return null;
    this.firstClapAt = null;
    this.cooldownUntil = at + 3_500;
    return "activated";
  }
}

export function useClapActivation(
  onActivate: () => void,
  options: { enabled: boolean; sensitivity: number; suspended: boolean }
) {
  const { sensitivity } = options;
  const { micMuted } = useVoiceControls();
  // Microfone mudo desliga também a escuta de palmas (ativação).
  const enabled = options.enabled && !micMuted;
  const suspended = options.suspended;
  const callbackRef = useRef(onActivate);
  const [status, setStatus] = useState<ClapActivationStatus>(enabled ? "suspended" : "disabled");
  const [error, setError] = useState<string | null>(null);
  callbackRef.current = onActivate;

  const supported =
    typeof window !== "undefined" &&
    Boolean(navigator.mediaDevices?.getUserMedia) &&
    Boolean(
      window.AudioContext ??
      (window as typeof window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    );

  useEffect(() => {
    if (!enabled) {
      setStatus("disabled");
      setError(null);
      return;
    }
    if (suspended) {
      setStatus("suspended");
      setError(null);
      return;
    }
    if (!supported) {
      setStatus("unsupported");
      setError("Este navegador não oferece captura local para ativação por palmas.");
      return;
    }

    let alive = true;
    let frame: number | null = null;
    let stream: MediaStream | null = null;
    let context: AudioContext | null = null;
    let source: MediaStreamAudioSourceNode | null = null;
    let analyser: AnalyserNode | null = null;
    setStatus("requesting");
    setError(null);

    const start = async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
        });
        if (!alive) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }
        const AudioContextClass =
          window.AudioContext ??
          (window as typeof window & { webkitAudioContext?: typeof AudioContext })
            .webkitAudioContext!;
        context = new AudioContextClass();
        if (context.state === "suspended") await context.resume();
        analyser = context.createAnalyser();
        analyser.fftSize = 1_024;
        analyser.smoothingTimeConstant = 0.08;
        source = context.createMediaStreamSource(stream);
        source.connect(analyser);
        const samples = new Uint8Array(analyser.fftSize);
        const detector = new DoubleClapDetector(sensitivity);
        const armedAfter = performance.now() + 700;
        let visuallyArmed = false;

        const listen = (timestamp: number) => {
          if (!alive || !analyser) return;
          if (timestamp < armedAfter) {
            frame = window.requestAnimationFrame(listen);
            return;
          }
          if (!visuallyArmed) {
            visuallyArmed = true;
            setStatus("armed");
          }
          analyser.getByteTimeDomainData(samples);
          let peak = 0;
          let energy = 0;
          for (const value of samples) {
            const amplitude = Math.abs((value - 128) / 128);
            peak = Math.max(peak, amplitude);
            energy += amplitude * amplitude;
          }
          const event = detector.process({
            peak,
            rms: Math.sqrt(energy / samples.length),
            at: timestamp,
          });
          if (event === "activated") {
            setStatus("triggered");
            callbackRef.current();
          }
          frame = window.requestAnimationFrame(listen);
        };
        frame = window.requestAnimationFrame(listen);
      } catch (reason) {
        if (!alive) return;
        const denied = reason instanceof DOMException && reason.name === "NotAllowedError";
        setStatus(denied ? "denied" : "error");
        setError(
          denied
            ? "Permissão de microfone negada para a ativação por palmas."
            : "Não foi possível armar a ativação por palmas."
        );
      }
    };

    void start();
    return () => {
      alive = false;
      if (frame !== null) window.cancelAnimationFrame(frame);
      source?.disconnect();
      analyser?.disconnect();
      stream?.getTracks().forEach((track) => track.stop());
      if (context && context.state !== "closed") void context.close().catch(() => undefined);
    };
  }, [enabled, sensitivity, supported, suspended]);

  return { supported, status, error };
}
