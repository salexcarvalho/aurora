import { Moon, Sun, Sunrise } from "lucide-react";
import type { ReactNode } from "react";
import { clockTime, safeUrl, shortDateTime } from "../../lib/auroraFormat";
import { useAuroraMorningBriefing } from "../../lib/useAurora";
import { HudCard } from "../hud/HudCard";
import type {
  AuroraBriefingAgenda,
  AuroraBriefingAzure,
  AuroraBriefingBusiness,
  AuroraBriefingMeeting,
  AuroraBriefingMeetings,
  AuroraBriefingProjects,
  AuroraBriefingRadar,
  AuroraBriefingSection,
  AuroraBriefingTasks,
  AuroraBriefingUptime,
  AuroraBriefingWeather,
  AuroraBusinessMetric,
  AuroraBusinessSource,
  AuroraCiAlert,
  AuroraMorningBriefing,
  AuroraPeriod,
} from "../../types/aurora";

const PERIOD_TITLE: Record<AuroraPeriod, string> = {
  morning: "Bom dia",
  afternoon: "Boa tarde",
  night: "Boa noite",
};
const PERIOD_ICON = { morning: Sunrise, afternoon: Sun, night: Moon } as const;
const MUTED = "text-slate-400";
const MUTED_XS = "text-xs text-slate-400";
const MEETING_KIND_LABEL = { daily: "Daily", retro: "Retro", regular: "" } as const;

const decimal = (value: number) => value.toLocaleString("pt-BR", { maximumFractionDigits: 1 });

function plural(count: number, singular: string, many: string): string {
  return `${count} ${count === 1 ? singular : many}`;
}

function Tile({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="rounded-md border border-slate-700/50 bg-slate-900/50 px-3 py-2">
      <p className="text-[10px] uppercase tracking-[0.14em] text-slate-400">{label}</p>
      <div className="mt-0.5 text-sm text-slate-100">{children}</div>
    </div>
  );
}

function Unavailable() {
  return <span className="text-xs text-slate-500">Indisponível</span>;
}

/** Renderiza a seção ou "Indisponível" quando a fonte falhou no backend. */
function Section<T>({
  label,
  section,
  children,
}: {
  label: string;
  section: AuroraBriefingSection<T>;
  children: (data: T) => ReactNode;
}) {
  return <Tile label={label}>{section.available ? children(section) : <Unavailable />}</Tile>;
}

function AgendaTiles({ section }: { section: AuroraBriefingSection<AuroraBriefingAgenda> }) {
  const first = section.available ? section.first_meeting : null;
  return (
    <>
      <Section label="Reuniões" section={section}>
        {(agenda) => (
          <>
            <span className="font-semibold tabular-nums">{agenda.total}</span>
            {agenda.conflicts > 0 && (
              <span className="ml-2 text-xs text-amber-300">
                {plural(agenda.conflicts, "conflito", "conflitos")}
              </span>
            )}
          </>
        )}
      </Section>
      <Section label="Horas ocupadas" section={section}>
        {(agenda) => <span className="tabular-nums">{decimal(agenda.busy_hours)} h</span>}
      </Section>
      <Section label="Primeira reunião" section={section}>
        {() =>
          first ? (
            <span className="block truncate" title={first.title}>
              <span className="tabular-nums">{clockTime(first.start)}</span> · {first.title}
            </span>
          ) : (
            <span className={MUTED}>Sem reuniões</span>
          )
        }
      </Section>
    </>
  );
}

/** Agora, quando há leitura; amanhã (noite) só traz a previsão do dia. */
function weatherHeadline(weather: AuroraBriefingWeather): string {
  if (weather.current) {
    return `${weather.current.description}, ${decimal(weather.current.temperature_c)} °C`;
  }
  return weather.today?.description ?? "Sem leitura atual";
}

function RainLine({ rain }: { rain: NonNullable<AuroraBriefingWeather["rain"]> }) {
  if (!rain.will_rain) return <p className={MUTED_XS}>Sem previsão de chuva</p>;
  const chance = rain.prob_max === null ? "" : ` (até ${rain.prob_max}%)`;
  const periods = rain.periods.length > 0 ? `: ${rain.periods.join(", ")}` : "";
  return <p className="text-xs text-sky-300">{`Chuva prevista${chance}${periods}`}</p>;
}

function WeatherTile({ section }: { section: AuroraBriefingSection<AuroraBriefingWeather> }) {
  return (
    <Section label="Clima" section={section}>
      {(weather) => (
        <>
          <p>{weatherHeadline(weather)}</p>
          {weather.today && (
            <p className={MUTED_XS}>
              {decimal(weather.today.t_min)}–{decimal(weather.today.t_max)} °C
            </p>
          )}
          {weather.has_yellow_alert && (
            <p
              data-testid="yellow-alert"
              className="mt-1 inline-block rounded-full border border-amber-400/40 bg-amber-400/15 px-2 py-0.5 text-[11px] font-semibold text-amber-200"
            >
              Alerta amarelo
            </p>
          )}
          {weather.rain && <RainLine rain={weather.rain} />}
          {weather.alerts.length > 0 && (
            <p className="text-xs text-amber-300">
              {plural(weather.alerts.length, "alerta ativo", "alertas ativos")}:{" "}
              {weather.alerts.map((alert) => alert.event).join(", ")}
            </p>
          )}
        </>
      )}
    </Section>
  );
}

function UptimeTile({ section }: { section: AuroraBriefingSection<AuroraBriefingUptime> }) {
  return (
    <Section label="Incidentes" section={section}>
      {(uptime) =>
        uptime.open_incidents.length === 0 ? (
          <span className="text-emerald-300">Nenhum aberto</span>
        ) : (
          <ul className="space-y-0.5 text-xs text-rose-200">
            {uptime.open_incidents.map((incident) => (
              <li key={incident.name}>
                {incident.name} · desde {shortDateTime(incident.started_at)}
              </li>
            ))}
          </ul>
        )
      }
    </Section>
  );
}

function TasksTile({ section }: { section: AuroraBriefingSection<AuroraBriefingTasks> }) {
  return (
    <Section label="Tarefas abertas" section={section}>
      {(tasks) => (
        <>
          <span className="font-semibold tabular-nums">{tasks.open}</span>
          {tasks.overdue > 0 && (
            <span className="ml-2 text-xs text-amber-300">
              {plural(tasks.overdue, "atrasada", "atrasadas")}
            </span>
          )}
        </>
      )}
    </Section>
  );
}

function RadarList({ section }: { section: AuroraBriefingSection<AuroraBriefingRadar> }) {
  return (
    <Section label="Radar IA" section={section}>
      {(radar) =>
        radar.top.length === 0 ? (
          <span className={MUTED}>Sem itens</span>
        ) : (
          <>
            {!radar.is_today && (
              <p className="mb-1 text-[11px] text-slate-500">
                Último relatório: {shortDateTime(radar.date)}
              </p>
            )}
            <ol aria-label="Top 3 do Radar IA" className="list-decimal space-y-0.5 pl-4 text-xs">
              {radar.top.map((item) => (
                <li key={item.title}>{item.title}</li>
              ))}
            </ol>
          </>
        )
      }
    </Section>
  );
}

function AzureItems({ items }: { items: NonNullable<AuroraBriefingAzure["items"]> }) {
  return (
    <ul aria-label="Itens do Azure DevOps" className="space-y-1 text-xs">
      {items.map((item) => {
        // URL vem de fonte externa: só http(s) vira link.
        const href = safeUrl(item.url);
        return (
          <li key={item.id}>
            <span className="tabular-nums text-slate-400">#{item.id}</span>{" "}
            {href ? (
              <a
                href={href}
                target="_blank"
                rel="noopener noreferrer"
                className="text-cyan-200 underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80"
              >
                {item.title}
              </a>
            ) : (
              item.title
            )}
            <span className="text-slate-500">
              {" "}
              · {item.state} · {item.project}
              {item.due ? ` · prazo ${shortDateTime(item.due)}` : ""}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function AzureTile({ azure }: { azure: AuroraBriefingAzure }) {
  const items = azure.items ?? [];
  if (!azure.available) {
    return (
      <Tile label="Azure DevOps">
        <Unavailable />
      </Tile>
    );
  }
  return (
    <Tile label="Azure DevOps">
      {!azure.configured && <span className={MUTED_XS}>Não configurado</span>}
      {azure.configured && azure.error && (
        <span className="text-xs text-amber-300">Indisponível: {azure.error}</span>
      )}
      {azure.configured && !azure.error && items.length === 0 && (
        <span className={MUTED}>Nada pendente</span>
      )}
      {azure.configured && !azure.error && items.length > 0 && <AzureItems items={items} />}
    </Tile>
  );
}

/** Reunião regular, online e sem gravação; daily/retro nunca geram o aviso. */
export function warnsNoRecording(meeting: AuroraBriefingMeeting): boolean {
  return meeting.kind === "regular" && meeting.online && meeting.recording === false;
}

function RecordingBadge({ meeting }: { meeting: AuroraBriefingMeeting }) {
  const kindLabel = MEETING_KIND_LABEL[meeting.kind];
  if (warnsNoRecording(meeting)) {
    return (
      <span className="ml-1 rounded-full border border-amber-400/40 bg-amber-400/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-200">
        não vai gravar
      </span>
    );
  }
  if (meeting.recording === true) {
    return <span className="ml-1 text-[10px] text-emerald-300">vai gravar</span>;
  }
  return kindLabel ? <span className="ml-1 text-[10px] text-slate-500">{kindLabel}</span> : null;
}

function MeetingsTile({ meetings }: { meetings: AuroraBriefingMeetings }) {
  const rows = meetings.meetings ?? [];
  if (!meetings.available && rows.length === 0 && !meetings.reason) {
    return (
      <Tile label="Gravação das reuniões">
        <Unavailable />
      </Tile>
    );
  }
  const warnings = rows.filter(warnsNoRecording).length;
  return (
    <Tile label="Gravação das reuniões">
      {!meetings.available && (
        <p role="status" className="mb-1 text-xs text-amber-300">
          meeting-bot indisponível{meetings.reason ? `: ${meetings.reason}` : ""}
        </p>
      )}
      {rows.length === 0 && <span className={MUTED}>Sem reuniões</span>}
      {warnings > 0 && (
        <p role="status" className="mb-1 text-xs text-amber-300">
          {plural(warnings, "reunião não vai gravar", "reuniões não vão gravar")}
        </p>
      )}
      {rows.length > 0 && (
        <ul aria-label="Reuniões e gravação" className="space-y-0.5 text-xs">
          {rows.map((meeting) => (
            <li key={meeting.id ?? `${meeting.start}-${meeting.title}`}>
              <span className="tabular-nums text-slate-400">{clockTime(meeting.start)}</span>{" "}
              {meeting.title}
              <RecordingBadge meeting={meeting} />
            </li>
          ))}
        </ul>
      )}
    </Tile>
  );
}

const CI_KIND_LABEL = { deploy: "Deploy", ci: "CI" } as const;
const LINK_CLASS =
  "text-cyan-200 underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80";
const brl = (value: number) =>
  value.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });

function CiAlertLine({ alert }: { alert: AuroraCiAlert }) {
  // A URL vem do GitHub via backend: só http(s) vira link.
  const href = safeUrl(alert.url);
  const text = `${CI_KIND_LABEL[alert.kind]} "${alert.workflow}" falhou nas ${alert.failures} últimas execuções`;
  return (
    <p role="status" className="text-amber-300">
      {href ? (
        <a href={href} target="_blank" rel="noopener noreferrer" className={LINK_CLASS}>
          {text}
        </a>
      ) : (
        text
      )}
    </p>
  );
}

function ProjectsTile({ projects }: { projects: AuroraBriefingProjects }) {
  const top = projects.top ?? [];
  if (!projects.available) {
    return (
      <Tile label="Projetos">
        <Unavailable />
      </Tile>
    );
  }
  return (
    <Tile label="Projetos">
      {top.length === 0 ? (
        <span className={MUTED}>Sem sugestões</span>
      ) : (
        <ul aria-label="Sugestões de projetos" className="space-y-1 text-xs">
          {top.map((project) => {
            const hint = project.restricted ? null : (project.suggestion ?? project.next_action);
            return (
              <li key={project.name}>
                <span className="font-medium text-slate-100">{project.name}</span>
                {hint && <span className="text-slate-400"> · {hint}</span>}
                {(project.ci_alerts ?? []).map((alert) => (
                  <CiAlertLine key={`${alert.kind}-${alert.workflow}`} alert={alert} />
                ))}
                {project.ci_error && <p className="text-slate-500">CI indisponível</p>}
              </li>
            );
          })}
        </ul>
      )}
    </Tile>
  );
}

function metricValue(metric: AuroraBusinessMetric): string {
  return metric.unit === "BRL" ? brl(metric.value) : metric.value.toLocaleString("pt-BR");
}

function DeltaBadge({ delta }: { delta: number | null }) {
  if (delta === null) return null;
  const text = `${delta > 0 ? "+" : ""}${decimal(delta)}%`;
  const tone = delta < 0 ? "text-rose-300" : "text-emerald-300";
  return (
    <span className={`ml-1 text-[11px] tabular-nums ${tone}`} aria-label={`variação de ${text}`}>
      {text}
    </span>
  );
}

function BusinessSource({ source }: { source: AuroraBusinessSource }) {
  return (
    <li>
      <p className="font-medium text-slate-100">
        {source.name}
        {source.stale && (
          <span className="ml-1 rounded-full border border-amber-400/40 bg-amber-400/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-200">
            dado desatualizado
          </span>
        )}
      </p>
      {source.error && <p className="text-amber-300">Indisponível: {source.error}</p>}
      {source.metrics.length > 0 && (
        <ul aria-label={`Métricas de ${source.name}`} className="space-y-0.5">
          {source.metrics.map((metric) => (
            <li key={metric.key}>
              <span className="text-slate-400">{metric.label}: </span>
              <span className="tabular-nums">{metricValue(metric)}</span>
              <DeltaBadge delta={metric.delta_pct} />
            </li>
          ))}
        </ul>
      )}
      {source.warnings.map((warning) => (
        <p key={warning} className="text-amber-300">
          Aviso: {warning}
        </p>
      ))}
      {source.as_of && (
        <p className="text-[11px] text-slate-500">dados de {shortDateTime(source.as_of)}</p>
      )}
    </li>
  );
}

function BusinessTile({ business }: { business: AuroraBriefingBusiness }) {
  const sources = business.sources ?? [];
  if (!business.available) {
    return (
      <Tile label="Negócio">
        <Unavailable />
      </Tile>
    );
  }
  return (
    <Tile label="Negócio">
      {sources.length === 0 ? (
        <span className={MUTED_XS}>Nenhuma fonte configurada</span>
      ) : (
        <ul aria-label="Fontes de métricas de negócio" className="space-y-2 text-xs">
          {sources.map((source) => (
            <BusinessSource key={source.id} source={source} />
          ))}
        </ul>
      )}
    </Tile>
  );
}

/** Corpo do cartão; também usado pelo painel do HUD (voz "Aurora, bom dia"). */
export function MorningBriefingContent({
  briefing,
  compact = false,
}: {
  briefing: AuroraMorningBriefing;
  /** Uma coluna só (drawer estreito do HUD). */
  compact?: boolean;
}) {
  const { sections } = briefing;
  return (
    <div className="space-y-3">
      <p className="text-pretty text-sm leading-6 text-slate-200">{briefing.opening}</p>
      <div className={compact ? "grid gap-2" : "grid gap-2 sm:grid-cols-2"}>
        <AgendaTiles section={sections.agenda} />
        <TasksTile section={sections.tasks} />
        <WeatherTile section={sections.weather} />
        <UptimeTile section={sections.uptime} />
        {sections.meetings && <MeetingsTile meetings={sections.meetings} />}
        {sections.azure_devops && <AzureTile azure={sections.azure_devops} />}
        {sections.business && <BusinessTile business={sections.business} />}
        {sections.projects && <ProjectsTile projects={sections.projects} />}
      </div>
      <RadarList section={sections.radar} />
      <p className="text-[11px] text-slate-500">Gerado às {clockTime(briefing.generated_at)}</p>
    </div>
  );
}

/** Título do cartão pelo período; à noite o conteúdo é o de amanhã. */
export function briefingTitle(briefing?: AuroraMorningBriefing): string {
  const title = PERIOD_TITLE[briefing?.period ?? "morning"];
  return briefing?.scope === "tomorrow" ? `${title} · amanhã` : title;
}

/** Cartão "Bom dia": resumo proativo (agenda, clima, Azure, gravação, projetos, incidentes, Radar IA e tarefas). */
export function MorningBriefingCard({ className }: { className?: string }) {
  const briefing = useAuroraMorningBriefing();

  return (
    <HudCard
      title={briefingTitle(briefing.data)}
      icon={PERIOD_ICON[briefing.data?.period ?? "morning"]}
      className={className}
    >
      {briefing.isLoading && (
        <div className="space-y-2" aria-label="Carregando bom dia">
          {[0, 1, 2].map((row) => (
            <div key={row} className="h-3 animate-pulse rounded bg-slate-800/80" />
          ))}
        </div>
      )}

      {briefing.isError && (
        <p
          role="alert"
          className="rounded-md border border-rose-400/20 bg-rose-500/10 px-3 py-2 text-xs text-rose-100"
        >
          Não foi possível carregar o Bom dia.
          {briefing.error instanceof Error && briefing.error.message
            ? ` ${briefing.error.message}`
            : ""}
        </p>
      )}

      {briefing.data && <MorningBriefingContent briefing={briefing.data} />}
    </HudCard>
  );
}
