import { CheckCircle2, ClipboardList, XCircle } from "lucide-react";
import type { AuroraToolCall } from "../../types/aurora";

function ToolChip({ call }: Readonly<{ call: AuroraToolCall }>) {
  const Icon = call.ok ? CheckCircle2 : XCircle;
  const tone = call.ok
    ? "border-emerald-400/25 bg-emerald-500/5 text-emerald-100/80"
    : "border-rose-400/30 bg-rose-500/10 text-rose-100";
  return (
    <li
      title={call.args_resumo}
      aria-label={`Ferramenta ${call.name}: ${call.ok ? "ok" : "falhou"}. ${call.args_resumo}`}
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] ${tone}`}
    >
      <Icon size={10} aria-hidden="true" />
      <span>{call.name}</span>
    </li>
  );
}

/** Chips pequenos das ferramentas que a Aurora usou numa resposta. */
export function ToolChips({
  calls,
  className = "",
}: Readonly<{ calls: readonly AuroraToolCall[]; className?: string }>) {
  if (calls.length === 0) return null;
  return (
    <ul aria-label="Ferramentas usadas" className={`flex flex-wrap gap-1.5 ${className}`}>
      {calls.map((call, index) => (
        <ToolChip key={`${call.name}-${index}`} call={call} />
      ))}
    </ul>
  );
}

export function PlanNotice({
  planId,
  className = "",
}: Readonly<{ planId: string; className?: string }>) {
  return (
    <p
      role="status"
      className={`flex items-center gap-1.5 rounded-full border border-amber-300/25 bg-amber-400/5 px-2.5 py-0.5 text-[11px] text-amber-100/90 ${className}`}
    >
      <ClipboardList size={11} aria-hidden="true" />
      <span>
        Plano aguardando sua decisão <span className="text-amber-200/60">(#{planId})</span>
      </span>
    </p>
  );
}
