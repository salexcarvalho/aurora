import { motion } from "framer-motion";
import { ListPlus } from "lucide-react";
import { AgentAvatar } from "./AgentAvatar";
import { StatusBadge } from "./badges";
import { agentTheme } from "../data/agentColors";
import type { Agent, AgentStatus } from "../types";

interface Props {
  agent: Pick<Agent, "name" | "role" | "color">;
  status?: AgentStatus;
  summary?: string;
  suggestedActions?: string[];
  speaking?: boolean;
  onCreateTask?: (text: string) => void;
}

export function AgentCard({
  agent,
  status,
  summary,
  suggestedActions = [],
  speaking = false,
  onCreateTask,
}: Props) {
  const theme = agentTheme(agent.color);
  return (
    <motion.div
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35 }}
      className={`rounded-2xl border border-neutral-800 bg-neutral-900/60 p-4 ring-1 ${
        speaking ? theme.ring : "ring-transparent"
      }`}
    >
      {/*
        A capacidade é o título; a persona não aparece. Os especialistas viraram
        skills que o orquestrador aciona — `agent.name` continua existindo como
        rótulo interno de roteamento, mas não é mais identidade de interface.
      */}
      <div className="flex items-center gap-3">
        <AgentAvatar name={agent.role} color={agent.color} pulsing={speaking} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className={`truncate font-semibold ${theme.text}`}>{agent.role}</span>
            {status && <StatusBadge status={status} />}
          </div>
        </div>
      </div>

      {summary && <p className="mt-3 text-sm text-neutral-300 leading-relaxed">{summary}</p>}

      {suggestedActions.length > 0 && (
        <ul className="mt-3 space-y-1.5">
          {suggestedActions.map((action, i) => {
            const blocked = action.startsWith("⚠️");
            return (
              <li
                key={i}
                className={`group flex items-start gap-2 text-xs rounded-lg px-2 py-1.5 ${
                  blocked
                    ? "bg-red-500/10 text-red-300 ring-1 ring-red-500/20"
                    : "bg-neutral-800/50 text-neutral-300"
                }`}
              >
                <span className="flex-1">{action}</span>
                {!blocked && onCreateTask && (
                  <button
                    onClick={() => onCreateTask(action)}
                    title="Criar tarefa"
                    className="opacity-0 group-hover:opacity-100 transition text-sky-400 hover:text-sky-300"
                  >
                    <ListPlus size={14} />
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </motion.div>
  );
}
