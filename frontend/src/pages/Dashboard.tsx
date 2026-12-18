import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  ListTodo,
  Play,
  RefreshCw,
} from "lucide-react";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { cn } from "../lib/cn";
import { personalDotClass } from "../lib/personalColors";
import { CalendarGrid, localDateKey, monthRange } from "../components/personal/CalendarGrid";
import { CommandPanel, PanelEmpty, PanelError, PanelSkeleton } from "../components/ui/CommandPanel";
import { CockpitCommandField } from "../components/cockpit/CockpitCommandField";
import { CockpitCardPreferences } from "../components/cockpit/CockpitCardPreferences";
import { AgendaTodayCard } from "../components/cockpit/AgendaTodayCard";
import { WeatherAlertsCard } from "../components/cockpit/WeatherAlertsCard";
import { HealthCard } from "../components/cockpit/HealthCard";
import { MorningBriefingCard } from "../components/cockpit/MorningBriefingCard";
import { AgoraCard } from "../components/cockpit/AgoraCard";
import { RadarIaPanel } from "../components/cockpit/RadarIaPanel";
import { ToolShortcutBar } from "../components/cockpit/ToolShortcutBar";
import { useCockpitCards, type CockpitCardId } from "../config/cockpitCards";

const PRIORITY_ORDER = { high: 0, medium: 1, low: 2 } as const;

function greeting() {
  const hour = new Date().getHours();
  if (hour < 12) return "Bom dia";
  if (hour < 18) return "Boa tarde";
  return "Boa noite";
}

function shortTime(value: string, allDay = false) {
  if (allDay) return "Dia todo";
  return new Date(value).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
}

function RefreshButton({
  label,
  busy,
  onClick,
}: {
  label: string;
  busy: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={busy}
      aria-label={`Atualizar ${label}`}
      className="grid size-8 place-items-center rounded-lg text-slate-500 hover:bg-slate-900 hover:text-slate-100 disabled:opacity-40"
    >
      <RefreshCw size={14} className={busy ? "animate-spin" : ""} />
    </button>
  );
}

export function Dashboard() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [month, setMonth] = useState(() => new Date());
  const [selectedDate, setSelectedDate] = useState(() => new Date());
  const cockpitCards = useCockpitCards();
  const range = monthRange(month);

  const tasks = useQuery({ queryKey: ["tasks"], queryFn: () => api.listTasks() });
  const summary = useQuery({
    queryKey: ["personal-summary"],
    queryFn: api.personalSummary,
    retry: false,
  });
  const briefings = useQuery({ queryKey: ["briefings"], queryFn: api.listBriefings, retry: false });
  const latestBriefingId = briefings.data?.[0]?.id;
  const latestBriefing = useQuery({
    queryKey: ["briefing", latestBriefingId],
    queryFn: () => api.getBriefing(latestBriefingId!),
    enabled: Boolean(latestBriefingId),
    retry: false,
  });
  const calendar = useQuery({
    queryKey: ["personal-calendar", range.start, range.end],
    queryFn: () => api.listCalendar(range),
    retry: false,
  });

  const openTasks = useMemo(
    () =>
      (tasks.data ?? [])
        .filter((task) => task.status === "open")
        .sort((left, right) => PRIORITY_ORDER[left.priority] - PRIORITY_ORDER[right.priority]),
    [tasks.data]
  );
  const selectedEvents = (calendar.data ?? []).filter(
    (event) => localDateKey(new Date(event.starts_at)) === localDateKey(selectedDate)
  );

  async function refreshDashboard() {
    await queryClient.invalidateQueries();
  }

  function changeMonth(offset: number) {
    const next = new Date(month.getFullYear(), month.getMonth() + offset, 1);
    setMonth(next);
    setSelectedDate(next);
  }

  function cardSlot(id: CockpitCardId) {
    const highlighted = cockpitCards.preferences.highlighted.includes(id);
    return {
      style: { order: cockpitCards.orderById[id] },
      "data-cockpit-card": id,
      className: cn("xl:col-span-6", highlighted && "rounded-2xl ring-1 ring-cyan-400/30"),
    };
  }

  return (
    <div className="design-page-cockpit space-y-6">
      <header className="flex flex-col justify-between gap-4 xl:flex-row xl:items-end">
        <div>
          <p className="mb-2 text-sm font-medium text-cyan-300">Cockpit pessoal</p>
          <h1 className="text-balance text-3xl font-semibold text-slate-50">
            {greeting()}
            {user?.name ? `, ${user.name}` : ""}.
          </h1>
          <p className="mt-2 max-w-2xl text-pretty text-sm text-slate-400">
            Agenda, tarefas, Radar IA e briefing reunidos em um único campo de comando.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <CockpitCardPreferences
            cards={cockpitCards.cards}
            order={cockpitCards.preferences.order}
            highlighted={cockpitCards.preferences.highlighted}
            onMove={cockpitCards.move}
            onHighlight={cockpitCards.toggleHighlight}
            onReset={cockpitCards.reset}
          />
          <button
            type="button"
            onClick={() => void refreshDashboard()}
            aria-label="Atualizar painel"
            className="grid size-10 place-items-center rounded-lg border border-slate-700 text-slate-400 hover:border-slate-600 hover:text-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
          >
            <RefreshCw size={16} />
          </button>
        </div>
      </header>

      <CockpitCommandField />
      <ToolShortcutBar />

      <div className="design-cockpit-grid grid grid-cols-1 gap-4 xl:grid-cols-12">
        <div {...cardSlot("radar-ia")}>
          <RadarIaPanel />
        </div>

        <div {...cardSlot("briefing")}>
          <CommandPanel
            title="Briefing do dia"
            eyebrow="Orquestração acompanhada"
            icon={Play}
            updatedAt={Math.max(briefings.dataUpdatedAt, latestBriefing.dataUpdatedAt)}
            action={
              <RefreshButton
                label="briefing"
                busy={briefings.isFetching || latestBriefing.isFetching}
                onClick={() => {
                  void briefings.refetch();
                  if (latestBriefingId) void latestBriefing.refetch();
                }}
              />
            }
          >
            {(briefings.isLoading || latestBriefing.isLoading) && <PanelSkeleton rows={5} />}
            {!briefings.isLoading && briefings.error && (
              <PanelError message={briefings.error.message} />
            )}
            {!latestBriefing.isLoading && latestBriefing.error && (
              <PanelError message={latestBriefing.error.message} />
            )}
            {latestBriefing.data && (
              <div>
                <div className="mb-4 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                  <span className="rounded-full border border-slate-800 px-2 py-1">
                    {latestBriefing.data.status}
                  </span>
                  <span>{latestBriefing.data.messages.length} especialistas consultados</span>
                </div>
                <p className="line-clamp-[10] whitespace-pre-line text-pretty text-sm leading-6 text-slate-300">
                  {latestBriefing.data.consolidation ||
                    latestBriefing.data.messages[0]?.summary ||
                    "Briefing ainda sem consolidação."}
                </p>
              </div>
            )}
            {!briefings.isLoading && !latestBriefing.data && !briefings.error && (
              <PanelEmpty>Nenhum briefing foi executado ainda.</PanelEmpty>
            )}
          </CommandPanel>
        </div>

        <div {...cardSlot("calendar")}>
          <CommandPanel
            title={month.toLocaleDateString("pt-BR", { month: "long", year: "numeric" })}
            eyebrow="Agenda integrada"
            icon={CalendarDays}
            updatedAt={calendar.dataUpdatedAt}
            action={
              <div className="flex items-center gap-1">
                <RefreshButton
                  label="agenda"
                  busy={calendar.isFetching}
                  onClick={() => {
                    void calendar.refetch();
                  }}
                />
                <button
                  type="button"
                  aria-label="Mês anterior"
                  onClick={() => changeMonth(-1)}
                  className="grid size-8 place-items-center rounded-lg text-slate-400 hover:bg-slate-900 hover:text-slate-100"
                >
                  <ChevronLeft size={16} />
                </button>
                <button
                  type="button"
                  aria-label="Próximo mês"
                  onClick={() => changeMonth(1)}
                  className="grid size-8 place-items-center rounded-lg text-slate-400 hover:bg-slate-900 hover:text-slate-100"
                >
                  <ChevronRight size={16} />
                </button>
              </div>
            }
          >
            {calendar.isLoading && <PanelSkeleton rows={6} />}
            {!calendar.isLoading && calendar.error && (
              <PanelError message={calendar.error.message} />
            )}
            {!calendar.isLoading && !calendar.error && (
              <>
                <CalendarGrid
                  compact
                  month={month}
                  selectedDate={selectedDate}
                  events={calendar.data ?? []}
                  onSelectDate={setSelectedDate}
                />
                <div className="mt-4 border-t border-slate-800 pt-4">
                  <div className="mb-2 flex items-center justify-between text-xs text-slate-500">
                    <span>
                      {selectedDate.toLocaleDateString("pt-BR", {
                        weekday: "long",
                        day: "numeric",
                      })}
                    </span>
                    <Link to="/calendar" className="text-cyan-300 hover:text-cyan-200">
                      Agenda completa
                    </Link>
                  </div>
                  {selectedEvents.length ? (
                    <div className="space-y-2">
                      {selectedEvents.slice(0, 3).map((event) => (
                        <div
                          key={event.id}
                          className="flex items-center gap-3 rounded-lg bg-slate-900/70 px-3 py-2"
                        >
                          <span
                            className={cn(
                              "size-2 shrink-0 rounded-full",
                              personalDotClass(event.calendar_color)
                            )}
                          />
                          <span className="min-w-0 flex-1 truncate text-xs text-slate-300">
                            {event.title}
                          </span>
                          <span className="shrink-0 text-xs tabular-nums text-slate-500">
                            {shortTime(event.starts_at, event.all_day)}
                          </span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-xs text-slate-600">
                      Nenhum compromisso para o dia selecionado.
                    </p>
                  )}
                </div>
              </>
            )}
          </CommandPanel>
        </div>

        <div {...cardSlot("agenda-outlook")}>
          <AgendaTodayCard className="h-full" />
        </div>

        <div {...cardSlot("weather")}>
          <WeatherAlertsCard className="h-full" />
        </div>

        <div {...cardSlot("health")}>
          <HealthCard className="h-full" />
        </div>

        <div {...cardSlot("morning-briefing")}>
          <MorningBriefingCard className="h-full" />
        </div>

        <div {...cardSlot("agora")}>
          <AgoraCard className="h-full" />
        </div>

        <div {...cardSlot("tasks")}>
          <CommandPanel
            title="Tarefas"
            eyebrow="Foco do dia"
            icon={ListTodo}
            updatedAt={tasks.dataUpdatedAt}
            action={
              <RefreshButton
                label="tarefas"
                busy={tasks.isFetching}
                onClick={() => {
                  void tasks.refetch();
                }}
              />
            }
          >
            {tasks.isLoading && <PanelSkeleton />}
            {!tasks.isLoading && tasks.error && <PanelError message={tasks.error.message} />}
            {!tasks.isLoading && !tasks.error && (
              <>
                <div className="grid grid-cols-2 gap-2 border-b border-slate-800 pb-4 text-center">
                  <Metric label="Abertas" value={openTasks.length} />
                  <Metric label="Agenda" value={summary.data?.next_event ? 1 : 0} />
                </div>
                <div className="mt-4 space-y-3">
                  {openTasks.slice(0, 5).map((task) => (
                    <div key={task.id} className="flex items-start gap-3">
                      <span
                        className={cn(
                          "mt-1.5 size-2 shrink-0 rounded-full",
                          task.priority === "high"
                            ? "bg-rose-400"
                            : task.priority === "medium"
                              ? "bg-amber-400"
                              : "bg-sky-400"
                        )}
                      />
                      <div className="min-w-0">
                        <p className="truncate text-sm text-slate-200">{task.title}</p>
                        <p className="truncate text-xs text-slate-600">
                          {task.project_name || "Sem projeto"}
                        </p>
                      </div>
                    </div>
                  ))}
                  {!tasks.isLoading && !openTasks.length && (
                    <p className="text-sm text-slate-500">Nenhuma tarefa aberta.</p>
                  )}
                </div>
                <Link
                  to="/tasks"
                  className="mt-5 inline-flex items-center gap-1 text-sm text-cyan-300 hover:text-cyan-200"
                >
                  Organizar tarefas <ArrowRight size={14} />
                </Link>
              </>
            )}
          </CommandPanel>
        </div>
      </div>

      <nav
        aria-label="Atalhos operacionais"
        className="flex flex-wrap gap-x-5 gap-y-2 border-t border-slate-800 pt-4 text-sm"
      >
        <Link to="/projects" className="text-slate-400 hover:text-cyan-200">
          Projetos
        </Link>
        <Link to="/memories" className="text-slate-400 hover:text-cyan-200">
          Second Brain
        </Link>
        <Link to="/agents" className="text-slate-400 hover:text-cyan-200">
          Agentes
        </Link>
      </nav>
    </div>
  );
}

function Metric({ label, value }: { label: string; value: number }) {
  return (
    <div>
      <div className="text-2xl font-semibold tabular-nums text-slate-100">{value}</div>
      <div className="mt-1 text-xs text-slate-600">{label}</div>
    </div>
  );
}
