import { motion } from "framer-motion";
import { agentTheme } from "../../data/agentColors";
import { agentIcon } from "../../data/agentIcons";
import type { Agent, AgentStatus } from "../../types";

export type DockState = "idle" | "active" | "done";

interface Props {
  agents: Agent[];
  /** id do agente falando agora (acende em destaque) */
  activeId?: string | null;
  /** ids que já responderam */
  doneIds: Set<string>;
  statusById?: Record<string, AgentStatus>;
  onSelect?: (id: string) => void;
}

const STATUS_RING: Record<AgentStatus, string> = {
  OK: "ring-emerald-400/60",
  Atenção: "ring-amber-400/60",
  Crítico: "ring-red-400/60",
  Pendente: "ring-slate-400/40",
};

function shortAgentName(name: string) {
  if (name.startsWith("Homem de ")) return name.replace("Homem de ", "");
  if (name.startsWith("Homem-")) return name.replace("Homem-", "");
  return name.split(" ")[0];
}

export function AgentDock({ agents, activeId, doneIds, statusById = {}, onSelect }: Props) {
  // Aurora (order 0) é o orquestrador; o dock mostra os 16 incluindo ele.
  const ordered = [...agents].sort((a, b) => a.order - b.order);

  return (
    <div className="design-agent-dock rounded-lg border border-cyan-500/15 bg-slate-950/55 px-4 py-3 backdrop-blur-md">
      <div className="mb-2 flex items-center gap-1.5 px-1">
        <span className="text-[10px] uppercase tracking-[0.3em] text-cyan-300/80">Agentes</span>
        <span className="text-[10px] text-slate-600">· {agents.length}</span>
      </div>
      <div className="flex gap-2 overflow-x-auto pb-1">
        {ordered.map((a, i) => {
          const theme = agentTheme(a.color);
          const Icon = agentIcon(a.id);
          const isActive = activeId === a.id;
          const isDone = doneIds.has(a.id);
          const status = statusById[a.id];
          return (
            <motion.button
              key={a.id}
              onClick={() => onSelect?.(a.id)}
              title={`${a.name} — ${a.role}`}
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: i * 0.03 }}
              className="group relative flex w-[68px] shrink-0 flex-col items-center gap-1"
            >
              <span
                className={`relative flex h-12 w-12 items-center justify-center rounded-full bg-gradient-to-br ${theme.gradient} transition
                  ${isActive ? `ring-2 ${theme.ring} shadow-[0_0_24px_-3px_rgba(34,211,238,0.95)] animate-pulseGlow scale-105` : ""}
                  ${!isActive && status ? `ring-2 ${STATUS_RING[status]}` : ""}
                  ${!isActive && !isDone && !status ? "opacity-60 group-hover:opacity-100" : ""}`}
              >
                <Icon size={18} className="text-white" />
                {isDone && !isActive && (
                  <span className="absolute -bottom-0.5 -right-0.5 w-3 h-3 rounded-full bg-emerald-400 ring-2 ring-slate-900" />
                )}
              </span>
              <span
                className={`w-full truncate text-center text-[9px] leading-tight ${isActive ? "text-cyan-100" : "text-slate-500 group-hover:text-slate-200"}`}
              >
                {shortAgentName(a.name)}
              </span>
            </motion.button>
          );
        })}
      </div>
    </div>
  );
}
