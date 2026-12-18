import { useState } from "react";
import { CalendarClock, ChevronLeft, ChevronRight } from "lucide-react";
import { CommandPanel, PanelEmpty, PanelError, PanelSkeleton } from "../ui/CommandPanel";
import {
  AgendaConflictList,
  AgendaEventRow,
  AgendaFreeBlocks,
  AgendaStat,
} from "../cockpit/AgendaParts";
import { useAuroraAgenda } from "../../lib/useAurora";
import {
  clockTime,
  formatHours,
  longDateLabel,
  shiftDateKey,
  todayKey,
} from "../../lib/auroraFormat";

const NAV_BUTTON =
  "grid size-9 place-items-center rounded-lg text-slate-400 hover:bg-slate-900 hover:text-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300";

/** Eventos Outlook de um dia (L2) com seletor de data, conflitos, Tentative e blocos livres. */
export function OutlookDayPanel() {
  const [date, setDate] = useState(todayKey);
  const agenda = useAuroraAgenda(date);
  const day = agenda.data;

  return (
    <CommandPanel
      title={longDateLabel(date)}
      eyebrow="Outlook · compromissos do dia"
      icon={CalendarClock}
      action={
        <div className="flex items-center gap-1">
          <button
            type="button"
            aria-label="Dia anterior"
            onClick={() => setDate((current) => shiftDateKey(current, -1))}
            className={NAV_BUTTON}
          >
            <ChevronLeft size={18} />
          </button>
          <button
            type="button"
            onClick={() => setDate(todayKey())}
            className="min-h-9 rounded-lg px-3 text-xs text-slate-400 hover:bg-slate-900 hover:text-slate-100"
          >
            Hoje
          </button>
          <button
            type="button"
            aria-label="Próximo dia"
            onClick={() => setDate((current) => shiftDateKey(current, 1))}
            className={NAV_BUTTON}
          >
            <ChevronRight size={18} />
          </button>
        </div>
      }
      contentClassName="space-y-4"
    >
      {agenda.isLoading && <PanelSkeleton rows={6} />}
      {agenda.isError && (
        <PanelError
          message={`Não foi possível carregar a agenda do Outlook. ${agenda.error.message}`.trim()}
        />
      )}
      {day && !day.events.length && (
        <PanelEmpty>Nenhum compromisso do Outlook neste dia.</PanelEmpty>
      )}
      {day && day.events.length > 0 && (
        <>
          <div className="grid gap-2 sm:grid-cols-3">
            <AgendaStat
              label="Próximo evento"
              value={
                day.next_event
                  ? `${clockTime(day.next_event.start)} · ${day.next_event.title}`
                  : "Nada pendente"
              }
            />
            <AgendaStat label="Horas ocupadas" value={formatHours(day.busy_hours)} />
            <AgendaStat
              label="Conflitos"
              value={String(day.conflicts.length)}
              tone={day.conflicts.length ? "danger" : "default"}
            />
          </div>
          <AgendaConflictList conflicts={day.conflicts} />
          <ul className="space-y-2" aria-label="Eventos do Outlook">
            {day.events.map((event) => (
              <AgendaEventRow key={event.id} event={event} />
            ))}
          </ul>
          <div className="space-y-2">
            <h3 className="text-xs font-medium text-slate-400">Blocos livres</h3>
            <AgendaFreeBlocks blocks={day.free_blocks} />
          </div>
        </>
      )}
    </CommandPanel>
  );
}
