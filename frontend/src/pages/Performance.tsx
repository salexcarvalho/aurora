import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { AgentLatency, ModelLatency, ToolLatency } from "../types";

const ms = (value: number) => `${Math.round(value).toLocaleString("pt-BR")} ms`;
const pct = (value: number) => `${Math.round(value * 100)}%`;

function Metric({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-2xl border border-neutral-800 bg-neutral-900/40 p-4">
      <div className="text-[11px] uppercase tracking-[0.2em] text-neutral-500">{label}</div>
      <div className="mt-1 font-mono text-2xl text-sky-300">{value}</div>
      {hint ? <div className="mt-1 text-xs text-neutral-500">{hint}</div> : null}
    </div>
  );
}

function LatencyTable<T>({
  title,
  rows,
  nameOf,
  empty,
  successOf,
}: {
  title: string;
  rows: T[];
  nameOf: (row: T) => string;
  empty: string;
  successOf?: (row: T) => number;
}) {
  return (
    <section className="rounded-2xl border border-neutral-800 bg-neutral-900/40 p-5">
      <h2 className="text-sm font-semibold uppercase tracking-[0.2em] text-neutral-400">{title}</h2>
      {rows.length === 0 ? (
        <p className="mt-3 text-sm text-neutral-500">{empty}</p>
      ) : (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs uppercase tracking-wider text-neutral-500">
                <th className="py-2 pr-4 font-medium">Nome</th>
                <th className="py-2 pr-4 text-right font-medium">Chamadas</th>
                <th className="py-2 pr-4 text-right font-medium">Média</th>
                <th className="py-2 pr-4 text-right font-medium">p50</th>
                <th className="py-2 pr-4 text-right font-medium">p95</th>
                <th className="py-2 pr-4 text-right font-medium">Máx</th>
                {successOf ? <th className="py-2 text-right font-medium">Sucesso</th> : null}
              </tr>
            </thead>
            <tbody className="font-mono text-neutral-300">
              {rows.map((row) => {
                const stats = row as unknown as {
                  count: number;
                  avg_ms: number;
                  p50_ms: number;
                  p95_ms: number;
                  max_ms: number;
                };
                return (
                  <tr key={nameOf(row)} className="border-t border-neutral-800/60">
                    <td className="py-2 pr-4 font-sans text-neutral-200">{nameOf(row)}</td>
                    <td className="py-2 pr-4 text-right">{stats.count}</td>
                    <td className="py-2 pr-4 text-right">{ms(stats.avg_ms)}</td>
                    <td className="py-2 pr-4 text-right">{ms(stats.p50_ms)}</td>
                    <td className="py-2 pr-4 text-right">{ms(stats.p95_ms)}</td>
                    <td className="py-2 pr-4 text-right">{ms(stats.max_ms)}</td>
                    {successOf ? (
                      <td
                        className={`py-2 text-right ${
                          successOf(row) >= 0.99 ? "text-emerald-400" : "text-amber-400"
                        }`}
                      >
                        {pct(successOf(row))}
                      </td>
                    ) : null}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function PerformancePage() {
  const queryClient = useQueryClient();
  const report = useQuery({ queryKey: ["performance", "report"], queryFn: api.performanceReport });

  const reset = useMutation({
    mutationFn: api.resetPerformanceMetrics,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["performance", "report"] }),
  });

  const current = report.data?.current;
  const cache = current?.llm.cache;
  const tokens = current?.llm.tokens;
  const agents: AgentLatency[] = current?.agents ?? [];
  const models: ModelLatency[] = current?.llm.by_model ?? [];
  const tools: ToolLatency[] = current?.tools.by_tool ?? [];

  const slowest = agents.reduce<AgentLatency | null>(
    (worst, agent) => (worst === null || agent.p95_ms > worst.p95_ms ? agent : worst),
    null
  );

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Custos & uso</h1>
          <p className="text-sm text-neutral-400">
            Latência por agente, modelo e ferramenta operacional (Spec 14).
          </p>
        </div>
        <button
          onClick={() => reset.mutate()}
          disabled={reset.isPending}
          className="rounded-lg px-3 py-2 text-xs uppercase tracking-[0.2em] bg-neutral-900/60 ring-1 ring-neutral-800 hover:ring-sky-600 disabled:opacity-50"
        >
          {reset.isPending ? "Limpando…" : "Zerar métricas"}
        </button>
      </header>

      {report.isLoading ? <p className="text-sm text-neutral-500">Carregando métricas…</p> : null}
      {report.isError ? (
        <p className="text-sm text-rose-400">
          Não foi possível carregar o relatório de performance.
        </p>
      ) : null}

      {current ? (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Metric
              label="Cache LLM"
              value={cache ? pct(cache.hit_rate) : "—"}
              hint={cache ? `${cache.hits} hits / ${cache.misses} misses` : undefined}
            />
            <Metric
              label="Custo acumulado"
              value={`US$ ${(current.llm.cost_usd ?? 0).toFixed(4)}`}
              hint="Somatório das chamadas em memória"
            />
            <Metric
              label="Tokens (est.)"
              value={
                tokens ? `${(tokens.input_est + tokens.output_est).toLocaleString("pt-BR")}` : "—"
              }
              hint={tokens ? `${tokens.input_est} in / ${tokens.output_est} out` : undefined}
            />
            <Metric
              label="Agente mais lento (p95)"
              value={slowest ? ms(slowest.p95_ms) : "—"}
              hint={slowest?.agent_id}
            />
          </div>

          <LatencyTable
            title="Por agente"
            rows={agents}
            nameOf={(row) => row.agent_id}
            empty="Nenhum briefing registrado ainda. Rode um briefing para gerar métricas."
          />
          <LatencyTable
            title="Por modelo"
            rows={models}
            nameOf={(row) => row.model}
            successOf={(row) => row.success_rate}
            empty="Nenhuma chamada de LLM registrada."
          />
          <LatencyTable
            title="Por ferramenta operacional"
            rows={tools}
            nameOf={(row) => row.tool_id}
            successOf={(row) => row.success_rate}
            empty="Nenhuma ferramenta operacional executada."
          />
        </>
      ) : null}
    </div>
  );
}
