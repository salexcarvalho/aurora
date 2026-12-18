import { Link } from "react-router-dom";
import { ArrowRight, CalendarClock } from "lucide-react";
import { HudCard } from "../hud/HudCard";
import { useAuroraAgenda } from "../../lib/useAurora";
import { clockTime, formatHours } from "../../lib/auroraFormat";
import { AgendaConflictList, AgendaEventRow, AgendaFreeBlocks, AgendaStat } from "./AgendaParts";

const MAX_EVENTS = 8;

/** Cartão compacto da agenda Outlook do dia (L2). `date` = YYYY-MM-DD; padrão: hoje. */
export function AgendaTodayCard({ date, className }: { date?: string; className?: string }) {
  const agenda = useAuroraAgenda(date);
  const day = agenda.data;
  const next = day?.next_event ?? null;
  const visible = day?.events.slice(0, MAX_EVENTS) ?? [];
  const hidden = (day?.events.length ?? 0) - visible.length;

  return (
    <HudCard
      title="Agenda Outlook · hoje"
      icon={CalendarClock}
      className={className}
      action={
        <Link
          to="/calendar"
          className="inline-flex min-h-8 items-center gap-1 rounded-md px-2 text-[11px] text-cyan-200 hover:bg-cyan-500/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
        >
          Abrir agenda <ArrowRight size={12} aria-hidden="true" />
        </Link>
      }
    >
      {agenda.isLoading && (
        <div className="space-y-2" aria-label="Carregando agenda do Outlook">
          {[0, 1, 2].map((row) => (
            <div key={row} className="h-3 animate-pulse rounded bg-slate-800/80" />
          ))}
        </div>
      )}

      {agenda.isError && (
        <p
          role="alert"
          className="rounded-md border border-rose-400/20 bg-rose-500/10 px-3 py-2 text-xs text-rose-100"
        >
          Não foi possível carregar a agenda do Outlook.
          {agenda.error instanceof Error && agenda.error.message ? ` ${agenda.error.message}` : ""}
        </p>
      )}

      {day && !day.events.length && (
        <p className="rounded-md border border-dashed border-slate-700 px-3 py-4 text-center text-xs text-slate-400">
          Nenhum compromisso no Outlook hoje.
        </p>
      )}

      {day && day.events.length > 0 && (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-2">
            <AgendaStat
              className="col-span-2"
              label="Próximo"
              value={next ? `${clockTime(next.start)} · ${next.title}` : "Nada pendente"}
            />
            <AgendaStat label="Ocupado" value={formatHours(day.busy_hours)} />
            <AgendaStat
              label="Conflitos"
              value={String(day.conflicts.length)}
              tone={day.conflicts.length ? "danger" : "default"}
            />
          </div>
          <AgendaConflictList conflicts={day.conflicts} />
          <ul className="space-y-1.5" aria-label="Eventos do dia">
            {visible.map((event) => (
              <AgendaEventRow key={event.id} event={event} />
            ))}
          </ul>
          {hidden > 0 && <p className="text-[11px] text-slate-500">+{hidden} eventos no dia</p>}
          <div className="space-y-1.5">
            <p className="text-[10px] uppercase tracking-wider text-slate-500">Blocos livres</p>
            <AgendaFreeBlocks blocks={day.free_blocks} />
          </div>
        </div>
      )}
    </HudCard>
  );
}
