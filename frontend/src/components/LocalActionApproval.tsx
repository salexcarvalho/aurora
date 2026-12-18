import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { ShieldQuestion } from "lucide-react";
import { msUntilExpiry } from "../lib/localAgentFlow";
import type { LocalPending } from "../lib/localAgentsApi";

export interface LocalActionApprovalProps {
  pending: LocalPending;
  onApprove: () => void;
  onDeny: () => void;
  /** Decisão em andamento: desabilita os botões. */
  busy?: boolean;
  /** Chamado quando a contagem regressiva chega a zero. */
  onExpire?: () => void;
}

const TICK_MS = 1000;
const MS_PER_SECOND = 1000;
const BUTTON_BASE =
  "rounded-full border px-4 py-1.5 text-[12px] transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80 disabled:cursor-not-allowed disabled:opacity-40";
const APPROVE_TONE =
  "border-emerald-400/40 bg-emerald-500/15 text-emerald-100 hover:bg-emerald-500/25";
const DENY_TONE = "border-rose-400/30 bg-rose-500/10 text-rose-100 hover:bg-rose-500/20";

/** Segundos restantes até `expires_at` (null se a data for inválida). */
function useSecondsLeft(pending: LocalPending, onExpire?: () => void): number | null {
  const [left, setLeft] = useState<number | null>(() => secondsFrom(pending));
  useEffect(() => {
    setLeft(secondsFrom(pending));
    if (msUntilExpiry(pending) === null) return;
    const timer = setInterval(() => {
      const next = secondsFrom(pending);
      setLeft(next);
      if (next === 0) {
        clearInterval(timer);
        onExpire?.();
      }
    }, TICK_MS);
    return () => clearInterval(timer);
  }, [pending, onExpire]);
  return left;
}

function secondsFrom(pending: LocalPending): number | null {
  const ms = msUntilExpiry(pending);
  return ms === null ? null : Math.ceil(ms / MS_PER_SECOND);
}

export function LocalActionApproval({
  pending,
  onApprove,
  onDeny,
  busy = false,
  onExpire,
}: Readonly<LocalActionApprovalProps>) {
  const secondsLeft = useSecondsLeft(pending, onExpire);
  const expired = secondsLeft === 0;

  return (
    <motion.section
      role="alertdialog"
      aria-modal="false"
      aria-labelledby="local-approval-title"
      aria-describedby="local-approval-preview"
      initial={{ opacity: 0, y: -8 }}
      animate={{ opacity: 1, y: 0 }}
      className="w-full max-w-md rounded-2xl border border-amber-300/30 bg-[#08142b]/95 p-4 text-[#cfe4ff] shadow-lg backdrop-blur"
    >
      <h2
        id="local-approval-title"
        className="flex items-center gap-2 text-[13px] font-semibold text-amber-100"
      >
        <ShieldQuestion aria-hidden="true" className="h-4 w-4" />
        Aprovação necessária
      </h2>
      <p id="local-approval-preview" className="mt-2 text-[13px] leading-snug">
        {pending.preview}
      </p>
      {pending.requires_phrase && (
        <p className="mt-2 text-[12px] text-amber-200">
          Diga: &quot;{pending.requires_phrase}&quot;
        </p>
      )}
      <p role="status" aria-live="polite" className="mt-2 text-[11px] text-slate-400">
        {expired
          ? "Expirou. Nada foi executado."
          : secondsLeft === null
            ? "Aguardando sua decisão."
            : `Expira em ${secondsLeft} s`}
      </p>
      <div className="mt-3 flex gap-2">
        <button
          type="button"
          onClick={onApprove}
          disabled={busy || expired}
          className={`${BUTTON_BASE} ${APPROVE_TONE}`}
        >
          Aprovar
        </button>
        <button
          type="button"
          onClick={onDeny}
          disabled={busy || expired}
          className={`${BUTTON_BASE} ${DENY_TONE}`}
        >
          Negar
        </button>
      </div>
    </motion.section>
  );
}
