import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ArrowRight, Satellite } from "lucide-react";
import { api } from "../../lib/api";
import { ROUTES } from "../../config/routes";
import { HudCard } from "../hud/HudCard";
import { CategoryBadge, ImpactBadge, RadarSourceLinks, formatRadarDate } from "./RadarIaBadges";

const TOP_ITEMS = 5;

/** Cartão do cockpit com o último relatório diário do Radar IA. */
export function RadarIaPanel() {
  const latest = useQuery({
    queryKey: ["radar-ia", "latest"],
    queryFn: api.getRadarLatest,
    retry: false,
    staleTime: 5 * 60_000,
  });
  const report = latest.data ?? null;
  const title = report ? `Radar IA · ${formatRadarDate(report.date)}` : "Radar IA";

  return (
    <HudCard
      title={title}
      icon={Satellite}
      action={
        report && (
          <Link
            to={ROUTES.radarIa}
            className="inline-flex min-h-8 items-center gap-1 rounded-md px-2 text-[11px] text-cyan-200 hover:bg-cyan-500/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
          >
            Ver relatório completo <ArrowRight size={12} aria-hidden="true" />
          </Link>
        )
      }
    >
      {latest.isLoading && (
        <div className="space-y-2" aria-label="Carregando Radar IA">
          {[0, 1, 2].map((row) => (
            <div key={row} className="h-3 animate-pulse rounded bg-slate-800/80" />
          ))}
        </div>
      )}

      {latest.isError && (
        <p
          role="alert"
          className="rounded-md border border-rose-400/20 bg-rose-500/10 px-3 py-2 text-xs text-rose-100"
        >
          Não foi possível carregar o Radar IA.
          {latest.error instanceof Error && latest.error.message ? ` ${latest.error.message}` : ""}
        </p>
      )}

      {latest.isSuccess && !report && (
        <p className="rounded-md border border-dashed border-slate-700 px-3 py-4 text-center text-xs text-slate-400">
          Primeiro relatório chega amanhã às 07:15
        </p>
      )}

      {report && (
        <div className="space-y-3">
          {report.headline && (
            <p className="text-pretty text-sm leading-6 text-slate-200">{report.headline}</p>
          )}
          <ol className="grid gap-2 lg:grid-cols-2 2xl:grid-cols-3">
            {report.items.slice(0, TOP_ITEMS).map((item, index) => (
              <li
                key={`${item.rank ?? index}-${item.title}`}
                className="rounded-md border border-slate-700/50 bg-slate-900/50 px-3 py-2 transition hover:border-cyan-300/25"
              >
                <div className="flex items-start gap-2">
                  <span className="mt-0.5 shrink-0 font-mono text-[11px] tabular-nums text-cyan-300/80">
                    {String(item.rank ?? index + 1).padStart(2, "0")}
                  </span>
                  <div className="min-w-0 flex-1 space-y-1.5">
                    <h3 className="text-pretty text-xs font-medium leading-relaxed text-slate-100">
                      {item.title}
                    </h3>
                    <div className="flex flex-wrap gap-1.5">
                      <ImpactBadge impact={item.impact} />
                      <CategoryBadge category={item.category} />
                    </div>
                    {item.why_it_matters && (
                      <p className="line-clamp-2 text-[11px] leading-5 text-slate-400">
                        <span className="text-slate-500">Por que importa: </span>
                        {item.why_it_matters}
                      </p>
                    )}
                    <RadarSourceLinks sources={item.sources} limit={1} />
                  </div>
                </div>
              </li>
            ))}
          </ol>
          {!report.items.length && (
            <p className="text-xs text-slate-500">Relatório sem itens nesta data.</p>
          )}
        </div>
      )}
    </HudCard>
  );
}
