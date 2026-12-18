import { STATUS_META } from "../statusMeta";
import type { SquadAgent } from "../types";
import { SquadAvatar } from "./SquadAvatar";

export function AgentStatus({ agent }: Readonly<{ agent: SquadAgent }>) {
  const meta = STATUS_META[agent.status];
  const Icon = meta.icon;
  const badgeLabel = agent.name.replace(/\D/g, "") || agent.name.slice(0, 2);

  return (
    <div className="flex items-center gap-3" data-status={agent.status}>
      <SquadAvatar label={badgeLabel} status={agent.status} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium text-aurora-ivory">{agent.name}</p>
        <p className="truncate text-xs text-aurora-ivory-dim">
          {agent.role}
          {agent.task ? ` · ${agent.task}` : ""}
        </p>
      </div>
      <span
        role="status"
        aria-label={`${agent.name}: ${meta.label}`}
        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs ${meta.badge}`}
      >
        <Icon className="h-3 w-3" aria-hidden="true" />
        {meta.label}
      </span>
    </div>
  );
}
