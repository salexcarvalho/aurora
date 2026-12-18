import {
  CommandPanel,
  PanelEmpty,
  PanelError,
  PanelSkeleton,
} from "../../components/ui/CommandPanel";
import { useAuroraSessionEvents } from "../../lib/useAuroraSessions";
import { SUBTLE, errorText, eventLabel } from "./ui";

function formatStamp(iso: string): string {
  return new Date(iso).toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Timeline append-only da sessão: só o tipo, o autor e o horário (o payload não é exibido). */
export function EventsSection({ sessionId }: { sessionId: string }) {
  const events = useAuroraSessionEvents(sessionId);
  const items = events.data ?? [];

  return (
    <CommandPanel title="Timeline de eventos" eyebrow={`${items.length} registrados`}>
      {events.isLoading && <PanelSkeleton rows={3} />}
      {events.isError && (
        <PanelError message={errorText(events.error, "Não foi possível carregar os eventos.")} />
      )}
      {events.data &&
        (items.length ? (
          <ol className="space-y-2" aria-label="Eventos da sessão">
            {[...items].reverse().map((event) => (
              <li
                key={event.id}
                className="flex flex-wrap items-baseline justify-between gap-2 rounded-lg border border-slate-800 bg-slate-900/60 p-3 text-sm text-slate-200"
              >
                <span>{eventLabel(event.type)}</span>
                <span className={SUBTLE}>
                  {event.actor} ·{" "}
                  <time dateTime={event.created_at}>{formatStamp(event.created_at)}</time>
                </span>
              </li>
            ))}
          </ol>
        ) : (
          <PanelEmpty>Nenhum evento registrado.</PanelEmpty>
        ))}
    </CommandPanel>
  );
}
