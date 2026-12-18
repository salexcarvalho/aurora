import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { agendaFixture } from "../test/auroraFixture";
import { longDateLabel, shiftDateKey, todayKey } from "../lib/auroraFormat";
import { CalendarPage } from "./Calendar";

const getAgendaToday = vi.fn();

vi.mock("../lib/auroraApi", () => ({
  auroraApi: { getAgendaToday: (date?: string) => getAgendaToday(date), getWeather: vi.fn() },
}));

vi.mock("../lib/api", () => ({
  api: {
    listCalendar: vi.fn().mockResolvedValue([]),
    listIntegrationAccounts: vi.fn().mockResolvedValue([]),
    syncIntegrationAccount: vi.fn(),
  },
}));

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <CalendarPage />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("CalendarPage · visão Outlook", () => {
  beforeEach(() => {
    getAgendaToday.mockReset();
  });

  it("mantém a visão de mês e abre a visão Outlook com conflitos, Tentative e blocos livres", async () => {
    getAgendaToday.mockResolvedValue(agendaFixture());
    renderPage();

    expect(screen.getByRole("heading", { name: /Agenda integrada/ })).toBeInTheDocument();
    expect(getAgendaToday).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Outlook" }));

    const list = within(await screen.findByRole("list", { name: "Eventos do Outlook" }));
    expect(list.getByText("Daily do time")).toBeInTheDocument();
    expect(list.getAllByText("Conflito")).toHaveLength(2);
    expect(list.getByText("Planejamento semanal").closest("li")).toHaveAttribute(
      "data-tentative",
      "true"
    );
    expect(list.getByText("Planejamento semanal").closest("li")).toHaveClass("border-dashed");
    expect(screen.getByText("3,5 h")).toBeInTheDocument();
    expect(screen.getByText(/sobreposição de 30 min/)).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Blocos livres" })).toBeInTheDocument();
    expect(getAgendaToday).toHaveBeenLastCalledWith(todayKey());
  });

  it("navega entre dias e volta para hoje", async () => {
    getAgendaToday.mockResolvedValue(agendaFixture());
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Outlook" }));
    await screen.findByRole("list", { name: "Eventos do Outlook" });

    fireEvent.click(screen.getByRole("button", { name: "Próximo dia" }));
    await waitFor(() =>
      expect(getAgendaToday).toHaveBeenLastCalledWith(shiftDateKey(todayKey(), 1))
    );
    fireEvent.click(screen.getByRole("button", { name: "Dia anterior" }));
    fireEvent.click(screen.getByRole("button", { name: "Dia anterior" }));
    await waitFor(() =>
      expect(getAgendaToday).toHaveBeenLastCalledWith(shiftDateKey(todayKey(), -1))
    );
    fireEvent.click(screen.getByRole("button", { name: "Hoje" }));
    expect(
      await screen.findByRole("heading", { name: longDateLabel(todayKey()) })
    ).toBeInTheDocument();
  });

  it("mostra vazio e erro da agenda Outlook", async () => {
    getAgendaToday.mockResolvedValueOnce(
      agendaFixture({ events: [], conflicts: [], next_event: null })
    );
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Outlook" }));
    expect(await screen.findByText("Nenhum compromisso do Outlook neste dia.")).toBeInTheDocument();

    getAgendaToday.mockRejectedValueOnce(new Error("Erro 502"));
    fireEvent.click(screen.getByRole("button", { name: "Próximo dia" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Erro 502");
  });
});
