import { useEffect, useRef, useState } from "react";
import type { AuroraChatMessage } from "../../lib/useAuroraChat";
import type { AuroraChatChannel, AuroraPlanCard, AuroraToolCall } from "../../types/aurora";
import type { ChatLine } from "./chatLine";

/** Entrada unificada do histórico: chat V2 da Aurora + respostas dos comandos locais. */
export interface HudEntry {
  id: string;
  role: "user" | "aurora";
  text: string;
  channel?: AuroraChatChannel;
  toolCalls?: AuroraToolCall[];
  planId?: string | null;
  plan?: AuroraPlanCard | null;
  checkin?: boolean;
  url?: string;
  /** Atualização automática de execução (não é resposta a uma pergunta). */
  system?: boolean;
}

function fromMessage(message: AuroraChatMessage): HudEntry {
  return {
    id: message.id,
    role: message.role,
    text: message.text,
    channel: message.channel,
    toolCalls: message.toolCalls,
    planId: message.planId,
    plan: message.plan,
    checkin: message.checkin,
    url: message.url,
    system: message.system,
  };
}

function fromLine(line: ChatLine): HudEntry {
  return {
    id: line.id,
    role: line.who === "user" ? "user" : "aurora",
    text: line.text,
    url: line.url,
  };
}

/**
 * Junta o chat V2 e as linhas locais numa única linha do tempo, na ordem em que
 * chegaram. Só acrescenta (ids já vistos são ignorados).
 */
export function useHudFeed(
  messages: readonly AuroraChatMessage[],
  lines: readonly ChatLine[]
): HudEntry[] {
  const [entries, setEntries] = useState<HudEntry[]>([]);
  const seen = useRef<Set<string>>(new Set());

  useEffect(() => {
    const fresh: HudEntry[] = [];
    for (const line of lines) {
      if (seen.current.has(line.id)) continue;
      if (!line.text.trim()) continue;
      seen.current.add(line.id);
      fresh.push(fromLine(line));
    }
    for (const message of messages) {
      if (seen.current.has(message.id)) continue;
      if (!message.text.trim()) continue;
      seen.current.add(message.id);
      fresh.push(fromMessage(message));
    }
    if (fresh.length > 0) setEntries((prev) => [...prev, ...fresh]);
  }, [messages, lines]);

  return entries;
}
