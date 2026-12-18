import type { Squad, SquadEvent, SquadsState } from "./types";

const SQUAD_ALFA = "squad-alfa";
const SQUAD_BETA = "squad-beta";

function squad(id: string, name: string, objective: string, agentCount: number): Squad {
  const roles = ["Triagem", "Análise", "Execução", "Revisão"];
  return {
    id,
    name,
    objective,
    agents: Array.from({ length: agentCount }, (_, index) => {
      const number = String(index + 1).padStart(2, "0");
      return {
        id: `${id}-agente-${number}`,
        name: `Agente ${number}`,
        role: roles[index % roles.length],
        status: "idle" as const,
      };
    }),
    handoffs: [],
    activities: [],
    artifacts: [],
  };
}

export const MOCK_INITIAL_STATE: SquadsState = {
  squads: [
    squad(SQUAD_ALFA, "Squad Alfa", "Objetivo fictício A: preparar um relatório de exemplo.", 3),
    squad(
      SQUAD_BETA,
      "Squad Beta",
      "Objetivo fictício B: validar um conjunto de dados de exemplo.",
      2
    ),
  ],
};

const a1 = `${SQUAD_ALFA}-agente-01`;
const a2 = `${SQUAD_ALFA}-agente-02`;
const a3 = `${SQUAD_ALFA}-agente-03`;
const b1 = `${SQUAD_BETA}-agente-01`;
const b2 = `${SQUAD_BETA}-agente-02`;

/** Roteiro fictício e determinístico. Cobre os seis estados. */
export const MOCK_EVENTS: readonly SquadEvent[] = [
  {
    type: "agent_status_changed",
    squadId: SQUAD_ALFA,
    agentId: a1,
    status: "analyzing",
    task: "Lendo o pedido de exemplo",
  },
  {
    type: "activity_logged",
    squadId: SQUAD_ALFA,
    activity: {
      id: "act-1",
      agentId: a1,
      at: "2026-01-01T09:00:00Z",
      message: "Iniciou a análise do pedido.",
    },
  },
  {
    type: "handoff_recorded",
    squadId: SQUAD_ALFA,
    handoff: {
      id: "ho-1",
      fromAgentId: a1,
      toAgentId: a2,
      at: "2026-01-01T09:02:00Z",
      note: "Escopo definido, segue para execução.",
    },
  },
  { type: "agent_status_changed", squadId: SQUAD_ALFA, agentId: a1, status: "done" },
  {
    type: "agent_status_changed",
    squadId: SQUAD_ALFA,
    agentId: a2,
    status: "executing",
    task: "Montando o rascunho",
  },
  {
    type: "agent_status_changed",
    squadId: SQUAD_BETA,
    agentId: b1,
    status: "executing",
    task: "Validando linhas de exemplo",
  },
  {
    type: "artifact_added",
    squadId: SQUAD_ALFA,
    artifact: {
      id: "art-1",
      name: "rascunho-exemplo.md",
      kind: "document",
      agentId: a2,
      at: "2026-01-01T09:05:00Z",
    },
  },
  {
    type: "agent_status_changed",
    squadId: SQUAD_ALFA,
    agentId: a2,
    status: "awaiting_approval",
    task: "Rascunho pronto para revisão",
  },
  {
    type: "activity_logged",
    squadId: SQUAD_ALFA,
    activity: {
      id: "act-2",
      agentId: a2,
      at: "2026-01-01T09:06:00Z",
      message: "Pediu aprovação do rascunho.",
    },
  },
  {
    type: "agent_status_changed",
    squadId: SQUAD_BETA,
    agentId: b1,
    status: "failed",
    task: "Formato de entrada inválido",
  },
  {
    type: "handoff_recorded",
    squadId: SQUAD_BETA,
    handoff: {
      id: "ho-2",
      fromAgentId: b1,
      toAgentId: b2,
      at: "2026-01-01T09:07:00Z",
      note: "Falha registrada, segue para revisão.",
    },
  },
  {
    type: "artifact_added",
    squadId: SQUAD_BETA,
    artifact: {
      id: "art-2",
      name: "relatorio-erros.csv",
      kind: "dataset",
      agentId: b1,
      at: "2026-01-01T09:07:30Z",
    },
  },
  {
    type: "agent_status_changed",
    squadId: SQUAD_ALFA,
    agentId: a3,
    status: "analyzing",
    task: "Preparando a revisão",
  },
];
