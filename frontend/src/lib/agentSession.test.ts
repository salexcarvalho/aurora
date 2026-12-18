import { describe, expect, it, vi } from "vitest";
import { AURORA_ID, logAgentEvent, nextActiveAgent, resolveResponder } from "./agentSession";

describe("nextActiveAgent — seleção do agente ativo", () => {
  it("torna o agente chamado o agente ativo (Aurora → Atlas)", () => {
    expect(nextActiveAgent(AURORA_ID, "atlas")).toBe("atlas");
  });

  it("troca de Atlas para Acervo sem o Aurora assumir", () => {
    expect(nextActiveAgent("atlas", "acervo")).toBe("acervo");
  });

  it("mantém o agente ativo quando ninguém é chamado (Aurora não assume)", () => {
    expect(nextActiveAgent("atlas", undefined)).toBe("atlas");
    expect(nextActiveAgent("atlas", null)).toBe("atlas");
  });

  it("Aurora só volta a ser ativo quando chamado explicitamente", () => {
    expect(nextActiveAgent("acervo", AURORA_ID)).toBe(AURORA_ID);
  });

  it("sem estado anterior, o padrão é o Aurora", () => {
    expect(nextActiveAgent(null, undefined)).toBe(AURORA_ID);
  });
});

describe("resolveResponder — agente respondente = agente ativo", () => {
  it("responde como o agente ativo quando nada é pedido", () => {
    expect(resolveResponder("atlas")).toEqual({
      agentId: "atlas",
      mismatch: false,
    });
  });

  it("sinaliza divergência quando o respondente difere do ativo", () => {
    expect(resolveResponder("atlas", AURORA_ID)).toEqual({
      agentId: AURORA_ID,
      mismatch: true,
    });
  });

  it("não sinaliza divergência quando o respondente é o ativo", () => {
    expect(resolveResponder("acervo", "acervo").mismatch).toBe(false);
  });
});

describe("logAgentEvent — log seguro", () => {
  it("registra apenas identificadores, sem conteúdo livre", () => {
    const spy = vi.spyOn(console, "info").mockImplementation(() => undefined);
    logAgentEvent("agent-switch", { from: "aurora", to: "acervo" });
    expect(spy).toHaveBeenCalledWith("[agent-session] agent-switch", {
      from: "aurora",
      to: "acervo",
    });
    spy.mockRestore();
  });
});
