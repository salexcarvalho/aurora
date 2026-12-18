import { useState } from "react";
import { Check, Copy } from "lucide-react";
import type { StudioRoundDetail } from "../../types/estudio";
import type { EstudioPromptController } from "./useEstudioPrompt";
import { StudioFindings } from "./StudioFindings";
import { AdjustForm } from "./StudioAdjust";
import { StudioLaunch } from "./StudioLaunch";
import { PromptEditor } from "./StudioPromptEditor";
import {
  findingGroups,
  PROMPT_LIMIT,
  roleLabel,
  ROUND_LIMIT,
  type RoundProgress,
} from "./studioModel";
import { ALERT_BOX, BTN_GHOST, BTN_PRIMARY, HINT } from "./studioUi";

const STATUS_UNAVAILABLE = ["failed", "skipped", "error", "unavailable"];

function unavailableReviewers(detail: StudioRoundDetail): string[] {
  return (detail.reviewers ?? [])
    .filter((item) => item.ok === false || STATUS_UNAVAILABLE.includes(item.status ?? ""))
    .map((item) => roleLabel(item.role ?? "revisor"));
}

function VersionHistory({
  rounds,
  selectedId,
  onSelect,
}: Readonly<{ rounds: RoundProgress[]; selectedId: string; onSelect: (roundId: string) => void }>) {
  const done = rounds.filter((round) => round.status === "completed");
  if (done.length < 2) return null;
  return (
    <nav aria-label="Versões do prompt" className="flex flex-wrap items-center gap-1.5">
      <span className={HINT}>Versões:</span>
      {done.map((round) => (
        <button
          key={round.roundId}
          type="button"
          onClick={() => onSelect(round.roundId)}
          aria-current={round.roundId === selectedId ? "true" : undefined}
          aria-label={`Versão da rodada ${round.roundNo}`}
          className={`${BTN_GHOST} aria-[current=true]:border-cyan-300/60 aria-[current=true]:text-white`}
        >
          Rodada {round.roundNo}
        </button>
      ))}
    </nav>
  );
}

function ApprovedBox({
  hash,
  text,
  onNew,
}: Readonly<{ hash: string; text: string; onNew: () => void }>) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  return (
    <div
      role="status"
      className="space-y-2 rounded-lg border border-emerald-400/30 bg-emerald-400/10 p-3 text-sm text-emerald-100"
    >
      <p className="font-medium">Prompt aprovado ({hash.slice(0, 12)}).</p>
      <p>
        Nada foi executado. Escolha abaixo onde lançar; só o seu clique em "Aprovar e executar"
        executa.
      </p>
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={() => void copy()} className={BTN_GHOST}>
          {copied ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
          {copied ? "Copiado" : "Copiar prompt"}
        </button>
        <button type="button" onClick={onNew} className={BTN_GHOST}>
          Nova sessão
        </button>
      </div>
    </div>
  );
}

export interface StudioResultProps {
  controller: EstudioPromptController;
  view: RoundProgress;
}

function LoadError({ onRetry }: Readonly<{ onRetry: () => void }>) {
  return (
    <div role="alert" className={`${ALERT_BOX} space-y-2`}>
      <p>Não consegui carregar o prompt desta rodada.</p>
      <button type="button" onClick={onRetry} className={BTN_GHOST}>
        Tentar carregar de novo
      </button>
    </div>
  );
}

/** Prompt editável, histórico de versões, apontamentos, ajuste (nova rodada) e aprovação. */
export function StudioResult({ controller, view }: Readonly<StudioResultProps>) {
  const { detail, draftText, progress, approval, busy, running } = controller;
  const [instruction, setInstruction] = useState("");

  if (detail.isPending) {
    return (
      <p role="status" className="text-sm text-[#9fb3d6]">
        Carregando o prompt...
      </p>
    );
  }
  if (!detail.data) return <LoadError onRetry={() => void detail.refetch()} />;

  const original = detail.data.prompt_text ?? "";
  const edited = draftText !== original;
  const tooLong = draftText.length > PROMPT_LIMIT;
  const roundsUsed = progress.rounds.length;
  const limitReached = roundsUsed >= ROUND_LIMIT;
  const approved = approval?.roundId === view.roundId && approval.text === draftText;
  const idle = !busy && !running;
  const missing = unavailableReviewers(detail.data);

  function answer(question: string) {
    setInstruction(
      (current) => `${current}${current ? "\n" : ""}Pergunta: ${question}\nResposta: `
    );
  }

  function submitAdjust() {
    controller.nextRound(instruction);
    setInstruction("");
  }

  return (
    <div className="space-y-5">
      <VersionHistory
        rounds={progress.rounds}
        selectedId={view.roundId}
        onSelect={controller.selectRound}
      />

      {missing.length > 0 && (
        <p role="status" className={ALERT_BOX}>
          Revisor indisponível nesta rodada: {missing.join(", ")}.
        </p>
      )}

      <PromptEditor
        roundNo={view.roundNo}
        value={draftText}
        original={original}
        onChange={controller.setDraft}
        flagged={controller.secretSpans}
      />

      <StudioFindings groups={findingGroups(detail.data)} onAnswer={answer} />

      <AdjustForm
        instruction={instruction}
        onInstruction={setInstruction}
        roundsUsed={roundsUsed}
        canSubmit={(instruction.trim() !== "" || edited) && idle && !limitReached}
        limitReached={limitReached}
        onSubmit={submitAdjust}
      />

      {approved && approval ? (
        <>
          <ApprovedBox hash={approval.hash} text={approval.text} onNew={controller.reset} />
          {controller.sessionId && (
            <StudioLaunch
              sessionId={controller.sessionId}
              promptHash={approval.hash}
              onAdapt={controller.adaptTo}
              adaptDisabled={!idle || limitReached}
            />
          )}
        </>
      ) : (
        <button
          type="button"
          onClick={controller.approve}
          disabled={!idle || tooLong || draftText.trim() === ""}
          className={BTN_PRIMARY}
        >
          Aprovar prompt
        </button>
      )}
    </div>
  );
}
