import { useState, type FormEvent, type ReactNode } from "react";
import { PanelError } from "../../components/ui/CommandPanel";
import { auroraApi } from "../../lib/auroraApi";
import { useSessionMutation } from "../../lib/useAuroraSessions";
import type {
  AuroraContextCreate,
  AuroraContextKind,
  AuroraDecisionCreate,
  AuroraSession,
  AuroraSessionCreate,
  AuroraSensitiveAction,
  AuroraTaskCreate,
  AuroraTaskRisk,
} from "../../types/aurora";
import {
  BUTTON,
  CONTEXT_KIND_LABEL,
  FIELD,
  FIELD_LABEL,
  RISK_LABEL,
  SENSITIVE_ACTIONS,
  errorText,
} from "./ui";

interface FormShellProps {
  label: string;
  submit: string;
  pending: boolean;
  error: unknown;
  onSubmit: () => void;
  children: ReactNode;
}

function FormShell({ label, submit, pending, error, onSubmit, children }: FormShellProps) {
  const handle = (event: FormEvent) => {
    event.preventDefault();
    onSubmit();
  };
  return (
    <form aria-label={label} onSubmit={handle} className="space-y-3">
      {children}
      <button type="submit" className={BUTTON} disabled={pending}>
        {submit}
      </button>
      {Boolean(error) && <PanelError message={errorText(error, "Não foi possível salvar.")} />}
    </form>
  );
}

interface TextFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  multiline?: boolean;
}

function TextField({ label, value, onChange, multiline = false }: TextFieldProps) {
  const props = {
    "aria-label": label,
    className: FIELD,
    value,
    required: true,
  };
  return multiline ? (
    <textarea {...props} rows={3} onChange={(event) => onChange(event.target.value)} />
  ) : (
    <input {...props} onChange={(event) => onChange(event.target.value)} />
  );
}

/** Cria uma sessão nova e a seleciona. */
export function NewSessionForm({ onCreated }: { onCreated: (session: AuroraSession) => void }) {
  const [title, setTitle] = useState("");
  const create = useSessionMutation((body: AuroraSessionCreate) => auroraApi.createSession(body));
  const submit = () =>
    create.mutate(
      { title: title.trim() },
      {
        onSuccess: (session) => {
          setTitle("");
          onCreated(session);
        },
      }
    );

  return (
    <FormShell
      label="Nova sessão"
      submit="Criar sessão"
      pending={create.isPending}
      error={create.error}
      onSubmit={submit}
    >
      <TextField label="Título da sessão" value={title} onChange={setTitle} />
    </FormShell>
  );
}

export function ContextForm({ sessionId }: { sessionId: string }) {
  const [kind, setKind] = useState<AuroraContextKind>("note");
  const [content, setContent] = useState("");
  const add = useSessionMutation((body: AuroraContextCreate) =>
    auroraApi.addSessionContext(sessionId, body)
  );
  const submit = () =>
    add.mutate({ kind, content: content.trim() }, { onSuccess: () => setContent("") });

  return (
    <FormShell
      label="Adicionar contexto"
      submit="Adicionar contexto"
      pending={add.isPending}
      error={add.error}
      onSubmit={submit}
    >
      <select
        aria-label="Tipo de contexto"
        className={FIELD}
        value={kind}
        onChange={(event) => setKind(event.target.value as AuroraContextKind)}
      >
        {Object.entries(CONTEXT_KIND_LABEL).map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
      <TextField label="Conteúdo do contexto" value={content} onChange={setContent} multiline />
    </FormShell>
  );
}

export function DecisionForm({ sessionId }: { sessionId: string }) {
  const [title, setTitle] = useState("");
  const [rationale, setRationale] = useState("");
  const add = useSessionMutation((body: AuroraDecisionCreate) =>
    auroraApi.addSessionDecision(sessionId, body)
  );
  const submit = () =>
    add.mutate(
      { title: title.trim(), rationale: rationale.trim() },
      {
        onSuccess: () => {
          setTitle("");
          setRationale("");
        },
      }
    );

  return (
    <FormShell
      label="Registrar decisão"
      submit="Registrar decisão"
      pending={add.isPending}
      error={add.error}
      onSubmit={submit}
    >
      <TextField label="Título da decisão" value={title} onChange={setTitle} />
      <textarea
        aria-label="Justificativa da decisão"
        className={FIELD}
        rows={2}
        value={rationale}
        onChange={(event) => setRationale(event.target.value)}
      />
    </FormShell>
  );
}

function toggle<T>(items: T[], item: T): T[] {
  return items.includes(item) ? items.filter((current) => current !== item) : [...items, item];
}

export function TaskForm({ sessionId }: { sessionId: string }) {
  const [objective, setObjective] = useState("");
  const [criteria, setCriteria] = useState("");
  const [risk, setRisk] = useState<AuroraTaskRisk>("medium");
  const [sensitive, setSensitive] = useState<AuroraSensitiveAction[]>([]);
  const add = useSessionMutation((body: AuroraTaskCreate) =>
    auroraApi.addSessionTask(sessionId, body)
  );
  const submit = () =>
    add.mutate(
      {
        objective: objective.trim(),
        acceptance_criteria: criteria
          .split("\n")
          .map((line) => line.trim())
          .filter(Boolean),
        risk,
        sensitive_actions: sensitive,
      },
      {
        onSuccess: () => {
          setObjective("");
          setCriteria("");
          setSensitive([]);
        },
      }
    );

  return (
    <FormShell
      label="Adicionar tarefa"
      submit="Adicionar tarefa"
      pending={add.isPending}
      error={add.error}
      onSubmit={submit}
    >
      <TextField label="Objetivo da tarefa" value={objective} onChange={setObjective} multiline />
      <TextField
        label="Critérios de aceite (um por linha)"
        value={criteria}
        onChange={setCriteria}
        multiline
      />
      <select
        aria-label="Risco da tarefa"
        className={FIELD}
        value={risk}
        onChange={(event) => setRisk(event.target.value as AuroraTaskRisk)}
      >
        {Object.entries(RISK_LABEL).map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
      <fieldset className="space-y-1">
        <legend className={FIELD_LABEL}>
          Ações sensíveis (exigem sua aprovação antes do despacho)
        </legend>
        <div className="flex flex-wrap gap-3">
          {SENSITIVE_ACTIONS.map((action) => (
            <label key={action} className="flex items-center gap-1.5 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={sensitive.includes(action)}
                onChange={() => setSensitive((current) => toggle(current, action))}
              />
              {action}
            </label>
          ))}
        </div>
      </fieldset>
    </FormShell>
  );
}
