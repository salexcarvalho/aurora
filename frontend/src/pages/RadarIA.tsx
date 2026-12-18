import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { Lightbulb, Satellite, TrendingUp, Eye } from "lucide-react";
import { api } from "../lib/api";
import type { RadarItem } from "../types";
import { CommandPanel, PanelEmpty, PanelError, PanelSkeleton } from "../components/ui/CommandPanel";
import {
  CategoryBadge,
  ImpactBadge,
  RadarSourceLinks,
  formatRadarDate,
} from "../components/cockpit/RadarIaBadges";

function formatGeneratedAt(value: string | null) {
  if (!value) return null;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function RadarItemCard({ item, index }: { item: RadarItem; index: number }) {
  const tags = [...item.companies, ...item.relevance.map((entry) => `→ ${entry}`)];
  return (
    <article className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
      <div className="flex items-start gap-3">
        <span className="mt-0.5 shrink-0 font-mono text-sm tabular-nums text-cyan-300">
          {String(item.rank ?? index + 1).padStart(2, "0")}
        </span>
        <div className="min-w-0 flex-1 space-y-2">
          <h2 className="text-pretty text-sm font-semibold leading-6 text-slate-100">
            {item.title}
          </h2>
          <div className="flex flex-wrap gap-1.5">
            <ImpactBadge impact={item.impact} />
            <CategoryBadge category={item.category} />
            {item.published_at && (
              <span className="text-[11px] tabular-nums text-slate-500">
                {formatRadarDate(item.published_at)}
              </span>
            )}
          </div>
          {item.summary && (
            <p className="text-pretty text-sm leading-6 text-slate-300">{item.summary}</p>
          )}
          {item.why_it_matters && (
            <p className="text-pretty text-xs leading-5 text-slate-400">
              <span className="font-medium text-cyan-200/80">Por que importa: </span>
              {item.why_it_matters}
            </p>
          )}
          {tags.length > 0 && <p className="text-[11px] text-slate-500">{tags.join(" · ")}</p>}
          <RadarSourceLinks sources={item.sources} />
        </div>
      </div>
    </article>
  );
}

function BulletList({ entries }: { entries: string[] }) {
  return (
    <ul className="space-y-2">
      {entries.map((entry, index) => (
        <li key={`${index}-${entry}`} className="flex gap-2 text-sm leading-6 text-slate-300">
          <span className="mt-2.5 size-1.5 shrink-0 rounded-full bg-cyan-400/70" />
          <span className="text-pretty">{entry}</span>
        </li>
      ))}
    </ul>
  );
}

export function RadarIAPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const selectedDate = searchParams.get("date");

  const history = useQuery({
    queryKey: ["radar-ia", "reports"],
    queryFn: () => api.listRadarReports(60),
  });
  const report = useQuery({
    queryKey: ["radar-ia", "report", selectedDate ?? "latest"],
    queryFn: () => (selectedDate ? api.getRadarReport(selectedDate) : api.getRadarLatest()),
    retry: false,
  });

  const data = report.data ?? null;
  const currentDate = selectedDate ?? data?.date ?? "";
  const generatedAt = formatGeneratedAt(data?.generated_at ?? null);

  function selectDate(value: string) {
    setSearchParams(value ? { date: value } : {});
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
        <div>
          <p className="mb-2 text-sm font-medium text-cyan-300">Relatório diário · 07:15</p>
          <h1 className="flex items-center gap-3 text-balance text-3xl font-semibold text-slate-50">
            <Satellite className="text-cyan-300" /> Radar IA
          </h1>
          <p className="mt-2 text-pretty text-sm text-slate-400">
            Lançamentos, mercado, pesquisa e regulação de IA com curadoria diária.
          </p>
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="radar-ia-date" className="text-xs text-slate-500">
            Histórico
          </label>
          <select
            id="radar-ia-date"
            value={currentDate}
            onChange={(event) => selectDate(event.target.value)}
            disabled={!history.data?.length}
            className="min-h-10 min-w-56 rounded-lg border border-slate-700 bg-slate-900 px-3 text-sm text-slate-100 focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/20 disabled:opacity-50"
          >
            {!history.data?.some((entry) => entry.date === currentDate) && (
              <option value={currentDate}>
                {currentDate ? formatRadarDate(currentDate) : "Sem relatórios"}
              </option>
            )}
            {(history.data ?? []).map((entry) => (
              <option key={entry.date} value={entry.date}>
                {formatRadarDate(entry.date)} · {entry.items_count} itens
              </option>
            ))}
          </select>
        </div>
      </header>

      {history.isError && (
        <PanelError message={`Histórico indisponível: ${history.error.message}`} />
      )}

      {report.isLoading && (
        <CommandPanel title="Carregando relatório">
          <PanelSkeleton rows={8} />
        </CommandPanel>
      )}

      {report.isError && (
        <PanelError message={`Não foi possível carregar o relatório: ${report.error.message}`} />
      )}

      {report.isSuccess && !data && (
        <PanelEmpty>Primeiro relatório chega amanhã às 07:15</PanelEmpty>
      )}

      {data && (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_22rem]">
          <CommandPanel
            title={`Radar IA · ${formatRadarDate(data.date)}`}
            eyebrow={generatedAt ? `Gerado em ${generatedAt}` : undefined}
            icon={Satellite}
            contentClassName="space-y-4"
          >
            {data.headline && (
              <p className="text-pretty text-base leading-7 text-slate-200">{data.headline}</p>
            )}
            <div className="space-y-3">
              {data.items.map((item, index) => (
                <RadarItemCard
                  key={`${item.rank ?? index}-${item.title}`}
                  item={item}
                  index={index}
                />
              ))}
              {!data.items.length && <PanelEmpty>Relatório sem itens nesta data.</PanelEmpty>}
            </div>
          </CommandPanel>

          <div className="space-y-4">
            <CommandPanel title="Pulso do mercado" icon={TrendingUp}>
              {data.market_pulse.length ? (
                <BulletList entries={data.market_pulse} />
              ) : (
                <p className="text-sm text-slate-500">Sem destaques de mercado.</p>
              )}
            </CommandPanel>
            <CommandPanel title="Watchlist" icon={Eye}>
              {data.watchlist.length ? (
                <BulletList entries={data.watchlist} />
              ) : (
                <p className="text-sm text-slate-500">Nada para acompanhar por enquanto.</p>
              )}
            </CommandPanel>
            <CommandPanel title="Ângulo de conteúdo" eyebrow="@exemplo.ai" icon={Lightbulb}>
              {data.content_angle ? (
                <p className="text-pretty text-sm leading-6 text-slate-300">{data.content_angle}</p>
              ) : (
                <p className="text-sm text-slate-500">Sem sugestão de post hoje.</p>
              )}
            </CommandPanel>
          </div>
        </div>
      )}
    </div>
  );
}
