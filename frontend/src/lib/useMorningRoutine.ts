import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { auroraApi } from "./auroraApi";
import { isAcknowledgedLocally, markAcknowledgedLocally, periodOf } from "./greeting";
import { BRIEFING_QUERY_KEY, MORNING_SETTINGS_QUERY_KEY } from "./useAurora";
import type { AuroraMorningBriefing } from "../types/aurora";

/** Teto de espera pela consulta ao backend; estourou, vale o cache local. */
export const ACTIVATION_LOOKUP_TIMEOUT_MS = 2500;
const LOOKUP_STALE_MS = 60_000;
export const ROUTINE_FAILURE_SPEECH = "Não consegui montar o seu resumo agora.";

export interface ActivationPlan {
  /** Primeira ativação do dia: toca o som de abertura e roda a rotina. */
  first: boolean;
  /** `speak_on_greeting`: a rotina é o briefing falado, não o check-in antigo. */
  speakBriefing: boolean;
}

export type MorningPanelState =
  | { status: "closed" }
  | { status: "loading" }
  | { status: "ready"; briefing: AuroraMorningBriefing }
  | { status: "error"; message: string };

const NOT_FIRST: ActivationPlan = { first: false, speakBriefing: false };

/** Resolve com `undefined` se a promessa falhar ou passar do prazo. */
async function settle<T>(promise: Promise<T>, timeoutMs: number): Promise<T | undefined> {
  let timer = 0;
  const timeout = new Promise<undefined>((resolve) => {
    timer = window.setTimeout(() => resolve(undefined), timeoutMs);
  });
  try {
    return await Promise.race([promise.catch(() => undefined), timeout]);
  } finally {
    window.clearTimeout(timer);
  }
}

interface UseMorningRoutineOptions {
  userId?: string | null;
  /** Fala o texto pelo TTS existente (a escuta abre depois da fala). */
  speak: (text: string) => void;
}

export interface MorningRoutine {
  panel: MorningPanelState;
  closePanel: () => void;
  /** Decide se esta ativação é a primeira do dia (backend > cache local). */
  resolvePlan: () => Promise<ActivationPlan>;
  /** Marca a rotina do dia como entregue (cache local + backend). */
  acknowledge: () => void;
  /** Refresh do briefing, cartão e fala; `aloud=false` só mostra o cartão. */
  run: (aloud: boolean) => Promise<void>;
}

export function useMorningRoutine({ userId, speak }: UseMorningRoutineOptions): MorningRoutine {
  const queryClient = useQueryClient();
  const [panel, setPanel] = useState<MorningPanelState>({ status: "closed" });
  const speakRef = useRef(speak);
  useEffect(() => {
    speakRef.current = speak;
  }, [speak]);

  // Aquece o cache do briefing para a ativação não esperar a rede; quem já
  // recebeu a rotina hoje neste navegador não precisa gerá-lo de novo.
  useEffect(() => {
    if (isAcknowledgedLocally(userId)) return;
    void queryClient.prefetchQuery({
      queryKey: BRIEFING_QUERY_KEY,
      queryFn: auroraApi.getMorningBriefing,
      staleTime: LOOKUP_STALE_MS,
    });
  }, [queryClient, userId]);

  const acknowledge = useCallback(() => {
    markAcknowledgedLocally(userId);
    queryClient.setQueryData<AuroraMorningBriefing>(BRIEFING_QUERY_KEY, (old) =>
      old ? { ...old, acknowledged_at: new Date().toISOString() } : old
    );
    // Falha do backend não desfaz o cache local: no máximo outro dispositivo repete.
    void Promise.resolve()
      .then(() => auroraApi.ackMorningBriefing())
      .catch(() => undefined);
  }, [queryClient, userId]);

  const resolvePlan = useCallback(async (): Promise<ActivationPlan> => {
    if (isAcknowledgedLocally(userId)) return NOT_FIRST;
    const briefing = await settle(
      queryClient.fetchQuery({
        queryKey: BRIEFING_QUERY_KEY,
        queryFn: auroraApi.getMorningBriefing,
        staleTime: LOOKUP_STALE_MS,
      }),
      ACTIVATION_LOOKUP_TIMEOUT_MS
    );
    if (briefing?.acknowledged_at) {
      markAcknowledgedLocally(userId);
      return NOT_FIRST;
    }
    const settings = await settle(
      queryClient.fetchQuery({
        queryKey: MORNING_SETTINGS_QUERY_KEY,
        queryFn: auroraApi.getMorningSettings,
        staleTime: LOOKUP_STALE_MS,
      }),
      ACTIVATION_LOOKUP_TIMEOUT_MS
    );
    return { first: true, speakBriefing: settings?.speak_on_greeting === true };
  }, [queryClient, userId]);

  const run = useCallback(
    async (aloud: boolean) => {
      setPanel({ status: "loading" });
      try {
        // A saudação segue a hora real, nunca a frase que o usuário disse.
        const briefing = await auroraApi.refreshMorningBriefing(periodOf());
        queryClient.setQueryData(BRIEFING_QUERY_KEY, briefing);
        setPanel({ status: "ready", briefing });
        acknowledge();
        const text = briefing.speech?.trim();
        if (aloud && text) speakRef.current(text);
      } catch (error) {
        const message = error instanceof Error && error.message ? error.message : "Falha de rede.";
        setPanel({ status: "error", message });
        if (aloud) speakRef.current(ROUTINE_FAILURE_SPEECH);
      }
    },
    [acknowledge, queryClient]
  );

  const closePanel = useCallback(() => setPanel({ status: "closed" }), []);

  return useMemo(
    () => ({ panel, closePanel, resolvePlan, acknowledge, run }),
    [panel, closePanel, resolvePlan, acknowledge, run]
  );
}
