import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ALL_STATES, makeAgent, makeSquad, STATE_LABELS } from "../testUtils";
import { ActivityTimeline } from "./ActivityTimeline";
import { AgentStatus } from "./AgentStatus";
import { ArtifactsPanel } from "./ArtifactsPanel";
import { SquadCard, summarizeSquad } from "./SquadCard";

describe("AgentStatus", () => {
  it.each(ALL_STATES)("mostra o rótulo textual do estado %s", (state) => {
    render(<AgentStatus agent={makeAgent(state)} />);
    const badge = screen.getByRole("status");
    expect(badge).toHaveTextContent(STATE_LABELS[state]);
    expect(badge).toHaveAccessibleName(`Agente 01: ${STATE_LABELS[state]}`);
  });

  it("anima o avatar só em analisando/executando", () => {
    const { rerender } = render(<AgentStatus agent={makeAgent("executing")} />);
    expect(screen.getByTestId("avatar-ring")).toHaveAttribute("data-animated", "true");
    rerender(<AgentStatus agent={makeAgent("done")} />);
    expect(screen.getByTestId("avatar-ring")).toHaveAttribute("data-animated", "false");
  });
});

describe("SquadCard", () => {
  it.each(ALL_STATES)("resume o squad no estado %s", (state) => {
    render(<SquadCard squad={makeSquad([state])} />);
    expect(screen.getByRole("article", { name: "Squad Teste" })).toHaveAttribute(
      "data-summary",
      state
    );
    expect(screen.getByText(`Squad: ${STATE_LABELS[state]}`)).toBeInTheDocument();
  });

  it("prioriza falha sobre os demais e lista os agentes", () => {
    const squad = makeSquad(["done", "failed", "executing"]);
    expect(summarizeSquad(squad)).toBe("failed");
    render(<SquadCard squad={squad} />);
    const list = screen.getByRole("list", { name: "Agentes de Squad Teste" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(3);
  });

  it("squad sem agentes fica parado", () => {
    expect(summarizeSquad(makeSquad([]))).toBe("idle");
  });
});

describe("ActivityTimeline", () => {
  const agents = makeSquad(["idle", "idle"]).agents;

  it("mostra estado vazio", () => {
    render(<ActivityTimeline agents={agents} activities={[]} handoffs={[]} />);
    expect(screen.getByText("Nenhuma atividade registrada.")).toBeInTheDocument();
  });

  it("ordena por horário e mostra o handoff entre agentes", () => {
    render(
      <ActivityTimeline
        agents={agents}
        activities={[{ id: "a1", agentId: "ag-1", at: "2026-01-01T09:00:00Z", message: "Começou" }]}
        handoffs={[
          {
            id: "h1",
            fromAgentId: "ag-1",
            toAgentId: "ag-2",
            at: "2026-01-01T09:05:00Z",
            note: "Passou o bastão",
          },
        ]}
      />
    );
    const items = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("Começou");
    expect(items[1]).toHaveTextContent("Handoff: Agente 01 → Agente 02");
    expect(items[1]).toHaveTextContent("Passou o bastão");
  });
});

describe("ArtifactsPanel", () => {
  const agents = makeSquad(["idle"]).agents;

  it("mostra mensagem quando vazio", () => {
    render(<ArtifactsPanel agents={agents} artifacts={[]} />);
    expect(screen.getByRole("region", { name: "Artefatos" })).toBeInTheDocument();
    expect(screen.getByText("Nenhum artefato gerado ainda.")).toBeInTheDocument();
  });

  it("lista artefatos preenchidos", () => {
    render(
      <ArtifactsPanel
        agents={agents}
        artifacts={[
          {
            id: "r1",
            name: "doc.md",
            kind: "document",
            agentId: "ag-1",
            at: "2026-01-01T09:00:00Z",
          },
          {
            id: "r2",
            name: "dados.csv",
            kind: "dataset",
            agentId: "ag-1",
            at: "2026-01-01T09:01:00Z",
          },
        ]}
      />
    );
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByText("doc.md")).toBeInTheDocument();
    expect(screen.getByText(/conjunto de dados · Agente 01/)).toBeInTheDocument();
  });
});
