import { ROUND_LIMIT } from "./studioModel";
import { BTN_GHOST, FIELD, HINT, SECTION_TITLE } from "./studioUi";

export interface AdjustFormProps {
  instruction: string;
  onInstruction: (text: string) => void;
  roundsUsed: number;
  canSubmit: boolean;
  limitReached: boolean;
  onSubmit: () => void;
}

/** Campo de ajuste (também recebe respostas às perguntas abertas) e botão de nova rodada. */
export function AdjustForm({
  instruction,
  onInstruction,
  roundsUsed,
  canSubmit,
  limitReached,
  onSubmit,
}: Readonly<AdjustFormProps>) {
  return (
    <section aria-labelledby="studio-adjust-title" className="space-y-2">
      <h3 id="studio-adjust-title" className={SECTION_TITLE}>
        Pedir ajuste
      </h3>
      <label htmlFor="studio-adjust" className="sr-only">
        Instrução de ajuste ou resposta às perguntas
      </label>
      <textarea
        id="studio-adjust"
        value={instruction}
        onChange={(event) => onInstruction(event.target.value)}
        rows={3}
        placeholder='Ex.: "deixa mais curto" ou "inclui testes de regressão"'
        className={FIELD}
      />
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={onSubmit} disabled={!canSubmit} className={BTN_GHOST}>
          Nova rodada
        </button>
        <span className={HINT}>
          Rodada {roundsUsed} de {ROUND_LIMIT}
        </span>
      </div>
      {limitReached && <p className={HINT}>Limite de rodadas atingido: aprove o prompt atual.</p>}
    </section>
  );
}
