import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { ClipboardList, Lock } from "lucide-react";
import { AuroraApiError, auroraApi } from "../../lib/auroraApi";
import type {
  AuroraPlanCard,
  AuroraPlanDecision,
  AuroraPlanDecisionResult,
} from "../../types/aurora";

export interface PlanApprovalCardProps {
  plan: AuroraPlanCard;
  /** Ajustar: o pai pré-preenche a caixa de texto com o id do plano. */
  onAdjust: (planId: string) => void;
  /** Chamado após a decisão ser registrada no backend. */
  onDecided?: (decision: AuroraPlanDecision, result: AuroraPlanDecisionResult) => void;
}

type Outcome =
  | { kind: "none" }
  | { kind: "approved"; result: AuroraPlanDecisionResult }
  | { kind: "rejected" }
  | { kind: "expired" };

const HTTP_GONE = 410;
const BUTTON_BASE =
  "rounded-full border px-3 py-1 text-[11px] transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80 disabled:cursor-not-allowed disabled:opacity-40";
const APPROVE_TONE =
  "border-emerald-400/40 bg-emerald-500/15 text-emerald-100 hover:bg-emerald-500/25";
const NEUTRAL_TONE = "border-[#24406b] bg-[#0d1d3a] text-[#cfe4ff] hover:bg-[#12305a]";
const REJECT_TONE = "border-rose-400/30 bg-rose-500/10 text-rose-100 hover:bg-rose-500/20";

/** Passa a true quando `expires_at` é atingido, mesmo sem nova resposta do backend. */
function useIsExpired(plan: AuroraPlanCard): boolean {
  const expiresAt = plan.expires_at ? Date.parse(plan.expires_at) : Number.NaN;
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (Number.isNaN(expiresAt)) return;
    const wait = expiresAt - Date.now();
    if (wait <= 0) return;
    const timer = setTimeout(() => setNow(Date.now()), wait + 50);
    return () => clearTimeout(timer);
  }, [expiresAt]);
  return plan.expired || (!Number.isNaN(expiresAt) && now >= expiresAt);
}

function outcomeText(outcome: Outcome): string | null {
  switch (outcome.kind) {
    case "approved": {
      const { run_id: runId, run_state: runState } = outcome.result;
      if (!runId) return "Aprovado, mas nenhuma execução foi despachada.";
      return `Executando (run #${runId})${runState ? ` · ${runState}` : ""}`;
    }
    case "rejected":
      return "Recusado.";
    case "expired":
      return "Plano expirado, peça de novo.";
    default:
      return null;
  }
}

export function PlanApprovalCard({ plan, onAdjust, onDecided }: Readonly<PlanApprovalCardProps>) {
  const [outcome, setOutcome] = useState<Outcome>({ kind: "none" });
  const [error, setError] = useState<string | null>(null);
  const timedOut = useIsExpired(plan);
  const decide = useMutation({
    mutationFn: (decision: AuroraPlanDecision) => auroraApi.decidePlan(plan.id, decision),
  });

  async function submit(decision: AuroraPlanDecision) {
    setError(null);
    try {
      const result = await decide.mutateAsync(decision);
      setOutcome(decision === "approved" ? { kind: "approved", result } : { kind: "rejected" });
      onDecided?.(decision, result);
    } catch (err) {
      if (err instanceof AuroraApiError && err.status === HTTP_GONE) {
        setOutcome({ kind: "expired" });
      } else {
        setError(
          err instanceof Error && err.message ? err.message : "Falha ao registrar a decisão."
        );
      }
    }
  }

  const effective: Outcome = timedOut && outcome.kind === "none" ? { kind: "expired" } : outcome;
  const finalText = outcomeText(effective);
  const busy = decide.isPending;

  return (
    <section
      aria-label={`Plano #${plan.id}: ${plan.titulo}`}
      className="w-full max-w-[560px] rounded-2xl border border-amber-300/25 bg-[#0a1428]/80 p-3 text-left"
    >
      <header className="flex items-start gap-2">
        <ClipboardList size={14} className="mt-0.5 shrink-0 text-amber-200/80" aria-hidden="true" />
        <div className="min-w-0">
          <h3 className="text-[13px] font-medium text-[#e4eeff]">{plan.titulo}</h3>
          <p className="text-[11px] text-[#7f93b8]">
            Projeto {plan.projeto} · plano #{plan.id}
          </p>
        </div>
      </header>

      <ol className="mt-2 list-decimal space-y-0.5 pl-9 text-[12px] text-[#b9cdf0]">
        {plan.passos.map((passo, index) => (
          <li key={`${index}-${passo}`}>{passo}</li>
        ))}
      </ol>

      {finalText ? (
        <p role="status" className="mt-2 pl-6 text-[12px] text-amber-100/90">
          {finalText}
        </p>
      ) : (
        <PlanActions
          plan={plan}
          busy={busy}
          error={error}
          onDecide={(decision) => void submit(decision)}
          onAdjust={() => onAdjust(plan.id)}
        />
      )}
    </section>
  );
}

function PlanActions({
  plan,
  busy,
  error,
  onDecide,
  onAdjust,
}: Readonly<{
  plan: AuroraPlanCard;
  busy: boolean;
  error: string | null;
  onDecide: (decision: AuroraPlanDecision) => void;
  onAdjust: () => void;
}>) {
  return (
    <div className="mt-2 pl-6">
      {plan.restricted && (
        <p className="mb-1.5 flex items-center gap-1.5 text-[11px] text-amber-100/80">
          <Lock size={11} aria-hidden="true" />
          <span>Projeto restrito: somente leitura nesta fase.</span>
        </p>
      )}
      <div role="group" aria-label="Decisão do plano" className="flex flex-wrap gap-1.5">
        {!plan.restricted && (
          <button
            type="button"
            disabled={busy}
            onClick={() => onDecide("approved")}
            className={`${BUTTON_BASE} ${APPROVE_TONE}`}
          >
            Aprovar e executar
          </button>
        )}
        <button
          type="button"
          disabled={busy}
          onClick={onAdjust}
          className={`${BUTTON_BASE} ${NEUTRAL_TONE}`}
        >
          Ajustar
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => onDecide("rejected")}
          className={`${BUTTON_BASE} ${REJECT_TONE}`}
        >
          Recusar
        </button>
      </div>
      {error && (
        <p role="alert" className="mt-1.5 text-[11px] text-rose-200">
          {error}
        </p>
      )}
    </div>
  );
}
