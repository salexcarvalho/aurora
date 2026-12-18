/** Estados possíveis de um agente. Rótulos em PT-BR ficam em `statusMeta.ts`. */
export type AgentState =
  "idle" | "analyzing" | "executing" | "awaiting_approval" | "done" | "failed";

export const AGENT_STATES: readonly AgentState[] = [
  "idle",
  "analyzing",
  "executing",
  "awaiting_approval",
  "done",
  "failed",
];

export type SquadAgent = {
  id: string;
  name: string;
  role: string;
  status: AgentState;
  /** Descrição curta da tarefa atual, quando houver. */
  task?: string;
};

export type Handoff = {
  id: string;
  fromAgentId: string;
  toAgentId: string;
  /** Instante ISO 8601. */
  at: string;
  note: string;
};

export type Activity = {
  id: string;
  agentId: string;
  /** Instante ISO 8601. */
  at: string;
  message: string;
};

export type ArtifactKind = "document" | "dataset" | "report";

export type Artifact = {
  id: string;
  name: string;
  kind: ArtifactKind;
  agentId: string;
  /** Instante ISO 8601. */
  at: string;
};

export type Squad = {
  id: string;
  name: string;
  objective: string;
  agents: SquadAgent[];
  handoffs: Handoff[];
  activities: Activity[];
  artifacts: Artifact[];
};

export type SquadsState = { squads: Squad[] };

/** Eventos que uma futura fonte (SSE/WebSocket) poderá emitir. */
export type SquadEvent =
  | { type: "squad_added"; squad: Squad }
  | {
      type: "agent_status_changed";
      squadId: string;
      agentId: string;
      status: AgentState;
      task?: string;
    }
  | { type: "activity_logged"; squadId: string; activity: Activity }
  | { type: "handoff_recorded"; squadId: string; handoff: Handoff }
  | { type: "artifact_added"; squadId: string; artifact: Artifact };

export type SquadEventType = SquadEvent["type"];

export type SquadEventListener = (event: SquadEvent) => void;

/** Contrato de uma fonte de eventos de squad (mock, SSE ou WebSocket). */
export interface SquadEventSource {
  /** Registra um ouvinte; devolve a função que cancela o registro. */
  subscribe(listener: SquadEventListener): () => void;
  /** Encerra a fonte e libera recursos. Idempotente. */
  close(): void;
}
