import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { StudioInputMode } from "../../types/estudio";
import { INPUT_LIMIT } from "./studioModel";
import type { StudioStartInput } from "./useEstudioPrompt";
import { BTN_PRIMARY, FIELD, HINT, LABEL } from "./studioUi";

const CORP_GROUP = "corp";

export interface StudioIntakeProps {
  text: string;
  onTextChange: (text: string) => void;
  mode: StudioInputMode;
  busy: boolean;
  onStart: (input: StudioStartInput) => void;
}

/** Descrição da atividade (editável antes de enviar), projeto opcional e Spec Kit sob pedido. */
export function StudioIntake({
  text,
  onTextChange,
  mode,
  busy,
  onStart,
}: Readonly<StudioIntakeProps>) {
  const [projectId, setProjectId] = useState("");
  const [useSpeckit, setUseSpeckit] = useState(false);
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.listProjects });

  const project = projects.data?.find((item) => item.id === projectId);
  const isCorp = project?.project_group === CORP_GROUP;
  const canSend = text.trim() !== "" && !busy;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSend) return;
    onStart({
      text: text.trim(),
      mode,
      projectId: projectId || null,
      useSpeckit: useSpeckit && !isCorp,
    });
  }

  return (
    <form onSubmit={submit} className="space-y-4" aria-label="Nova atividade">
      <div>
        <label htmlFor="studio-input" className={LABEL}>
          Descreva a atividade
        </label>
        <textarea
          id="studio-input"
          value={text}
          onChange={(event) => onTextChange(event.target.value)}
          maxLength={INPUT_LIMIT}
          rows={6}
          aria-describedby="studio-input-hint"
          placeholder="Ex.: adicionar o botão Exportar CSV na tela de histórico de briefings"
          className={FIELD}
        />
        <p id="studio-input-hint" className={`${HINT} mt-1 flex justify-between gap-3`}>
          <span>
            {mode === "voice"
              ? "Transcrição por voz: confira e corrija antes de enviar. Só o texto editado sai do navegador."
              : "Quanto mais contexto, melhor o prompt."}
          </span>
          <span aria-label="Caracteres usados">
            {text.length} / {INPUT_LIMIT}
          </span>
        </p>
      </div>

      <div>
        <label htmlFor="studio-project" className={LABEL}>
          Projeto (opcional)
        </label>
        <select
          id="studio-project"
          value={projectId}
          onChange={(event) => setProjectId(event.target.value)}
          className={FIELD}
        >
          <option value="">Definir depois</option>
          {(projects.data ?? []).map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
      </div>

      {isCorp ? (
        <p className={HINT}>
          Projeto Corp: o prompt segue a esteira do plugin Corp, sem etapas Spec Kit.
        </p>
      ) : (
        <label className="flex items-center gap-2 text-sm text-[#dbe7ff]">
          <input
            type="checkbox"
            checked={useSpeckit}
            onChange={(event) => setUseSpeckit(event.target.checked)}
            className="size-4 accent-cyan-400"
          />
          Usar Spec Kit (inclui as etapas /speckit-* no prompt)
        </label>
      )}

      <button type="submit" disabled={!canSend} className={BTN_PRIMARY}>
        {busy ? "Enviando..." : "Iniciar rodada"}
      </button>
    </form>
  );
}
