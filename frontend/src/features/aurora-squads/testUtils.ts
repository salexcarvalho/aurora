import { AGENT_STATES } from "./types";
import type { AgentState, Squad, SquadAgent } from "./types";

export function makeAgent(status: AgentState, id = "ag-1", name = "Agente 01"): SquadAgent {
  return { id, name, role: "Análise", status };
}

export function makeSquad(statuses: AgentState[] = ["idle"]): Squad {
  return {
    id: "sq-1",
    name: "Squad Teste",
    objective: "Objetivo de teste",
    agents: statuses.map((status, index) =>
      makeAgent(status, `ag-${index + 1}`, `Agente ${String(index + 1).padStart(2, "0")}`)
    ),
    handoffs: [],
    activities: [],
    artifacts: [],
  };
}

export const STATE_LABELS: Record<AgentState, string> = {
  idle: "parado",
  analyzing: "analisando",
  executing: "executando",
  awaiting_approval: "aguardando aprovação",
  done: "concluído",
  failed: "falha",
};

export const ALL_STATES = AGENT_STATES;
