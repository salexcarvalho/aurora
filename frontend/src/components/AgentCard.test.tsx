import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { AgentCard } from "./AgentCard";

const agent = { name: "Pilar", role: "Arquitetura de Software", color: "red-gold" };

describe("AgentCard", () => {
  it("renderiza capacidade, status e resumo", () => {
    render(<AgentCard agent={agent} status="OK" summary="Tudo certo com a arquitetura." />);
    expect(screen.getByText("Arquitetura de Software")).toBeInTheDocument();
    expect(screen.getByText("OK")).toBeInTheDocument();
    expect(screen.getByText("Tudo certo com a arquitetura.")).toBeInTheDocument();
  });

  it("não expõe a persona do agente", () => {
    // Os especialistas viraram capacidades acionadas pelo orquestrador.
    // `name` segue existindo como rótulo interno de roteamento, mas não é
    // identidade de interface — este teste impede a regressão.
    render(<AgentCard agent={agent} status="OK" summary="Tudo certo." />);
    expect(screen.queryByText("Pilar")).not.toBeInTheDocument();
  });

  it("usa a capacidade nas iniciais do avatar, não a persona", () => {
    render(<AgentCard agent={agent} status="OK" />);
    // AgentAvatar usa as iniciais das duas primeiras palavras:
    // "Arquitetura de Software" -> "AD".
    expect(screen.getByText("AD")).toBeInTheDocument();
  });

  it("dispara onCreateTask para ações não bloqueadas", () => {
    const onCreate = vi.fn();
    render(
      <AgentCard
        agent={agent}
        status="OK"
        suggestedActions={["Revisar InfraVision"]}
        onCreateTask={onCreate}
      />
    );
    fireEvent.click(screen.getByTitle("Criar tarefa"));
    expect(onCreate).toHaveBeenCalledWith("Revisar InfraVision");
  });

  it("não oferece criar tarefa para ações bloqueadas (⚠️)", () => {
    render(
      <AgentCard
        agent={agent}
        status="Crítico"
        suggestedActions={["⚠️ git push — Ação bloqueada por segurança."]}
        onCreateTask={vi.fn()}
      />
    );
    expect(screen.queryByTitle("Criar tarefa")).not.toBeInTheDocument();
  });
});
