import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import Markdown from "react-markdown";
import { api } from "../lib/api";

export function ReportsPage() {
  const briefings = useQuery({ queryKey: ["briefings"], queryFn: api.listBriefings });
  const [reportId, setReportId] = useState<string | null>(null);

  const daily = useQuery({ queryKey: ["report", "daily"], queryFn: api.dailyReport, retry: false });
  const selected = useQuery({
    queryKey: ["report", reportId],
    queryFn: () => api.getReport(reportId!),
    enabled: !!reportId,
  });

  const report = selected.data ?? daily.data;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold">Relatórios</h1>
        <p className="text-neutral-400 text-sm">Histórico de briefings e relatório diário.</p>
      </header>

      <div className="grid md:grid-cols-[260px_1fr] gap-6">
        <aside className="space-y-2">
          <button
            onClick={() => setReportId(null)}
            className="w-full text-left text-sm rounded-lg px-3 py-2 bg-neutral-900/60 ring-1 ring-neutral-800 hover:ring-sky-600"
          >
            Relatório de hoje
          </button>
          <div className="text-xs text-neutral-500 px-1 pt-2">Briefings recentes</div>
          {briefings.data?.map((b) => (
            <button
              key={b.id}
              onClick={() => b.id && setReportId(null)}
              className="w-full text-left text-xs rounded-lg px-3 py-2 bg-neutral-900/40 ring-1 ring-neutral-800/60 hover:ring-neutral-700"
            >
              <div className="flex justify-between">
                <span>{new Date(b.started_at).toLocaleString("pt-BR")}</span>
                <span className={b.status === "completed" ? "text-emerald-400" : "text-amber-400"}>
                  {b.status}
                </span>
              </div>
            </button>
          ))}
        </aside>

        <article className="rounded-2xl border border-neutral-800 bg-neutral-900/40 p-6 min-h-[300px]">
          {report ? (
            <div className="prose prose-invert prose-sm max-w-none prose-headings:text-sky-300 prose-strong:text-neutral-200">
              <Markdown>{report.markdown}</Markdown>
            </div>
          ) : (
            <p className="text-neutral-500 text-sm">
              Nenhum relatório ainda. Rode um briefing para gerar o relatório do dia.
            </p>
          )}
        </article>
      </div>
    </div>
  );
}
