import { useId, useState } from "react";
import { CommandPanel, PanelEmpty, PanelError, PanelSkeleton } from "../components/ui/CommandPanel";
import { cn } from "../lib/cn";
import { useAuroraSession, useAuroraSessions } from "../lib/useAuroraSessions";
import { EventsSection } from "../features/aurora-sessions/EventsTimeline";
import { PendingApprovalsBanner } from "../features/aurora-sessions/PendingApprovals";
import { NewSessionForm } from "../features/aurora-sessions/SessionForms";
import {
  ArtifactsSection,
  ContextSection,
  DecisionsSection,
  HandoffsSection,
  ManageOnly,
  SessionHeader,
  TasksSection,
} from "../features/aurora-sessions/SessionSections";
import {
  BADGE,
  FIELD,
  FIELD_LABEL,
  SESSION_STATUS_META,
  errorText,
} from "../features/aurora-sessions/ui";
import type { AuroraSessionStudioFilter } from "../types/aurora";

const STUDIO_FILTER_OPTIONS: { value: AuroraSessionStudioFilter; label: string }[] = [
  { value: "include", label: "Todas as sessões" },
  { value: "exclude", label: "Ocultar as do Estúdio de Prompt" },
  { value: "only", label: "Só as do Estúdio de Prompt" },
];
const STUDIO_BADGE = "border-violet-500/40 bg-violet-500/10 text-violet-200";

function StudioFilter({
  value,
  onChange,
}: Readonly<{
  value: AuroraSessionStudioFilter;
  onChange: (next: AuroraSessionStudioFilter) => void;
}>) {
  const id = useId();
  return (
    <div className="mb-3">
      <label htmlFor={id} className={FIELD_LABEL}>
        Filtrar sessões
      </label>
      <select
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value as AuroraSessionStudioFilter)}
        className={FIELD}
      >
        {STUDIO_FILTER_OPTIONS.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </div>
  );
}

function SessionDetailView({ sessionId }: { sessionId: string }) {
  const detail = useAuroraSession(sessionId);

  if (detail.isLoading) return <PanelSkeleton rows={6} />;
  if (detail.isError) {
    return <PanelError message={errorText(detail.error, "Não foi possível carregar a sessão.")} />;
  }
  if (!detail.data) return null;
  const session = detail.data;

  return (
    <div className="space-y-6">
      <SessionHeader session={session} />
      <PendingApprovalsBanner tasks={session.tasks} />
      <ContextSection sessionId={session.id} items={session.context} />
      <TasksSection sessionId={session.id} items={session.tasks} runs={session.runs} />
      <DecisionsSection sessionId={session.id} items={session.decisions} />
      <HandoffsSection items={session.handoffs} />
      <ArtifactsSection sessionId={session.id} items={session.artifacts} tasks={session.tasks} />
      <EventsSection sessionId={session.id} />
    </div>
  );
}

/** Sessões orquestradas: continuar uma sessão, ver contexto/tarefas/decisões e agir. Nada executa sozinho. */
export function SessoesPage() {
  const [studioFilter, setStudioFilter] = useState<AuroraSessionStudioFilter>("include");
  const sessions = useAuroraSessions(studioFilter);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const items = sessions.data ?? [];
  const activeId = selectedId ?? items[0]?.id ?? null;

  return (
    <div className="space-y-6">
      <header>
        <p className="mb-2 text-sm font-medium text-cyan-300">
          Opus orquestra · você aprova · nada é executado automaticamente
        </p>
        <h1 className="text-balance text-3xl font-semibold text-slate-50">Sessões</h1>
      </header>

      <div className="grid gap-6 lg:grid-cols-[18rem_1fr]">
        <CommandPanel title="Sessões" eyebrow={`${items.length} no histórico`}>
          <StudioFilter
            value={studioFilter}
            onChange={(next) => {
              setStudioFilter(next);
              setSelectedId(null);
            }}
          />
          {sessions.isLoading && <PanelSkeleton rows={4} />}
          {sessions.isError && (
            <PanelError
              message={errorText(sessions.error, "Não foi possível carregar as sessões.")}
            />
          )}
          {sessions.data &&
            (items.length ? (
              <ul className="space-y-2" aria-label="Lista de sessões">
                {items.map((session) => (
                  <li key={session.id}>
                    <button
                      type="button"
                      aria-pressed={session.id === activeId}
                      onClick={() => setSelectedId(session.id)}
                      className={cn(
                        "flex w-full flex-col gap-1 rounded-lg border p-3 text-left text-sm hover:border-cyan-400 focus-visible:outline focus-visible:outline-2 focus-visible:outline-cyan-400",
                        session.id === activeId
                          ? "border-cyan-400 bg-slate-900"
                          : "border-slate-800 bg-slate-900/60"
                      )}
                    >
                      <span className="text-slate-100">{session.title}</span>
                      <span className="flex flex-wrap gap-1.5">
                        <span
                          className={cn(
                            BADGE,
                            "w-fit",
                            SESSION_STATUS_META[session.status].className
                          )}
                        >
                          {SESSION_STATUS_META[session.status].label}
                        </span>
                        {session.studio && (
                          <span className={cn(BADGE, "w-fit", STUDIO_BADGE)}>Estúdio</span>
                        )}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <PanelEmpty>
                {studioFilter === "include"
                  ? "Nenhuma sessão ainda. Crie a primeira abaixo."
                  : "Nenhuma sessão neste filtro."}
              </PanelEmpty>
            ))}
          <ManageOnly>
            <div className="mt-4">
              <NewSessionForm onCreated={(session) => setSelectedId(session.id)} />
            </div>
          </ManageOnly>
        </CommandPanel>

        <div>
          {activeId ? (
            <SessionDetailView key={activeId} sessionId={activeId} />
          ) : (
            <CommandPanel title="Sessão">
              <PanelEmpty>Selecione ou crie uma sessão para continuar.</PanelEmpty>
            </CommandPanel>
          )}
        </div>
      </div>
    </div>
  );
}

export default SessoesPage;
