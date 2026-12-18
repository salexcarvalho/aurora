import { useId, useState, type FormEvent, type ReactNode } from "react";
import { PanelError } from "../../components/ui/CommandPanel";
import { auroraApi } from "../../lib/auroraApi";
import { useSessionMutation } from "../../lib/useAuroraSessions";
import type {
  AuroraArtifactCreate,
  AuroraArtifactKind,
  AuroraHandoffCreate,
  AuroraSessionTask,
} from "../../types/aurora";
import { BUTTON, FIELD, FIELD_LABEL, actionErrorText } from "./ui";
import {
  LIMITS,
  checkLines,
  checkText,
  compactErrors,
  splitLines,
  type FieldErrors,
} from "./validation";

interface FieldRenderProps {
  id: string;
  "aria-invalid": boolean;
  "aria-describedby"?: string;
}

/** Rótulo + controle + mensagem de erro ligados por id (acessível, com leitura da mensagem). */
function Field({
  label,
  error,
  children,
}: {
  label: string;
  error?: string;
  children: (props: FieldRenderProps) => ReactNode;
}) {
  const id = useId();
  const errorId = `${id}-error`;
  return (
    <div>
      <label htmlFor={id} className={FIELD_LABEL}>
        {label}
      </label>
      {children({
        id,
        "aria-invalid": error !== undefined,
        "aria-describedby": error ? errorId : undefined,
      })}
      {error && (
        <p id={errorId} className="mt-1 text-xs text-rose-300">
          {error}
        </p>
      )}
    </div>
  );
}

interface ValidatedFormProps<K extends string> {
  label: string;
  submit: string;
  pending: boolean;
  error: unknown;
  errors: FieldErrors<K>;
  onSubmit: () => void;
  children: ReactNode;
}

/** Formulário sem validação nativa: valida em código e anuncia o resumo dos erros (aria-live). */
function ValidatedForm<K extends string>({
  label,
  submit,
  pending,
  error,
  errors,
  onSubmit,
  children,
}: ValidatedFormProps<K>) {
  const count = Object.keys(errors).length;
  const handle = (event: FormEvent) => {
    event.preventDefault();
    onSubmit();
  };
  return (
    <form aria-label={label} noValidate onSubmit={handle} className="space-y-3">
      {children}
      <button type="submit" className={BUTTON} disabled={pending}>
        {submit}
      </button>
      <div aria-live="polite">
        {count > 0 && <PanelError message={`Corrija ${count} campo(s) antes de enviar.`} />}
        {Boolean(error) && (
          <PanelError message={actionErrorText(error, "Não foi possível salvar.")} />
        )}
      </div>
    </form>
  );
}

type HandoffField = "from_role" | "to_role" | "summary" | "next_steps";

/** Handoff da tarefa despachada: o retorno do executor ao orquestrador. */
export function HandoffForm({ taskId, onDone }: { taskId: string; onDone: () => void }) {
  const [fromRole, setFromRole] = useState("executor");
  const [toRole, setToRole] = useState("orchestrator");
  const [summary, setSummary] = useState("");
  const [steps, setSteps] = useState("");
  const [errors, setErrors] = useState<FieldErrors<HandoffField>>({});
  const add = useSessionMutation((body: AuroraHandoffCreate) =>
    auroraApi.addSessionHandoff(taskId, body)
  );

  const submit = () => {
    const found = compactErrors<HandoffField>({
      from_role: checkText("De", fromRole, LIMITS.role),
      to_role: checkText("Para", toRole, LIMITS.role),
      summary: checkText("Resumo", summary, LIMITS.text),
      next_steps: checkLines("Próximos passos", steps, LIMITS.steps),
    });
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    add.mutate(
      {
        from_role: fromRole.trim(),
        to_role: toRole.trim(),
        summary: summary.trim(),
        next_steps: splitLines(steps),
      },
      { onSuccess: onDone }
    );
  };

  return (
    <ValidatedForm
      label="Registrar handoff"
      submit="Registrar handoff"
      pending={add.isPending}
      error={add.error}
      errors={errors}
      onSubmit={submit}
    >
      <Field label="De (papel)" error={errors.from_role}>
        {(props) => (
          <input
            {...props}
            className={FIELD}
            value={fromRole}
            onChange={(event) => setFromRole(event.target.value)}
          />
        )}
      </Field>
      <Field label="Para (papel)" error={errors.to_role}>
        {(props) => (
          <input
            {...props}
            className={FIELD}
            value={toRole}
            onChange={(event) => setToRole(event.target.value)}
          />
        )}
      </Field>
      <Field label="Resumo do handoff" error={errors.summary}>
        {(props) => (
          <textarea
            {...props}
            className={FIELD}
            rows={3}
            value={summary}
            onChange={(event) => setSummary(event.target.value)}
          />
        )}
      </Field>
      <Field label="Próximos passos (um por linha)" error={errors.next_steps}>
        {(props) => (
          <textarea
            {...props}
            className={FIELD}
            rows={2}
            value={steps}
            onChange={(event) => setSteps(event.target.value)}
          />
        )}
      </Field>
    </ValidatedForm>
  );
}

const ARTIFACT_KIND_LABEL: Record<AuroraArtifactKind, string> = {
  commit: "Commit",
  file: "Arquivo",
  pr_draft: "Rascunho de PR",
  report: "Relatório",
  link: "Link",
};

type ArtifactField = "label" | "uri";

/** Registra um artefato (commit, arquivo, rascunho de PR, relatório ou link) da sessão. */
export function ArtifactForm({
  sessionId,
  tasks,
}: {
  sessionId: string;
  tasks: AuroraSessionTask[];
}) {
  const [kind, setKind] = useState<AuroraArtifactKind>("link");
  const [label, setLabel] = useState("");
  const [uri, setUri] = useState("");
  const [taskId, setTaskId] = useState("");
  const [errors, setErrors] = useState<FieldErrors<ArtifactField>>({});
  const add = useSessionMutation((body: AuroraArtifactCreate) =>
    auroraApi.addSessionArtifact(sessionId, body)
  );

  const submit = () => {
    const found = compactErrors<ArtifactField>({
      label: checkText("Rótulo", label, LIMITS.label),
      uri: checkText("Endereço", uri, LIMITS.uri),
    });
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    add.mutate(
      { task_id: taskId || null, kind, label: label.trim(), uri: uri.trim() },
      {
        onSuccess: () => {
          setLabel("");
          setUri("");
        },
      }
    );
  };

  return (
    <ValidatedForm
      label="Registrar artefato"
      submit="Registrar artefato"
      pending={add.isPending}
      error={add.error}
      errors={errors}
      onSubmit={submit}
    >
      <Field label="Tipo de artefato">
        {(props) => (
          <select
            {...props}
            className={FIELD}
            value={kind}
            onChange={(event) => setKind(event.target.value as AuroraArtifactKind)}
          >
            {Object.entries(ARTIFACT_KIND_LABEL).map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label="Rótulo do artefato" error={errors.label}>
        {(props) => (
          <input
            {...props}
            className={FIELD}
            value={label}
            onChange={(event) => setLabel(event.target.value)}
          />
        )}
      </Field>
      <Field label="Endereço do artefato (URL, hash ou caminho)" error={errors.uri}>
        {(props) => (
          <input
            {...props}
            className={FIELD}
            value={uri}
            onChange={(event) => setUri(event.target.value)}
          />
        )}
      </Field>
      <Field label="Tarefa do artefato">
        {(props) => (
          <select
            {...props}
            className={FIELD}
            value={taskId}
            onChange={(event) => setTaskId(event.target.value)}
          >
            <option value="">Nenhuma (artefato da sessão)</option>
            {tasks.map((task) => (
              <option key={task.id} value={task.id}>
                {task.objective.slice(0, 80)}
              </option>
            ))}
          </select>
        )}
      </Field>
    </ValidatedForm>
  );
}
