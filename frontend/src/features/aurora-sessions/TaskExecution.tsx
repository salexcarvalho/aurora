import { useId, useState } from "react";
import { PanelError } from "../../components/ui/CommandPanel";
import { auroraApi } from "../../lib/auroraApi";
import { useSessionMutation } from "../../lib/useAuroraSessions";
import type {
  AuroraExecuteApproval,
  AuroraSessionRun,
  AuroraSessionTask,
} from "../../types/aurora";
import { ConfirmPanel } from "./ConfirmPanel";
import { BUTTON, FIELD, FIELD_LABEL, SUBTLE, actionErrorText } from "./ui";
import { LIMITS, checkText } from "./validation";

const NOTICE = "rounded-lg border p-2 text-xs";
const INFO_NOTICE = `${NOTICE} border-sky-500/40 bg-sky-500/10 text-sky-100`;

/** Aprovação de uso único só vale enquanto não expirou (o servidor valida de novo ao executar). */
function isApprovalValid(approval: AuroraExecuteApproval | null): boolean {
  return approval !== null && Date.parse(approval.expires_at) > Date.now();
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
}

function RunNotice({ run }: { run: AuroraSessionRun }) {
  return (
    <p role="status" className={INFO_NOTICE}>
      Execução no Orca: estado <strong>{run.state}</strong> · branch <code>{run.branch}</code>. O
      que o subagente fizer volta como handoff para a sua revisão.
    </p>
  );
}

interface ApproveTaskProps {
  busy: boolean;
  onApprove: (note: string) => void;
}

/** Aprovação da tarefa com ação sensível: confirmação explícita + motivo (vai em `note`). */
export function ApproveTaskControl({ busy, onApprove }: ApproveTaskProps) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const fieldId = useId();

  const confirm = () => {
    const problem = checkText("Motivo da aprovação", note, LIMITS.note);
    setError(problem);
    if (problem) return;
    onApprove(note.trim());
    setOpen(false);
    setNote("");
  };

  if (!open) {
    return (
      <button type="button" className={BUTTON} disabled={busy} onClick={() => setOpen(true)}>
        Aprovar tarefa
      </button>
    );
  }
  return (
    <ConfirmPanel
      title="Confirmar aprovação da tarefa"
      confirmLabel="Confirmar aprovação"
      pending={busy}
      onConfirm={confirm}
      onCancel={() => setOpen(false)}
    >
      <p>
        Aprovar libera apenas o despacho do pacote. A execução continua exigindo um segundo gesto
        seu.
      </p>
      <label className={FIELD_LABEL} htmlFor={fieldId}>
        Motivo da aprovação
      </label>
      <textarea
        id={fieldId}
        className={FIELD}
        rows={2}
        value={note}
        aria-invalid={error !== null}
        aria-describedby={error ? `${fieldId}-error` : undefined}
        onChange={(event) => setNote(event.target.value)}
      />
      <p id={`${fieldId}-error`} aria-live="polite" className="text-rose-300">
        {error}
      </p>
    </ConfirmPanel>
  );
}

interface ExecutionPanelProps {
  task: AuroraSessionTask;
  runs: AuroraSessionRun[];
}

/** Aprovar execução (token de uso único) e Executar no Orca; nenhuma execução é automática. */
export function ExecutionPanel({ task, runs }: ExecutionPanelProps) {
  const [confirming, setConfirming] = useState(false);
  const [approval, setApproval] = useState<AuroraExecuteApproval | null>(null);
  const issue = useSessionMutation(() => auroraApi.approveSessionTaskExecution(task.id));
  const execute = useSessionMutation((token: string) =>
    auroraApi.executeSessionTask(task.id, token)
  );

  const taskRuns = runs.filter((run) => run.session_task_id === task.id);
  const activeRun = taskRuns.find((run) => run.state !== "error") ?? execute.data?.run;
  if (activeRun) return <RunNotice run={activeRun} />;

  const dispatched = task.status === "in_progress";
  const busy = issue.isPending || execute.isPending;
  const validApproval = isApprovalValid(approval) ? approval : null;
  const error = execute.error ?? issue.error;

  const approve = () => {
    execute.reset();
    issue.mutate(undefined, {
      onSuccess: (result) => {
        setApproval(result);
        setConfirming(false);
      },
    });
  };
  const run = () => {
    if (!validApproval) return;
    issue.reset();
    execute.mutate(validApproval.approval_token, { onSettled: () => setApproval(null) });
  };

  return (
    <div className="space-y-2" aria-label="Execução da tarefa" role="group">
      {!dispatched && <p className={SUBTLE}>Despache a tarefa antes de aprovar e executar.</p>}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className={BUTTON}
          disabled={!dispatched || busy || validApproval !== null}
          onClick={() => setConfirming(true)}
        >
          Aprovar execução
        </button>
        <button
          type="button"
          className={BUTTON}
          disabled={!dispatched || busy || validApproval === null}
          onClick={run}
        >
          Executar
        </button>
      </div>
      {confirming && (
        <ConfirmPanel
          title="Confirmar aprovação da execução"
          confirmLabel="Confirmar aprovação da execução"
          pending={busy}
          onConfirm={approve}
          onCancel={() => setConfirming(false)}
        >
          <p>
            Você autoriza o subagente ({task.executor_model}) a rodar este pacote no Orca. A
            aprovação vale para um único uso, por tempo limitado, e fica ligada ao pacote atual.
            Push, merge, deploy e exclusão continuam proibidos.
          </p>
        </ConfirmPanel>
      )}
      {validApproval && (
        <p role="status" className={INFO_NOTICE}>
          Execução aprovada (pacote {validApproval.packet_hash.slice(0, 12)}). Válida até{" "}
          {formatTime(validApproval.expires_at)}, uso único. Nada roda até você clicar em Executar.
        </p>
      )}
      {error && <PanelError message={actionErrorText(error, "Não foi possível executar.")} />}
    </div>
  );
}
