import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Trash2, Wrench } from "lucide-react";
import { api } from "../../lib/api";
import type { UserToolShortcut } from "../../types";

function targetLabel(tool: UserToolShortcut) {
  if (tool.kind === "application") return tool.target;
  try {
    return new URL(tool.target).hostname;
  } catch {
    return "URL externa";
  }
}

export function ToolShortcutBar() {
  const queryClient = useQueryClient();
  const shortcuts = useQuery({
    queryKey: ["tool-shortcuts"],
    queryFn: api.listToolShortcuts,
    retry: false,
  });
  const execute = useMutation({
    mutationFn: (tool: UserToolShortcut) => api.executeToolShortcut(tool.id, true),
    onSuccess: (result) => {
      const url = typeof result.evidence.url === "string" ? result.evidence.url : null;
      if (result.ok && url) window.open(url, "_blank", "noopener,noreferrer");
    },
  });
  const remove = useMutation({
    mutationFn: api.deleteToolShortcut,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["tool-shortcuts"] }),
  });

  return (
    <section
      aria-label="Ferramentas rápidas"
      className="design-tool-shortcuts flex flex-col gap-2 rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2 sm:flex-row sm:items-center"
    >
      <div className="flex shrink-0 items-center gap-2 text-xs font-medium text-slate-400">
        <Wrench size={14} /> Ferramentas rápidas
      </div>
      <div className="flex min-w-0 flex-1 gap-2 overflow-x-auto">
        {shortcuts.isLoading && <span className="text-xs text-slate-600">Carregando…</span>}
        {!shortcuts.isLoading && !shortcuts.data?.length && (
          <span className="text-xs text-slate-600">
            Diga “adicione ferramenta Docs URL docs.exemplo.com”.
          </span>
        )}
        {shortcuts.data?.map((tool) => (
          <div
            key={tool.id}
            className="flex shrink-0 items-center rounded-lg border border-slate-800 bg-slate-900/70"
          >
            <button
              type="button"
              onClick={() => window.confirm(`Abrir ${tool.name}?`) && execute.mutate(tool)}
              className="flex min-h-9 items-center gap-2 px-3 text-xs text-slate-300 hover:text-cyan-200"
              aria-label={`Abrir ferramenta ${tool.name}`}
            >
              {tool.name}
              <span className="text-slate-600">{targetLabel(tool)}</span>
              <ExternalLink size={12} />
            </button>
            <button
              type="button"
              onClick={() =>
                window.confirm(`Remover ${tool.name} do catálogo?`) && remove.mutate(tool.id)
              }
              className="grid size-9 place-items-center border-l border-slate-800 text-slate-600 hover:text-rose-300"
              aria-label={`Remover ferramenta ${tool.name}`}
            >
              <Trash2 size={13} />
            </button>
          </div>
        ))}
      </div>
      {(shortcuts.error || execute.error || remove.error) && (
        <span role="alert" className="text-xs text-rose-300">
          {(shortcuts.error ?? execute.error ?? remove.error)?.message}
        </span>
      )}
    </section>
  );
}
