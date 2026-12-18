import { useRef } from "react";
import type { StudioSecretSpan } from "../../types/estudio";
import { spanLabel } from "./launchModel";
import { PROMPT_LIMIT } from "./studioModel";
import { ALERT_BOX, BTN_GHOST, FIELD, HINT, SECTION_TITLE } from "./studioUi";

export interface PromptEditorProps {
  roundNo: number;
  value: string;
  /** Texto original da squad (para detectar edição e restaurar). */
  original: string;
  onChange: (text: string) => void;
  /** Trechos que o backend marcou como segredo (`secret_detected`); só posições, nunca o valor. */
  flagged?: StudioSecretSpan[];
}

/** Prompt editável com contador do limite, restauração da versão original e trechos sinalizados como segredo. */
export function PromptEditor({
  roundNo,
  value,
  original,
  onChange,
  flagged = [],
}: Readonly<PromptEditorProps>) {
  const field = useRef<HTMLTextAreaElement>(null);
  const edited = value !== original;
  const tooLong = value.length > PROMPT_LIMIT;

  function select(span: StudioSecretSpan) {
    field.current?.focus();
    field.current?.setSelectionRange(span.start, Math.min(span.end, value.length));
  }

  return (
    <section aria-labelledby="studio-prompt-title" className="space-y-1.5">
      <h3 id="studio-prompt-title" className={SECTION_TITLE}>
        Prompt (rodada {roundNo})
      </h3>
      <label htmlFor="studio-prompt" className="sr-only">
        Prompt editável
      </label>
      <textarea
        ref={field}
        id="studio-prompt"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        rows={14}
        aria-invalid={tooLong || flagged.length > 0}
        aria-describedby="studio-prompt-hint"
        className={`${FIELD} font-mono text-[13px] leading-relaxed`}
      />
      {flagged.length > 0 && (
        <div
          role="alert"
          aria-label="Trechos sinalizados como segredo"
          className={`${ALERT_BOX} space-y-2`}
        >
          <p>
            Troque cada trecho abaixo por um placeholder e aprove de novo. O valor não é exibido
            aqui.
          </p>
          <ul className="flex flex-wrap gap-2">
            {flagged.map((span) => (
              <li key={`${span.start}-${span.end}`}>
                <button type="button" onClick={() => select(span)} className={BTN_GHOST}>
                  Selecionar {spanLabel(span)}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <p id="studio-prompt-hint" className={`${HINT} flex flex-wrap justify-between gap-2`}>
        <span>
          {edited
            ? "Editado à mão: a próxima rodada parte deste texto."
            : "Texto original da squad."}
        </span>
        <span className={tooLong ? "text-amber-300" : undefined}>
          {value.length} / {PROMPT_LIMIT}
        </span>
      </p>
      {edited && (
        <button type="button" onClick={() => onChange(original)} className={BTN_GHOST}>
          Restaurar texto da versão
        </button>
      )}
    </section>
  );
}
