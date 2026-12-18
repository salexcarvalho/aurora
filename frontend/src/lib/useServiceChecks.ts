import { useEffect, useState } from "react";
import { api } from "./api";
import { describeTtsStatus } from "./neuralSpeech";

export interface ServiceChecks {
  /** Núcleo (backend): "verificando" | "pronto" | "offline". */
  core: string;
  stt: string;
  tts: string;
  mic: string;
  /** null enquanto a verificação não terminou. */
  coreOk: boolean | null;
}

export const CHECK_PENDING = "verificando";

const INITIAL: ServiceChecks = {
  core: CHECK_PENDING,
  stt: CHECK_PENDING,
  tts: CHECK_PENDING,
  mic: CHECK_PENDING,
  coreOk: null,
};

/**
 * Verificação única (ao montar) dos serviços locais: núcleo, STT, TTS e
 * microfone. Usada pelo boot e pelo drawer de status técnico.
 */
export function useServiceChecks(): ServiceChecks {
  const [checks, setChecks] = useState<ServiceChecks>(INITIAL);

  useEffect(() => {
    let active = true;
    const mic =
      typeof navigator.mediaDevices?.getUserMedia === "function" ? "pronto" : "indisponível";
    void Promise.allSettled([api.health(), api.sttStatus(), api.ttsStatus()]).then((results) => {
      if (!active) return;
      const [health, stt, tts] = results;
      const coreOk = health.status === "fulfilled" && health.value.status === "ok";
      setChecks({
        core: coreOk ? "pronto" : "offline",
        stt:
          stt.status === "fulfilled" && stt.value.available
            ? `${stt.value.engine} · ${stt.value.language}`
            : "navegador",
        tts: tts.status === "fulfilled" ? describeTtsStatus(tts.value) : "navegador",
        mic,
        coreOk,
      });
    });
    return () => {
      active = false;
    };
  }, []);

  return checks;
}
