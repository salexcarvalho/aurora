import { useState, type ReactNode } from "react";
import { CommandPanel, PanelEmpty, PanelError } from "../../components/ui/CommandPanel";
import { cn } from "../../lib/cn";
import { auroraApi } from "../../lib/auroraApi";
import { useCanManageSessions, useSessionMutation } from "../../lib/useAuroraSessions";
import type {
  AuroraSessionArtifact,
  AuroraSessionContext,
  AuroraSessionDecision,
  AuroraSessionDetail,
  AuroraSessionHandoff,
  AuroraSessionResume,
  AuroraSessionRun,
  AuroraSessionTask,
  AuroraTaskStatus,
} from "../../types/aurora";
import { ArtifactForm } from "./ActionForms";
import { ConfirmPanel } from "./ConfirmPanel";
import { ContextForm, DecisionForm, TaskForm } from "./SessionForms";
import { TaskCard } from "./TaskCard";
import {
  BADGE,
  BUTTON,
  CONTEXT_KIND_LABEL,
  DECISION_STATUS_LABEL,
  SESSION_STATUS_META,
  SUBTLE,
  TASK_STATUS_META,
  TASK_STATUS_ORDER,
  actionErrorText,
  errorText,
  isWebUrl,
} from "./ui";

const LIST = "space-y-2";
const ITEM = "rounded-lg border border-slate-800 bg-slate-900/60 p-3 text-sm text-slate-200";

/** Só renderiza para quem tem `squads.manage`; sem a permissão a tela fica somente leitura. */
export function ManageOnly({ children }: { children: ReactNode }) {
  return useCanManageSessions() ? <>{children}</> : null;
}

/** Cabeçalho da sessão aberta: estado + retomar (com sugestão opcional do Opus). */
export function SessionHeader({ session }: { session: AuroraSessionDetail }) {
  const [suggest, setSuggest] = useState(false);
  const resume = useSessionMutation((wantsSuggestion: boolean) =>
    auroraApi.resumeSession(session.id, wantsSuggestion)
  );
  const meta = SESSION_STATUS_META[session.status];
  const canManage = useCanManageSessions();

  return (
    <CommandPanel
      title={session.title}
      eyebrow={`Orquestrador: ${session.orchestrator_model}`}
      action={<span className={cn(BADGE, meta.className)}>{meta.label}</span>}
    >
      <div className="flex flex-wrap items-center gap-4">
        <button
          type="button"
          className={BUTTON}
          disabled={resume.isPending || !canManage}
          onClick={() => resume.mutate(suggest)}
        >
          Retomar sessão
        </button>
        <label className="flex items-center gap-1.5 text-xs text-slate-300">
          <input
            type="checkbox"
            checked={suggest}
            onChange={(event) => setSuggest(event.target.checked)}
          />
          Pedir sugestão ao Opus
        </label>
      </div>
      {resume.error && (
        <PanelError message={errorText(resume.error, "Não foi possível retomar a sessão.")} />
      )}
      {resume.data && <ResumeResult resume={resume.data} />}
    </CommandPanel>
  );
}

function ResumeResult({ resume }: { resume: AuroraSessionResume }) {
  const { suggestion } = resume;
  const pending = resume.tasks_by_status.pending_approval?.length ?? 0;
  return (
    <div className="mt-4 space-y-2 text-sm text-slate-200" aria-label="Resultado da retomada">
      <p className={SUBTLE}>
        Retomada: {resume.active_context.length} itens de contexto ativos, {pending} tarefa(s)
        aguardando aprovação.
      </p>
      {suggestion.requested && suggestion.text && (
        <div className={ITEM}>
          <p className="mb-1 text-xs text-cyan-300">Sugestão ({suggestion.model ?? "Opus"})</p>
          <p className="whitespace-pre-wrap">{suggestion.text}</p>
        </div>
      )}
      {suggestion.requested && suggestion.error && (
        <PanelError message={`Sugestão indisponível: ${suggestion.error}`} />
      )}
    </div>
  );
}

function ContextItem({ sessionId, item }: { sessionId: string; item: AuroraSessionContext }) {
  const [confirming, setConfirming] = useState(false);
  const deactivate = useSessionMutation(() =>
    auroraApi.deactivateSessionContext(sessionId, item.id)
  );
  const snippet = item.content.slice(0, 60);

  return (
    <li className={ITEM}>
      <span className="mr-2 text-xs text-cyan-300">{CONTEXT_KIND_LABEL[item.kind]}</span>
      {item.content}
      <ManageOnly>
        {!confirming && (
          <button
            type="button"
            className={cn(BUTTON, "ml-3")}
            aria-label={`Desativar contexto: ${snippet}`}
            onClick={() => setConfirming(true)}
          >
            Desativar
          </button>
        )}
        {confirming && (
          <div className="mt-2">
            <ConfirmPanel
              title="Confirmar desativação do contexto"
              confirmLabel="Confirmar desativação"
              pending={deactivate.isPending}
              onConfirm={() =>
                deactivate.mutate(undefined, { onSettled: () => setConfirming(false) })
              }
              onCancel={() => setConfirming(false)}
            >
              <p>
                O item sai do contexto ativo e deixa de entrar nos próximos pacotes e retomadas.
              </p>
            </ConfirmPanel>
          </div>
        )}
        {deactivate.error && (
          <PanelError message={actionErrorText(deactivate.error, "Não foi possível desativar.")} />
        )}
      </ManageOnly>
    </li>
  );
}

export function ContextSection({
  sessionId,
  items,
}: {
  sessionId: string;
  items: AuroraSessionContext[];
}) {
  const active = items.filter((item) => item.active);
  return (
    <CommandPanel title="Contexto ativo" eyebrow={`${active.length} itens`}>
      {active.length ? (
        <ul className={LIST} aria-label="Contexto ativo">
          {active.map((item) => (
            <ContextItem key={item.id} sessionId={sessionId} item={item} />
          ))}
        </ul>
      ) : (
        <PanelEmpty>Sem contexto ativo.</PanelEmpty>
      )}
      <ManageOnly>
        <div className="mt-4">
          <ContextForm sessionId={sessionId} />
        </div>
      </ManageOnly>
    </CommandPanel>
  );
}

export function DecisionsSection({
  sessionId,
  items,
}: {
  sessionId: string;
  items: AuroraSessionDecision[];
}) {
  return (
    <CommandPanel title="Decisões" eyebrow={`${items.length} registradas`}>
      {items.length ? (
        <ul className={LIST} aria-label="Decisões">
          {items.map((item) => (
            <li key={item.id} className={ITEM}>
              <span className="mr-2 text-xs text-cyan-300">
                {DECISION_STATUS_LABEL[item.status]}
              </span>
              {item.title}
              {item.rationale && <p className="mt-1 text-xs text-slate-400">{item.rationale}</p>}
            </li>
          ))}
        </ul>
      ) : (
        <PanelEmpty>Nenhuma decisão registrada.</PanelEmpty>
      )}
      <ManageOnly>
        <div className="mt-4">
          <DecisionForm sessionId={sessionId} />
        </div>
      </ManageOnly>
    </CommandPanel>
  );
}

export function groupTasks(tasks: AuroraSessionTask[]): [AuroraTaskStatus, AuroraSessionTask[]][] {
  return TASK_STATUS_ORDER.map((status): [AuroraTaskStatus, AuroraSessionTask[]] => [
    status,
    tasks.filter((task) => task.status === status),
  ]).filter(([, group]) => group.length > 0);
}

export function TasksSection({
  sessionId,
  items,
  runs,
}: {
  sessionId: string;
  items: AuroraSessionTask[];
  runs: AuroraSessionRun[];
}) {
  const groups = groupTasks(items);
  return (
    <CommandPanel title="Tarefas" eyebrow={`${items.length} no total`}>
      {groups.length ? (
        <div className="space-y-4">
          {groups.map(([status, tasks]) => (
            <section key={status} aria-label={TASK_STATUS_META[status].label}>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">
                {TASK_STATUS_META[status].label} ({tasks.length})
              </h3>
              <ul className={LIST}>
                {tasks.map((task) => (
                  <TaskCard key={task.id} task={task} runs={runs} />
                ))}
              </ul>
            </section>
          ))}
        </div>
      ) : (
        <PanelEmpty>Nenhuma tarefa ainda.</PanelEmpty>
      )}
      <ManageOnly>
        <div className="mt-4">
          <TaskForm sessionId={sessionId} />
        </div>
      </ManageOnly>
    </CommandPanel>
  );
}

export function HandoffsSection({ items }: { items: AuroraSessionHandoff[] }) {
  return (
    <CommandPanel title="Handoffs" eyebrow={`${items.length} registrados`}>
      {items.length ? (
        <ul className={LIST} aria-label="Handoffs">
          {items.map((item) => (
            <li key={item.id} className={ITEM}>
              <p className={SUBTLE}>
                {item.from_role} → {item.to_role}
              </p>
              <p>{item.summary}</p>
              {item.next_steps.length > 0 && (
                <p className="mt-1 text-xs text-slate-400">
                  Próximos passos: {item.next_steps.join("; ")}
                </p>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <PanelEmpty>Nenhum handoff ainda.</PanelEmpty>
      )}
    </CommandPanel>
  );
}

function ArtifactLink({ artifact }: { artifact: AuroraSessionArtifact }) {
  if (!isWebUrl(artifact.uri)) {
    return (
      <span>
        {artifact.label} <code className="font-mono text-xs text-slate-400">{artifact.uri}</code>
      </span>
    );
  }
  return (
    <a
      href={artifact.uri}
      target="_blank"
      rel="noopener noreferrer"
      className="text-cyan-300 underline-offset-2 hover:underline"
    >
      {artifact.label}
    </a>
  );
}

export function ArtifactsSection({
  sessionId,
  items,
  tasks,
}: {
  sessionId: string;
  items: AuroraSessionArtifact[];
  tasks: AuroraSessionTask[];
}) {
  return (
    <CommandPanel title="Artefatos" eyebrow={`${items.length} links`}>
      {items.length ? (
        <ul className={LIST} aria-label="Artefatos">
          {items.map((item) => (
            <li key={item.id} className={ITEM}>
              <span className="mr-2 text-xs text-slate-500">{item.kind}</span>
              <ArtifactLink artifact={item} />
            </li>
          ))}
        </ul>
      ) : (
        <PanelEmpty>Nenhum artefato ainda.</PanelEmpty>
      )}
      <ManageOnly>
        <div className="mt-4">
          <ArtifactForm sessionId={sessionId} tasks={tasks} />
        </div>
      </ManageOnly>
    </CommandPanel>
  );
}
