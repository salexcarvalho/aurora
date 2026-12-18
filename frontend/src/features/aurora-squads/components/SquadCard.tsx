import type { AgentState, Squad } from "../types";
import { STATUS_META } from "../statusMeta";
import { AgentStatus } from "./AgentStatus";

const PRIORITY: readonly AgentState[] = ["failed", "awaiting_approval", "executing", "analyzing"];

/** Estado agregado do squad: o mais urgente vence; todos concluídos = concluído; senão parado. */
export function summarizeSquad(squad: Squad): AgentState {
  const statuses = squad.agents.map((agent) => agent.status);
  const urgent = PRIORITY.find((state) => statuses.includes(state));
  if (urgent) return urgent;
  if (statuses.length > 0 && statuses.every((state) => state === "done")) return "done";
  return "idle";
}

export function SquadCard({ squad }: Readonly<{ squad: Squad }>) {
  const summary = summarizeSquad(squad);
  const meta = STATUS_META[summary];
  const Icon = meta.icon;
  const titleId = `squad-title-${squad.id}`;

  return (
    <article
      aria-labelledby={titleId}
      data-summary={summary}
      className="rounded-xl border border-aurora-navy-line bg-aurora-navy-soft/70 p-4"
    >
      <header className="mb-3 flex items-start justify-between gap-3">
        <div>
          <h3 id={titleId} className="text-base font-semibold text-aurora-ivory">
            {squad.name}
          </h3>
          <p className="text-xs text-aurora-ivory-dim">{squad.objective}</p>
        </div>
        <span
          className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-xs ${meta.badge}`}
        >
          <Icon className="h-3 w-3" aria-hidden="true" />
          <span>Squad: {meta.label}</span>
        </span>
      </header>
      <ul className="space-y-3" aria-label={`Agentes de ${squad.name}`}>
        {squad.agents.map((agent) => (
          <li key={agent.id}>
            <AgentStatus agent={agent} />
          </li>
        ))}
      </ul>
    </article>
  );
}
