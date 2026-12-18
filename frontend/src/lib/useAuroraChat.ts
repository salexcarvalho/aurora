import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { auroraApi } from "./auroraApi";
import { createClientId } from "./id";
import type {
  AuroraChatChannel,
  AuroraChatRequest,
  AuroraChatUpdate,
  AuroraPlanCard,
  AuroraPlanDecisionResult,
  AuroraToolCall,
} from "../types/aurora";

export interface AuroraChatMessage {
  id: string;
  role: "user" | "aurora";
  text: string;
  channel?: AuroraChatChannel;
  toolCalls?: AuroraToolCall[];
  planId?: string | null;
  /** Plano com cartão de aprovação (contrato do chat -> Orca). */
  plan?: AuroraPlanCard | null;
  /** Link (ex. PR) mostrado junto da mensagem. */
  url?: string;
  /** Atualização automática de execução vinda do backend (não é resposta a uma pergunta). */
  system?: boolean;
  /** Mensagem do check-in de ativação (não é resposta a uma pergunta). */
  checkin?: boolean;
}

export interface UseAuroraChatOptions {
  /** Chamado com o texto que a Aurora deve falar (TTS). */
  onSpeak?: (text: string, channel: AuroraChatChannel | "checkin") => void;
}

export interface AuroraChatController {
  messages: AuroraChatMessage[];
  sessionId: string | null;
  /** Aguardando resposta de chat ou check-in (esfera em "thinking"). */
  pending: boolean;
  error: string | null;
  send: (text: string, channel?: AuroraChatChannel) => Promise<void>;
  checkin: () => Promise<void>;
  clearError: () => void;
  /** Plano decidido: se despachou uma execução, passa a acompanhar o andamento da sessão. */
  trackPlanResult: (result: AuroraPlanDecisionResult) => void;
}

const UPDATES_POLL_MS = 15_000;
/** Tempo máximo esperando a resposta da Aurora antes de abortar e liberar a UI. */
export const AURORA_CHAT_TIMEOUT_MS = 35_000;
export const AURORA_TIMEOUT_MESSAGE = "Demorei demais, tente de novo.";
const HTTP_NOT_FOUND = 404;
const FINAL_RUN_STATES = new Set(["done", "error"]);

function updateMessage(update: AuroraChatUpdate): AuroraChatMessage {
  return {
    id: `update-${update.id}`,
    role: "aurora",
    text: update.text,
    system: true,
    ...(update.pr_url ? { url: update.pr_url } : {}),
  };
}

function errorText(error: unknown): string {
  return error instanceof Error && error.message ? error.message : "Falha de rede.";
}

export function useAuroraChat(options: UseAuroraChatOptions = {}): AuroraChatController {
  const [messages, setMessages] = useState<AuroraChatMessage[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const sessionRef = useRef<string | null>(null);
  const checkinBusyRef = useRef(false);
  const afterIdRef = useRef(0);
  const [watching, setWatching] = useState(false);
  const speakRef = useRef(options.onSpeak);
  useEffect(() => {
    speakRef.current = options.onSpeak;
  }, [options.onSpeak]);

  const chatMutation = useMutation({
    mutationFn: ({ body, signal }: { body: AuroraChatRequest; signal: AbortSignal }) =>
      auroraApi.chat(body, signal),
  });
  const checkinMutation = useMutation({ mutationFn: () => auroraApi.checkin() });
  const chatMutateAsync = chatMutation.mutateAsync;
  const checkinMutateAsync = checkinMutation.mutateAsync;

  const append = useCallback((message: Omit<AuroraChatMessage, "id">) => {
    setMessages((prev) => [...prev, { ...message, id: createClientId("aurora") }]);
  }, []);

  const send = useCallback(
    async (text: string, channel: AuroraChatChannel = "cockpit") => {
      const clean = text.trim();
      if (!clean) return;
      setError(null);
      append({ role: "user", text: clean, channel });
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), AURORA_CHAT_TIMEOUT_MS);
      try {
        const res = await chatMutateAsync({
          body: {
            text: clean,
            channel,
            ...(sessionRef.current ? { session_id: sessionRef.current } : {}),
          },
          signal: controller.signal,
        });
        sessionRef.current = res.session_id;
        setSessionId(res.session_id);
        append({
          role: "aurora",
          text: res.reply,
          toolCalls: res.tool_calls,
          planId: res.plan_id,
          plan: res.plan ?? null,
        });
        speakRef.current?.(res.reply, channel);
      } catch (err) {
        if (controller.signal.aborted) {
          append({ role: "aurora", text: AURORA_TIMEOUT_MESSAGE, channel });
          speakRef.current?.(AURORA_TIMEOUT_MESSAGE, channel);
        } else {
          setError(errorText(err));
        }
      } finally {
        clearTimeout(timer);
      }
    },
    [append, chatMutateAsync]
  );

  const checkin = useCallback(async () => {
    if (checkinBusyRef.current) return;
    checkinBusyRef.current = true;
    setError(null);
    try {
      const res = await checkinMutateAsync();
      append({ role: "aurora", text: res.text, checkin: true });
      speakRef.current?.(res.text, "checkin");
    } catch (err) {
      setError(errorText(err));
    } finally {
      checkinBusyRef.current = false;
    }
  }, [append, checkinMutateAsync]);

  const clearError = useCallback(() => setError(null), []);

  const trackPlanResult = useCallback((result: AuroraPlanDecisionResult) => {
    if (result.run_id && !FINAL_RUN_STATES.has(result.run_state ?? "")) setWatching(true);
  }, []);

  // Acompanha a execução aprovada: mensagens de sistema (PR, conclusão) entram no chat.
  const updates = useQuery({
    queryKey: ["aurora", "chat-updates", sessionId],
    queryFn: () => auroraApi.getChatUpdates(sessionId ?? "", afterIdRef.current),
    enabled: watching && sessionId !== null,
    refetchInterval: UPDATES_POLL_MS,
    retry: false,
    gcTime: 0,
  });
  const updatesData = updates.data;
  const updatesStatus = (updates.error as { status?: number } | null)?.status;
  useEffect(() => {
    if (updatesStatus === HTTP_NOT_FOUND) setWatching(false);
  }, [updatesStatus]);
  useEffect(() => {
    if (!updatesData || updatesData.messages.length === 0) return;
    const incoming = updatesData.messages;
    afterIdRef.current = Math.max(afterIdRef.current, ...incoming.map((m) => m.id));
    setMessages((prev) => {
      const known = new Set(prev.map((m) => m.id));
      const fresh = incoming.filter((u) => !known.has(`update-${u.id}`)).map(updateMessage);
      return fresh.length > 0 ? [...prev, ...fresh] : prev;
    });
    if (incoming.some((u) => u.run_state && FINAL_RUN_STATES.has(u.run_state))) {
      setWatching(false);
    }
  }, [updatesData]);

  return {
    messages,
    sessionId,
    pending: chatMutation.isPending || checkinMutation.isPending,
    error,
    send,
    checkin,
    clearError,
    trackPlanResult,
  };
}
