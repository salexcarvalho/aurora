import type { HudNoticeData } from "./HudNotice";

export interface HudNoticeSources {
  speakerName: string;
  recognitionError: string | null;
  micUnavailable: boolean;
  chatError: string | null;
  onDismissChatError: () => void;
  briefingError: string | null;
  onRetryBriefing: () => void;
  ttsError: string | null;
  clapError: string | null;
  backendDown: boolean;
  /** Briefing em andamento: oferece cancelar. */
  running: boolean;
  onCancel: () => void;
}

/**
 * Escolhe a única linha de aviso mostrada acima da pill. Erros críticos
 * (âmbar) têm prioridade; o aviso neutro de "cancelar" fica por último.
 */
export function pickHudNotice(s: HudNoticeSources): HudNoticeData | null {
  if (s.recognitionError) return { text: s.recognitionError };
  if (s.micUnavailable) {
    return { text: "Microfone indisponível. Verifique a permissão e o STT." };
  }
  if (s.chatError) {
    return {
      text: `Não consegui falar com a ${s.speakerName}: ${s.chatError}`,
      action: { label: "Dispensar", onClick: s.onDismissChatError },
    };
  }
  if (s.briefingError) {
    return {
      text: s.briefingError,
      action: { label: "Tentar novamente", onClick: s.onRetryBriefing },
    };
  }
  if (s.ttsError) return { text: s.ttsError };
  if (s.clapError) return { text: s.clapError };
  if (s.backendDown) return { text: "Backend fora do ar. Verifique se o núcleo está rodando." };
  if (s.running) {
    return {
      text: "Processando solicitação…",
      tone: "info",
      action: { label: "Cancelar solicitação", onClick: s.onCancel },
    };
  }
  return null;
}
