import { useEffect, useRef } from "react";
import { CheckCircle2, CircleAlert, Loader2 } from "lucide-react";
import {
  failureText,
  reviewerLine,
  type ReviewerProgress,
  type RoundProgress,
} from "./studioModel";
import { ALERT_BOX, BTN_GHOST, BTN_PRIMARY, HINT, SECTION_TITLE } from "./studioUi";

function ReviewerIcon({ status }: Readonly<{ status: ReviewerProgress["status"] }>) {
  if (status === "running") {
    return <Loader2 size={14} aria-hidden="true" className="animate-spin text-cyan-300" />;
  }
  if (status === "failed")
    return <CircleAlert size={14} aria-hidden="true" className="text-amber-300" />;
  return <CheckCircle2 size={14} aria-hidden="true" className="text-emerald-300" />;
}

/** Texto do Opus crescendo (v3). Fica fora da região `aria-live` (não anuncia a cada trecho); o final o substitui. */
function PartialText({ text }: Readonly<{ text: string }>) {
  const box = useRef<HTMLPreElement>(null);
  useEffect(() => {
    const element = box.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [text]);
  return (
    <div className="space-y-1">
      <p className={HINT}>Aurora escrevendo o prompt (parcial; o texto final substitui este).</p>
      <pre
        ref={box}
        aria-label="Texto parcial do prompt"
        tabIndex={0}
        className="max-h-64 overflow-y-auto whitespace-pre-wrap break-words rounded-lg border border-[#16294a] bg-[#081022]/60 p-3 font-sans text-sm text-[#dbe7ff] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80"
      >
        {text}
      </pre>
    </div>
  );
}

export interface StudioProgressPanelProps {
  round: RoundProgress;
  busy: boolean;
  onCancel: () => void;
  onRetry: () => void;
}

/** Progresso por revisor (SSE). Só texto: os agentes não falam. */
export function StudioProgressPanel({
  round,
  busy,
  onCancel,
  onRetry,
}: Readonly<StudioProgressPanelProps>) {
  const running = round.status === "running";
  return (
    <section aria-labelledby="studio-progress-title" className="space-y-3">
      <h3 id="studio-progress-title" className={SECTION_TITLE}>
        Rodada {round.roundNo}
      </h3>

      <div role="status" aria-live="polite">
        <ul className="space-y-1.5 text-sm text-[#dbe7ff]">
          {round.reviewers.map((reviewer) => (
            <li key={reviewer.role} className="flex items-center gap-2">
              <ReviewerIcon status={reviewer.status} />
              <span>{reviewerLine(reviewer)}</span>
            </li>
          ))}
          {round.consolidating && (
            <li className="flex items-center gap-2">
              <Loader2 size={14} aria-hidden="true" className="animate-spin text-cyan-300" />
              <span>Aurora consolidando...</span>
            </li>
          )}
          {running && round.reviewers.length === 0 && !round.consolidating && (
            <li className="text-[#9fb3d6]">Aguardando a squad...</li>
          )}
        </ul>
      </div>

      {running && round.partialText && <PartialText text={round.partialText} />}

      {running && (
        <button type="button" onClick={onCancel} disabled={busy} className={BTN_GHOST}>
          Cancelar rodada
        </button>
      )}

      {round.status === "failed" && (
        <div role="alert" className={`${ALERT_BOX} space-y-2`}>
          <p>{failureText(round.failureKind)}</p>
          <button type="button" onClick={onRetry} disabled={busy} className={BTN_PRIMARY}>
            Tentar de novo
          </button>
        </div>
      )}

      {round.status === "cancelled" && (
        <div role="status" className="space-y-2 text-sm text-[#9fb3d6]">
          <p>Rodada cancelada. Nada foi executado.</p>
          <button type="button" onClick={onRetry} disabled={busy} className={BTN_GHOST}>
            Tentar de novo
          </button>
        </div>
      )}
    </section>
  );
}
