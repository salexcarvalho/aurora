import { describe, expect, it } from "vitest";
import {
  MockSquadEventSource,
  createSseEventSource,
  createWebSocketEventSource,
} from "./eventSources";
import { MOCK_EVENTS, MOCK_INITIAL_STATE } from "./mockData";
import { applySquadEvent, EMPTY_STATE } from "./reducer";
import { makeSquad } from "./testUtils";
import type { SquadEvent, SquadsState } from "./types";

const base: SquadsState = { squads: [makeSquad(["idle"])] };

describe("applySquadEvent", () => {
  it("squad_added adiciona e ignora duplicado", () => {
    const squad = makeSquad(["idle"]);
    const added = applySquadEvent(EMPTY_STATE, { type: "squad_added", squad });
    expect(added.squads).toHaveLength(1);
    expect(applySquadEvent(added, { type: "squad_added", squad })).toBe(added);
  });

  it("agent_status_changed atualiza status e tarefa sem mutar o original", () => {
    const next = applySquadEvent(base, {
      type: "agent_status_changed",
      squadId: "sq-1",
      agentId: "ag-1",
      status: "executing",
      task: "Trabalhando",
    });
    expect(next.squads[0].agents[0]).toMatchObject({ status: "executing", task: "Trabalhando" });
    expect(base.squads[0].agents[0].status).toBe("idle");
  });

  it("activity_logged acrescenta atividade", () => {
    const next = applySquadEvent(base, {
      type: "activity_logged",
      squadId: "sq-1",
      activity: { id: "a", agentId: "ag-1", at: "2026-01-01T00:00:00Z", message: "x" },
    });
    expect(next.squads[0].activities).toHaveLength(1);
  });

  it("handoff_recorded acrescenta handoff", () => {
    const next = applySquadEvent(base, {
      type: "handoff_recorded",
      squadId: "sq-1",
      handoff: { id: "h", fromAgentId: "a", toAgentId: "b", at: "2026-01-01T00:00:00Z", note: "n" },
    });
    expect(next.squads[0].handoffs).toHaveLength(1);
  });

  it("artifact_added acrescenta artefato", () => {
    const next = applySquadEvent(base, {
      type: "artifact_added",
      squadId: "sq-1",
      artifact: { id: "r", name: "f", kind: "report", agentId: "ag-1", at: "2026-01-01T00:00:00Z" },
    });
    expect(next.squads[0].artifacts).toHaveLength(1);
  });

  it("devolve o mesmo estado para squad inexistente ou tipo desconhecido", () => {
    const missing: SquadEvent = {
      type: "artifact_added",
      squadId: "nope",
      artifact: { id: "r", name: "f", kind: "report", agentId: "a", at: "2026-01-01T00:00:00Z" },
    };
    expect(applySquadEvent(base, missing)).toBe(base);
    expect(applySquadEvent(base, { type: "desconhecido" } as unknown as SquadEvent)).toBe(base);
  });
});

describe("MockSquadEventSource", () => {
  it("emite eventos em ordem, de forma determinística, e cancela inscrição", () => {
    const source = new MockSquadEventSource(MOCK_EVENTS);
    const received: SquadEvent[] = [];
    const unsubscribe = source.subscribe((event) => received.push(event));
    expect(source.emitNext()).toBe(true);
    expect(received[0]).toBe(MOCK_EVENTS[0]);
    unsubscribe();
    source.emitNext();
    expect(received).toHaveLength(1);
    expect(source.remaining).toBe(MOCK_EVENTS.length - 2);
  });

  it("o roteiro completo cobre os seis estados e depois de close nada é emitido", () => {
    const source = new MockSquadEventSource(MOCK_EVENTS);
    let state = MOCK_INITIAL_STATE;
    const seen = new Set<string>();
    source.subscribe((event) => {
      state = applySquadEvent(state, event);
      if (event.type === "agent_status_changed") seen.add(event.status);
    });
    source.emitAll();
    expect(seen).toEqual(
      new Set(["analyzing", "executing", "awaiting_approval", "done", "failed"])
    );
    expect(state.squads.some((squad) => squad.artifacts.length > 0)).toBe(true);
    const fresh = new MockSquadEventSource(MOCK_EVENTS);
    fresh.close();
    expect(fresh.emitNext()).toBe(false);
  });
});

describe("fontes reais (contrato)", () => {
  it("SSE e WebSocket não abrem conexão e informam que não estão implementados", () => {
    expect(() => createSseEventSource("/x")).toThrow(/não implementado/);
    expect(() => createWebSocketEventSource("/x")).toThrow(/não implementado/);
  });
});
