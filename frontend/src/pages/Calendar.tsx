import { useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { CalendarDays, ChevronLeft, ChevronRight, Clock, MapPin, RefreshCw } from "lucide-react";
import { api } from "../lib/api";
import { cn } from "../lib/cn";
import { personalDotClass } from "../lib/personalColors";
import { CalendarGrid, localDateKey, monthRange } from "../components/personal/CalendarGrid";
import { CommandPanel, PanelEmpty, PanelError, PanelSkeleton } from "../components/ui/CommandPanel";
import { OutlookDayPanel } from "../components/personal/OutlookDayPanel";

type CalendarView = "month" | "agenda" | "outlook";

const VIEW_LABEL: Record<CalendarView, string> = {
  month: "Mês",
  agenda: "Agenda",
  outlook: "Outlook",
};

export function CalendarPage() {
  const [month, setMonth] = useState(() => new Date());
  const [selectedDate, setSelectedDate] = useState(() => new Date());
  const [view, setView] = useState<CalendarView>("month");
  const range = monthRange(month);
  const events = useQuery({
    queryKey: ["personal-calendar", range.start, range.end],
    queryFn: () => api.listCalendar(range),
    retry: false,
  });
  const accounts = useQuery({
    queryKey: ["integration-accounts"],
    queryFn: api.listIntegrationAccounts,
  });
  const refresh = useMutation({
    mutationFn: async () =>
      Promise.all(
        (accounts.data ?? [])
          .filter((account) => account.capabilities_json.includes("calendar"))
          .map((account) => api.syncIntegrationAccount(account.id))
      ),
    onSuccess: () => events.refetch(),
  });

  const selectedEvents = useMemo(
    () =>
      (events.data ?? [])
        .filter((event) => localDateKey(new Date(event.starts_at)) === localDateKey(selectedDate))
        .sort((left, right) => left.starts_at.localeCompare(right.starts_at)),
    [events.data, selectedDate]
  );
  const groupedEvents = useMemo(() => {
    const grouped = new Map<string, NonNullable<typeof events.data>>();
    for (const event of events.data ?? []) {
      const key = localDateKey(new Date(event.starts_at));
      grouped.set(key, [...(grouped.get(key) ?? []), event]);
    }
    return [...grouped.entries()].sort(([left], [right]) => left.localeCompare(right));
  }, [events.data]);

  function changeMonth(offset: number) {
    const next = new Date(month.getFullYear(), month.getMonth() + offset, 1);
    setMonth(next);
    setSelectedDate(next);
  }

  const error = events.error ?? refresh.error;

  return (
    <div className="space-y-6">
      <header className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
        <div>
          <p className="mb-2 text-sm font-medium text-cyan-300">Google Agenda · somente leitura</p>
          <h1 className="flex items-center gap-3 text-balance text-3xl font-semibold text-slate-50">
            <CalendarDays className="text-cyan-300" /> Agenda integrada
          </h1>
          <p className="mt-2 text-pretty text-sm text-slate-400">
            Visualize todas as contas em um calendário único, sem alterar eventos no provedor.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-lg border border-slate-800 p-1">
            {(["month", "agenda", "outlook"] as CalendarView[]).map((option) => (
              <button
                key={option}
                type="button"
                aria-pressed={view === option}
                onClick={() => setView(option)}
                className={cn(
                  "min-h-8 rounded-md px-3 text-xs text-slate-500",
                  view === option && "bg-slate-800 text-slate-100"
                )}
              >
                {VIEW_LABEL[option]}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={() => refresh.mutate()}
            disabled={refresh.isPending}
            className="flex min-h-10 items-center gap-2 rounded-lg bg-cyan-400 px-4 text-sm font-semibold text-slate-950 hover:bg-cyan-300 disabled:opacity-50"
          >
            <RefreshCw size={15} /> Sincronizar
          </button>
        </div>
      </header>

      <div className="flex flex-wrap gap-2">
        {(accounts.data ?? [])
          .filter((account) => account.capabilities_json.includes("calendar"))
          .map((account) => (
            <span
              key={account.id}
              className="inline-flex items-center gap-2 rounded-full border border-slate-800 px-3 py-1.5 text-xs text-slate-400"
            >
              <span className={cn("size-2 rounded-full", personalDotClass(account.color))} />
              {account.display_name}
            </span>
          ))}
      </div>

      {error && <PanelError message={error.message} />}

      {view === "outlook" && <OutlookDayPanel />}

      {view === "month" && (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_22rem]">
          <CommandPanel
            title={month.toLocaleDateString("pt-BR", { month: "long", year: "numeric" })}
            eyebrow={`${events.data?.length ?? 0} eventos sincronizados`}
            action={
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  aria-label="Mês anterior"
                  onClick={() => changeMonth(-1)}
                  className="grid size-9 place-items-center rounded-lg text-slate-400 hover:bg-slate-900 hover:text-slate-100"
                >
                  <ChevronLeft size={18} />
                </button>
                <button
                  type="button"
                  onClick={() => {
                    const today = new Date();
                    setMonth(today);
                    setSelectedDate(today);
                  }}
                  className="min-h-9 rounded-lg px-3 text-xs text-slate-400 hover:bg-slate-900 hover:text-slate-100"
                >
                  Hoje
                </button>
                <button
                  type="button"
                  aria-label="Próximo mês"
                  onClick={() => changeMonth(1)}
                  className="grid size-9 place-items-center rounded-lg text-slate-400 hover:bg-slate-900 hover:text-slate-100"
                >
                  <ChevronRight size={18} />
                </button>
              </div>
            }
          >
            {events.isLoading ? (
              <PanelSkeleton rows={8} />
            ) : (
              <CalendarGrid
                month={month}
                selectedDate={selectedDate}
                events={events.data ?? []}
                onSelectDate={setSelectedDate}
              />
            )}
          </CommandPanel>

          <CommandPanel
            title={selectedDate.toLocaleDateString("pt-BR", {
              weekday: "long",
              day: "numeric",
              month: "long",
            })}
            eyebrow="Compromissos do dia"
            contentClassName="space-y-3"
          >
            {selectedEvents.map((event) => (
              <EventCard key={event.id} event={event} />
            ))}
            {!events.isLoading && !selectedEvents.length && (
              <PanelEmpty>Este dia está livre na agenda sincronizada.</PanelEmpty>
            )}
          </CommandPanel>
        </div>
      )}

      {view === "agenda" && (
        <CommandPanel
          title={month.toLocaleDateString("pt-BR", { month: "long", year: "numeric" })}
          eyebrow="Agenda cronológica"
          action={
            <div className="flex items-center gap-1">
              <button
                type="button"
                aria-label="Mês anterior"
                onClick={() => changeMonth(-1)}
                className="grid size-9 place-items-center rounded-lg text-slate-400 hover:bg-slate-900"
              >
                <ChevronLeft size={18} />
              </button>
              <button
                type="button"
                aria-label="Próximo mês"
                onClick={() => changeMonth(1)}
                className="grid size-9 place-items-center rounded-lg text-slate-400 hover:bg-slate-900"
              >
                <ChevronRight size={18} />
              </button>
            </div>
          }
        >
          {events.isLoading && <PanelSkeleton rows={8} />}
          {!events.isLoading &&
            groupedEvents.map(([date, items]) => (
              <section
                key={date}
                className="grid gap-3 border-b border-slate-800 py-5 last:border-0 md:grid-cols-[11rem_minmax(0,1fr)]"
              >
                <h2 className="text-sm font-medium text-slate-400">
                  {new Date(`${date}T12:00:00`).toLocaleDateString("pt-BR", {
                    weekday: "long",
                    day: "numeric",
                    month: "long",
                  })}
                </h2>
                <div className="space-y-3">
                  {items.map((event) => (
                    <EventCard key={event.id} event={event} />
                  ))}
                </div>
              </section>
            ))}
          {!events.isLoading && !groupedEvents.length && (
            <PanelEmpty>Nenhum evento encontrado neste mês.</PanelEmpty>
          )}
        </CommandPanel>
      )}
    </div>
  );
}

function EventCard({
  event,
}: {
  event: NonNullable<Awaited<ReturnType<typeof api.listCalendar>>>[number];
}) {
  return (
    <article className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
      <div className="flex items-start gap-3">
        <span
          className={cn(
            "mt-1 size-2.5 shrink-0 rounded-full",
            personalDotClass(event.calendar_color)
          )}
        />
        <div className="min-w-0 flex-1">
          <h3 className="text-pretty text-sm font-medium text-slate-100">{event.title}</h3>
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-2 text-xs text-slate-500">
            <span className="flex items-center gap-1.5">
              <Clock size={13} />{" "}
              {event.all_day
                ? "Dia todo"
                : new Date(event.starts_at).toLocaleTimeString("pt-BR", {
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
            </span>
            {event.location && (
              <span className="flex min-w-0 items-center gap-1.5">
                <MapPin size={13} />
                <span className="truncate">{event.location}</span>
              </span>
            )}
          </div>
          <p className="mt-2 text-xs text-slate-600">{event.calendar_name}</p>
        </div>
      </div>
    </article>
  );
}
