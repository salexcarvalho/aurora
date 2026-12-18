import type { Squad, SquadEvent, SquadsState } from "./types";

export const EMPTY_STATE: SquadsState = { squads: [] };

function updateSquad(
  state: SquadsState,
  squadId: string,
  change: (squad: Squad) => Squad
): SquadsState {
  if (!state.squads.some((squad) => squad.id === squadId)) return state;
  return {
    squads: state.squads.map((squad) => (squad.id === squadId ? change(squad) : squad)),
  };
}

/** Reducer puro: aplica um evento e devolve um novo estado (ou o mesmo, se o alvo não existir). */
export function applySquadEvent(state: SquadsState, event: SquadEvent): SquadsState {
  switch (event.type) {
    case "squad_added":
      if (state.squads.some((squad) => squad.id === event.squad.id)) return state;
      return { squads: [...state.squads, event.squad] };
    case "agent_status_changed":
      return updateSquad(state, event.squadId, (squad) => ({
        ...squad,
        agents: squad.agents.map((agent) =>
          agent.id === event.agentId ? { ...agent, status: event.status, task: event.task } : agent
        ),
      }));
    case "activity_logged":
      return updateSquad(state, event.squadId, (squad) => ({
        ...squad,
        activities: [...squad.activities, event.activity],
      }));
    case "handoff_recorded":
      return updateSquad(state, event.squadId, (squad) => ({
        ...squad,
        handoffs: [...squad.handoffs, event.handoff],
      }));
    case "artifact_added":
      return updateSquad(state, event.squadId, (squad) => ({
        ...squad,
        artifacts: [...squad.artifacts, event.artifact],
      }));
    default:
      return state;
  }
}
