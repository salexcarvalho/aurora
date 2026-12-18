import { useEffect, useRef } from "react";
import { HudDrawer } from "./HudDrawer";
import { PlanNotice, ToolChips } from "./AuroraToolChips";
import type { HudEntry } from "./hudFeed";

export interface AuroraHistoryDrawerProps {
  open: boolean;
  onClose: () => void;
  entries: readonly HudEntry[];
  pending?: boolean;
  speakerName?: string;
}

function EntryBubble({ entry, speakerName }: Readonly<{ entry: HudEntry; speakerName: string }>) {
  const isUser = entry.role === "user";
  const tone = isUser
    ? "ml-auto bg-cyan-500/10 text-cyan-50 ring-1 ring-cyan-400/20"
    : "bg-[#0d1830] text-[#dbe7ff]";
  return (
    <li className={`max-w-[92%] rounded-2xl px-3 py-2 text-sm ${tone}`}>
      <span className="mb-0.5 block text-[10px] uppercase tracking-[0.18em] text-[#6f86ad]">
        {isUser ? "Você" : speakerName}
        {entry.checkin ? " · check-in" : ""}
        {entry.system ? " · execução" : ""}
        {entry.channel === "voz" ? " · voz" : ""}
      </span>
      <p className="whitespace-pre-wrap">{entry.text}</p>
      {entry.url && (
        <a
          href={entry.url}
          target="_blank"
          rel="noopener noreferrer"
          className="mt-1 inline-block text-xs text-cyan-300 underline-offset-2 hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-cyan-300"
        >
          Abrir link
        </a>
      )}
      {entry.toolCalls && entry.toolCalls.length > 0 && (
        <ToolChips calls={entry.toolCalls} className="mt-2" />
      )}
      {entry.planId && <PlanNotice planId={entry.planId} className="mt-2" />}
    </li>
  );
}

/** Histórico completo da conversa, num drawer à direita (tecla H). */
export function AuroraHistoryDrawer({
  open,
  onClose,
  entries,
  pending = false,
  speakerName = "Aurora",
}: Readonly<AuroraHistoryDrawerProps>) {
  const endRef = useRef<HTMLLIElement>(null);

  useEffect(() => {
    if (open) endRef.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [open, entries.length, pending]);

  return (
    <HudDrawer open={open} title="Histórico" onClose={onClose}>
      <ul aria-label="Mensagens" className="space-y-2 p-3">
        {entries.length === 0 && (
          <li className="list-none p-2 text-xs text-[#6f86ad]">
            Nada por aqui ainda. Pergunte sobre seus projetos, agenda ou próximas entregas.
          </li>
        )}
        {entries.map((entry) => (
          <EntryBubble key={entry.id} entry={entry} speakerName={speakerName} />
        ))}
        {pending && (
          <li className="list-none px-2 text-xs italic text-[#6f86ad]">{speakerName} pensando…</li>
        )}
        <li ref={endRef} aria-hidden="true" className="list-none" />
      </ul>
    </HudDrawer>
  );
}
