import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { agendaFixture } from "../../test/auroraFixture";
import { AgendaTodayCard } from "./AgendaTodayCard";

const getAgendaToday = vi.fn();

vi.mock("../../lib/auroraApi", () => ({
  auroraApi: { getAgendaToday: (date?: string) => getAgendaToday(date), getWeather: vi.fn() },
}));

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <AgendaTodayCard />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("AgendaTodayCard", () => {
  beforeEach(() => {
    getAgendaToday.mockReset();
  });

  it("mostra próximo evento, horas ocupadas, conflitos, Tentative e blocos livres", async () => {
    getAgendaToday.mockResolvedValue(agendaFixture());
    renderCard();

    expect(await screen.findByText("09:00 · Daily do time")).toBeInTheDocument();
    expect(screen.getByText("3,5 h")).toBeInTheDocument();

    const events = within(screen.getByRole("list", { name: "Eventos do dia" }));
    const conflictRow = events.getByText("Revisão de arquitetura").closest("li");
    expect(conflictRow).toHaveAttribute("data-conflict", "true");
    expect(within(conflictRow as HTMLElement).getByText("Conflito")).toBeInTheDocument();

    const tentativeRow = events.getByText("Planejamento semanal").closest("li");
    expect(tentativeRow).toHaveAttribute("data-tentative", "true");
    expect(tentativeRow).toHaveClass("border-dashed");
    expect(within(tentativeRow as HTMLElement).getByText("Tentativo")).toBeInTheDocument();

    expect(screen.getByText(/sobreposição de 30 min/)).toBeInTheDocument();
    const free = within(screen.getByRole("list", { name: "Blocos livres" }));
    expect(free.getByText(/11:30–14:00/)).toBeInTheDocument();
    expect(free.getByText(/2h30/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Abrir agenda/ })).toHaveAttribute("href", "/calendar");
  });

  it("mostra estado vazio quando não há eventos", async () => {
    getAgendaToday.mockResolvedValue(
      agendaFixture({ events: [], conflicts: [], next_event: null })
    );
    renderCard();
    expect(await screen.findByText("Nenhum compromisso no Outlook hoje.")).toBeInTheDocument();
  });

  it("mostra carregando e depois erro sem quebrar o cockpit", async () => {
    getAgendaToday.mockRejectedValue(new Error("Erro 502"));
    renderCard();
    expect(screen.getByLabelText("Carregando agenda do Outlook")).toBeInTheDocument();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível carregar a agenda do Outlook. Erro 502"
    );
  });
});
