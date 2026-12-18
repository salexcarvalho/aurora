import { render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { AuroraReply } from "./AuroraReply";
import type { HudEntry } from "./hudFeed";

const ENTRY: HudEntry = {
  id: "r1",
  role: "aurora",
  text: "Você tem duas reuniões hoje.",
  toolCalls: [
    { name: "agenda.hoje", ok: true, args_resumo: "agenda de hoje" },
    { name: "projetos.listar", ok: false, args_resumo: "projetos ativos" },
  ],
  planId: "plan-42",
};

describe("AuroraReply", () => {
  it("mostra o texto da última resposta numa região viva e acessível", () => {
    render(<AuroraReply entry={ENTRY} />);
    const regiao = screen.getByRole("region", { name: "Última resposta da Aurora" });
    expect(regiao).toHaveAttribute("aria-live", "polite");
    expect(within(regiao).getByText("Você tem duas reuniões hoje.")).toBeInTheDocument();
  });

  it("limita o texto a 4 linhas", () => {
    render(<AuroraReply entry={ENTRY} />);
    expect(screen.getByTestId("aurora-reply-text")).toHaveClass("line-clamp-4");
  });

  it("mostra chips pequenos das ferramentas, com o resultado no rótulo", () => {
    render(<AuroraReply entry={ENTRY} />);
    const chips = screen.getByRole("list", { name: "Ferramentas usadas" });
    const itens = within(chips).getAllByRole("listitem");
    expect(itens).toHaveLength(2);
    expect(itens[0]).toHaveAccessibleName(/agenda\.hoje: ok/);
    expect(itens[1]).toHaveAccessibleName(/projetos\.listar: falhou/);
  });

  it("avisa que há plano aguardando decisão, com o plan_id", () => {
    render(<AuroraReply entry={ENTRY} />);
    expect(screen.getByRole("status")).toHaveTextContent(/Plano aguardando sua decisão/);
    expect(screen.getByRole("status")).toHaveTextContent("#plan-42");
  });

  it("sem ferramentas nem plano, não renderiza chips nem aviso", () => {
    render(<AuroraReply entry={{ id: "r2", role: "aurora", text: "Oi." }} />);
    expect(screen.queryByRole("list", { name: "Ferramentas usadas" })).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("sem resposta, mantém a região vazia", () => {
    render(<AuroraReply entry={null} />);
    expect(screen.queryByTestId("aurora-reply-text")).toBeNull();
  });

  it("a fala em curso ocupa o lugar da resposta", () => {
    render(<AuroraReply entry={ENTRY} transcript="abrir o projeto aurora" />);
    expect(screen.getByTestId("aurora-transcript")).toHaveTextContent("abrir o projeto aurora");
    expect(screen.queryByTestId("aurora-reply-text")).toBeNull();
  });

  it("usa o nome do orquestrador no rótulo", () => {
    render(<AuroraReply entry={null} speakerName="Aurora" />);
    expect(screen.getByRole("region", { name: "Última resposta da Aurora" })).toBeInTheDocument();
  });

  it("com plano e callback, mostra o cartão de aprovação no lugar do aviso simples", () => {
    const plan = {
      id: "12",
      titulo: "Implementa login",
      projeto: "scout",
      status: "pending_approval",
      restricted: true,
      passos: ["a", "b", "c"],
      expires_at: null,
      expired: false,
    };
    render(
      <QueryClientProvider client={new QueryClient()}>
        <AuroraReply entry={{ ...ENTRY, plan }} onAdjustPlan={vi.fn()} />
      </QueryClientProvider>
    );
    expect(screen.getByRole("heading", { name: "Implementa login" })).toBeInTheDocument();
    expect(screen.queryByText(/Plano aguardando sua decisão/)).toBeNull();
  });

  it("mostra o link da mensagem de sistema (PR)", () => {
    render(
      <AuroraReply
        entry={{
          id: "u1",
          role: "aurora",
          text: "Execução #3 concluída",
          system: true,
          url: "https://x/pull/1",
        }}
      />
    );
    expect(screen.getByRole("link", { name: "Abrir link" })).toHaveAttribute(
      "href",
      "https://x/pull/1"
    );
  });
});
