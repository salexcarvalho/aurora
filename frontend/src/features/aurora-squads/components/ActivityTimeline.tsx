import { ArrowRight, Activity as ActivityIcon } from "lucide-react";
import { formatTime } from "../statusMeta";
import type { Activity, Handoff, SquadAgent } from "../types";

type Props = {
  agents: SquadAgent[];
  activities: Activity[];
  handoffs: Handoff[];
};

type Entry =
  | { kind: "activity"; id: string; at: string; item: Activity }
  | { kind: "handoff"; id: string; at: string; item: Handoff };

function buildEntries(activities: Activity[], handoffs: Handoff[]): Entry[] {
  const entries: Entry[] = [
    ...activities.map((item) => ({ kind: "activity" as const, id: item.id, at: item.at, item })),
    ...handoffs.map((item) => ({ kind: "handoff" as const, id: item.id, at: item.at, item })),
  ];
  return entries.sort((left, right) => left.at.localeCompare(right.at));
}

export function ActivityTimeline({ agents, activities, handoffs }: Readonly<Props>) {
  const nameOf = (id: string) => agents.find((agent) => agent.id === id)?.name ?? id;
  const entries = buildEntries(activities, handoffs);

  if (entries.length === 0) {
    return <p className="text-sm text-aurora-ivory-dim">Nenhuma atividade registrada.</p>;
  }

  return (
    <ol aria-label="Linha do tempo de atividades" className="space-y-3">
      {entries.map((entry) => (
        <li key={`${entry.kind}-${entry.id}`} className="flex gap-3 text-sm">
          <time
            className="w-16 shrink-0 font-mono text-xs text-aurora-ivory-dim"
            dateTime={entry.at}
          >
            {formatTime(entry.at)}
          </time>
          {entry.kind === "handoff" ? (
            <p className="text-aurora-ivory">
              <span className="inline-flex items-center gap-1 font-medium text-aurora-copper">
                <ArrowRight className="h-3 w-3" aria-hidden="true" />
                Handoff: {nameOf(entry.item.fromAgentId)} → {nameOf(entry.item.toAgentId)}
              </span>
              <span className="block text-xs text-aurora-ivory-dim">{entry.item.note}</span>
            </p>
          ) : (
            <p className="text-aurora-ivory">
              <span className="inline-flex items-center gap-1 font-medium">
                <ActivityIcon className="h-3 w-3" aria-hidden="true" />
                {nameOf(entry.item.agentId)}
              </span>
              <span className="block text-xs text-aurora-ivory-dim">{entry.item.message}</span>
            </p>
          )}
        </li>
      ))}
    </ol>
  );
}
