import { useState } from "react";
import { Check, Copy, ExternalLink, FolderOpen, GitBranch, Terminal } from "lucide-react";
import { CommandPanel, PanelEmpty, PanelError, PanelSkeleton } from "../components/ui/CommandPanel";
import { cn } from "../lib/cn";
import { useAuroraRuns } from "../lib/useAurora";
import type { AuroraRun, AuroraRunState } from "../types/aurora";

const TAIL_LINES = 6;
const BADGE = "rounded-full border px-2.5 py-0.5 text-xs font-medium";
const ACTION_BUTTON =
  "inline-flex items-center gap-1.5 rounded-md border border-slate-700 px-2.5 py-1 text-xs text-slate-200 hover:border-cyan-400 focus-visible:outline focus-visible:outline-2 focus-visible:outline-cyan-400";

export const RUN_STATE_META: Record<AuroraRunState, { label: string; className: string }> = {
  dispatched: { label: "Despachado", className: "border-slate-600 bg-slate-800/60 text-slate-200" },
  running: { label: "Rodando", className: "border-sky-500/40 bg-sky-500/10 text-sky-200" },
  asking: { label: "Perguntando", className: "border-amber-500/40 bg-amber-500/10 text-amber-200" },
  done: {
    label: "Concluído",
    className: "border-emerald-500/40 bg-emerald-500/10 text-emerald-200",
  },
  error: { label: "Erro", className: "border-rose-500/40 bg-rose-500/10 text-rose-200" },
};

function formatDate(value: string | null): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Últimas linhas não vazias do terminal; o CSS trunca linhas longas. */
export function tailPreview(run: AuroraRun): string[] {
  const tail = run.last_snapshot?.tail ?? [];
  return tail.filter((line) => line.trim() !== "").slice(-TAIL_LINES);
}

function OrcaPath({ run }: { run: AuroraRun }) {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(run.worktree_path);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div>
      <button
        type="button"
        className={ACTION_BUTTON}
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <FolderOpen size={14} aria-hidden="true" /> Abrir no Orca
      </button>
      {open && (
        <div className="mt-2 space-y-2 rounded-lg border border-slate-800 bg-slate-900/60 p-3 text-xs">
          <p className="text-slate-400">
            No Orca, abra a worktree <span className="text-slate-200">{run.branch}</span>:
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <code className="break-all font-mono text-cyan-200">{run.worktree_path}</code>
            <button type="button" className={ACTION_BUTTON} onClick={copy}>
              {copied ? (
                <Check size={14} aria-hidden="true" />
              ) : (
                <Copy size={14} aria-hidden="true" />
              )}
              {copied ? "Copiado" : "Copiar caminho"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function RunCard({ run }: { run: AuroraRun }) {
  const meta = RUN_STATE_META[run.state];
  const lines = tailPreview(run);

  return (
    <li className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/60 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <span className={cn(BADGE, meta.className)}>{meta.label}</span>
        <h3 className="text-sm font-semibold text-slate-50">{run.project_name}</h3>
        <span className="text-xs text-slate-500">Plano #{run.plan_id}</span>
        <span className="inline-flex items-center gap-1 font-mono text-xs text-slate-400">
          <GitBranch size={12} aria-hidden="true" /> {run.branch}
        </span>
        {run.pr_url && (
          <a
            href={run.pr_url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-xs text-cyan-300 underline-offset-2 hover:underline"
          >
            Ver PR <ExternalLink size={12} aria-hidden="true" />
          </a>
        )}
      </div>

      <p className="text-xs tabular-nums text-slate-500">
        Criado {formatDate(run.created_at)} · Finalizado {formatDate(run.finished_at)}
      </p>

      <div>
        <p className="mb-1 flex items-center gap-1 text-xs text-slate-400">
          <Terminal size={12} aria-hidden="true" /> Terminal
        </p>
        {lines.length ? (
          <pre
            aria-label={`Terminal de ${run.project_name}`}
            className="overflow-hidden rounded-lg border border-slate-800 bg-black/40 p-3 font-mono text-xs text-slate-300"
          >
            {lines.map((line, index) => (
              <span key={`${index}-${line}`} className="block truncate">
                {line}
              </span>
            ))}
          </pre>
        ) : (
          <p className="text-xs text-slate-500">Sem saída do terminal ainda.</p>
        )}
      </div>

      <OrcaPath run={run} />
    </li>
  );
}

/** Execuções de planos despachadas ao Orca IDE (V3): estado, terminal, PR e worktree. */
export function ExecucoesPage() {
  const runs = useAuroraRuns();
  const items = runs.data?.items ?? [];

  return (
    <div className="space-y-6">
      <header>
        <p className="mb-2 text-sm font-medium text-cyan-300">Orca IDE · atualiza a cada 30s</p>
        <h1 className="text-balance text-3xl font-semibold text-slate-50">Execuções</h1>
      </header>

      <CommandPanel title="Execuções via Orca" eyebrow={`${items.length} no histórico`}>
        {runs.isLoading && <PanelSkeleton rows={6} />}
        {runs.isError && (
          <PanelError
            message={`Não foi possível carregar as execuções. ${runs.error.message}`.trim()}
          />
        )}
        {runs.data &&
          (items.length ? (
            <ul className="space-y-3" aria-label="Execuções">
              {items.map((run) => (
                <RunCard key={run.id} run={run} />
              ))}
            </ul>
          ) : (
            <PanelEmpty>Nenhuma execução despachada ainda.</PanelEmpty>
          ))}
      </CommandPanel>
    </div>
  );
}

export default ExecucoesPage;
