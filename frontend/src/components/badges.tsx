import type { AgentStatus, Priority } from "../types";

const STATUS_STYLE: Record<AgentStatus, string> = {
  OK: "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30",
  Atenção: "bg-amber-500/15 text-amber-300 ring-amber-500/30",
  Crítico: "bg-red-500/15 text-red-300 ring-red-500/30",
  Pendente: "bg-slate-500/15 text-slate-300 ring-slate-500/30",
};

export function StatusBadge({ status }: { status: AgentStatus }) {
  return (
    <span
      className={`text-[10px] uppercase tracking-wider px-2 py-0.5 rounded-full ring-1 ${STATUS_STYLE[status]}`}
    >
      {status}
    </span>
  );
}

const PRIORITY_STYLE: Record<Priority, string> = {
  high: "bg-red-500/15 text-red-300 ring-red-500/30",
  medium: "bg-amber-500/15 text-amber-300 ring-amber-500/30",
  low: "bg-sky-500/15 text-sky-300 ring-sky-500/30",
};

const PRIORITY_LABEL: Record<Priority, string> = {
  high: "alta",
  medium: "média",
  low: "baixa",
};

export function PriorityBadge({ priority }: { priority: Priority }) {
  return (
    <span
      className={`text-[10px] uppercase tracking-wider px-2 py-0.5 rounded-full ring-1 ${PRIORITY_STYLE[priority]}`}
    >
      {PRIORITY_LABEL[priority]}
    </span>
  );
}
