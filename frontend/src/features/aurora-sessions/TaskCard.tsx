import { useState, type ReactNode } from "react";
import { cn } from "../../lib/cn";
import { auroraApi } from "../../lib/auroraApi";
import { useCanManageSessions, useSessionMutation } from "../../lib/useAuroraSessions";
import type {
  AuroraDispatchPacket,
  AuroraSessionRun,
  AuroraSessionTask,
  AuroraTaskDecision,
  AuroraTaskOutcome,
} from "../../types/aurora";
import { PanelError } from "../../components/ui/CommandPanel";
import { HandoffForm } from "./ActionForms";
import { taskDomId } from "./PendingApprovals";
import { ApproveTaskControl, ExecutionPanel } from "./TaskExecution";
import {
  BADGE,
  BUTTON,
  PERM_MANAGE,
  RISK_LABEL,
  SUBTLE,
  TASK_STATUS_META,
  actionErrorText,
} from "./ui";

const OUTCOMES: { outcome: AuroraTaskOutcome; label: string }[] = [
  { outcome: "done", label: "Concluir" },
  { outcome: "failed", label: "Marcar como falha" },
  { outcome: "blocked", label: "Marcar como bloqueada" },
];

interface ActionsProps {
  task: AuroraSessionTask;
  runs: AuroraSessionRun[];
  busy: boolean;
  onDispatch: () => void;
  onApprove: (note: string) => void;
  onDecide: (decision: AuroraTaskDecision) => void;
  onComplete: (outcome: AuroraTaskOutcome) => void;
}

function PendingApprovalActions({ task, busy, onApprove, onDecide }: ActionsProps) {
  return (
    <div className="space-y-2">
      <p
        role="status"
        className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-2 text-xs text-amber-100"
      >
        Aguardando sua aprovação: a tarefa tem ação sensível
        {task.sensitive_actions.length ? ` (${task.sensitive_actions.join(", ")})` : ""}. Ela não
        pode ser despachada até ser aprovada.
      </p>
      <div className="flex flex-wrap gap-2">
        <ApproveTaskControl busy={busy} onApprove={onApprove} />
        <button
          type="button"
          className={BUTTON}
          disabled={busy}
          onClick={() => onDecide("rejected")}
        >
          Rejeitar
        </button>
        <button type="button" className={BUTTON} disabled>
          Despachar
        </button>
      </div>
    </div>
  );
}

function ReadyActions({ task, runs, busy, onDispatch }: ActionsProps) {
  return (
    <div className="space-y-2">
      <button type="button" className={BUTTON} disabled={busy} onClick={onDispatch}>
        Despachar
      </button>
      <ExecutionPanel task={task} runs={runs} />
    </div>
  );
}

function OpenActions({ busy, onComplete }: ActionsProps) {
  return (
    <div className="flex flex-wrap gap-2">
      {OUTCOMES.map(({ outcome, label }) => (
        <button
          key={outcome}
          type="button"
          className={BUTTON}
          disabled={busy}
          onClick={() => onComplete(outcome)}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

function HandoffControl({ taskId }: { taskId: string }) {
  const [open, setOpen] = useState(false);
  if (open) return <HandoffForm taskId={taskId} onDone={() => setOpen(false)} />;
  return (
    <button type="button" className={BUTTON} onClick={() => setOpen(true)}>
      Registrar handoff
    </button>
  );
}

function InProgressActions(props: ActionsProps) {
  return (
    <div className="space-y-3">
      <ExecutionPanel task={props.task} runs={props.runs} />
      <HandoffControl taskId={props.task.id} />
      <OpenActions {...props} />
    </div>
  );
}

const ACTIONS_BY_STATUS: Partial<Record<string, (props: ActionsProps) => ReactNode>> = {
  pending_approval: PendingApprovalActions,
  ready: ReadyActions,
  in_progress: InProgressActions,
  handed_off: OpenActions,
};

function PacketNotice({ packet }: { packet: AuroraDispatchPacket }) {
  return (
    <p
      role="status"
      className="rounded-lg border border-sky-500/40 bg-sky-500/10 p-2 text-xs text-sky-100"
    >
      Pacote de despacho gerado ({packet.packet_hash.slice(0, 12)}) para {packet.executor_model}.
      Nada foi executado automaticamente; proibido: {packet.forbidden_actions.join(", ")}.
    </p>
  );
}

/** Tarefa da sessão com as ações permitidas pelo status atual (backend é a fonte da verdade). */
export function TaskCard({ task, runs }: { task: AuroraSessionTask; runs: AuroraSessionRun[] }) {
  const canManage = useCanManageSessions();
  const [packet, setPacket] = useState<AuroraDispatchPacket | null>(null);
  const dispatch = useSessionMutation(() => auroraApi.dispatchSessionTask(task.id));
  const decide = useSessionMutation(
    ({ decision, note }: { decision: AuroraTaskDecision; note?: string }) =>
      note === undefined
        ? auroraApi.decideSessionTask(task.id, decision)
        : auroraApi.decideSessionTask(task.id, decision, note)
  );
  const complete = useSessionMutation((outcome: AuroraTaskOutcome) =>
    auroraApi.completeSessionTask(task.id, outcome)
  );
  const busy = dispatch.isPending || decide.isPending || complete.isPending;
  const error = dispatch.error ?? decide.error ?? complete.error;
  const Actions = ACTIONS_BY_STATUS[task.status];
  const meta = TASK_STATUS_META[task.status];

  return (
    <li
      id={taskDomId(task.id)}
      tabIndex={-1}
      aria-label={`Tarefa: ${task.objective}`}
      className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/60 p-4 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className={cn(BADGE, meta.className)}>{meta.label}</span>
        <span className={SUBTLE}>
          {RISK_LABEL[task.risk]} · {task.executor_model}
        </span>
      </div>
      <p className="text-sm text-slate-100">{task.objective}</p>
      <ul
        className="list-disc space-y-0.5 pl-5 text-xs text-slate-400"
        aria-label="Critérios de aceite"
      >
        {task.acceptance_criteria.map((criterion) => (
          <li key={criterion}>{criterion}</li>
        ))}
      </ul>
      {Actions && !canManage && (
        <p className={SUBTLE}>Somente leitura: as ações exigem a permissão {PERM_MANAGE}.</p>
      )}
      {Actions && canManage && (
        <Actions
          task={task}
          runs={runs}
          busy={busy}
          onDispatch={() => dispatch.mutate(undefined, { onSuccess: setPacket })}
          onApprove={(note) => decide.mutate({ decision: "approved", note })}
          onDecide={(decision) => decide.mutate({ decision })}
          onComplete={(outcome) => complete.mutate(outcome)}
        />
      )}
      {packet && <PacketNotice packet={packet} />}
      {error && (
        <PanelError message={actionErrorText(error, "Não foi possível concluir a ação.")} />
      )}
    </li>
  );
}
