import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { weatherFixture } from "../../test/auroraFixture";
import { WeatherAlertsCard } from "./WeatherAlertsCard";

const getWeather = vi.fn();

vi.mock("../../lib/auroraApi", () => ({
  auroraApi: { getWeather: () => getWeather(), getAgendaToday: vi.fn() },
}));

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <WeatherAlertsCard />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("WeatherAlertsCard", () => {
  beforeEach(() => {
    getWeather.mockReset();
  });

  it("mostra temperatura, próximas horas e alertas com cor + texto + fonte", async () => {
    getWeather.mockResolvedValue(weatherFixture());
    renderCard();

    expect(await screen.findByText("Clima · Curitiba/PR")).toBeInTheDocument();
    expect(screen.getByText("22°C")).toBeInTheDocument();
    expect(screen.getByText(/Nublado · sensação 22°/)).toBeInTheDocument();
    expect(
      within(screen.getByRole("list", { name: "Próximas horas" })).getAllByRole("listitem")
    ).toHaveLength(6);

    const alerts = within(screen.getByRole("list", { name: "Alertas ativos" }));
    const orange = alerts.getByText("Tempestade").closest("li") as HTMLElement;
    expect(orange).toHaveAttribute("data-color", "orange");
    expect(within(orange).getByText("Nível Laranja")).toBeInTheDocument();
    expect(within(orange).getByText("INMET")).toBeInTheDocument();
    const yellow = alerts.getByText("Baixa umidade").closest("li") as HTMLElement;
    expect(within(yellow).getByText("Nível Amarelo")).toBeInTheDocument();
    expect(within(yellow).getByText("IDAP")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ver previsão/ })).toHaveAttribute("href", "/clima");
  });

  it("mostra 'Sem alertas ativos' quando a lista vem vazia", async () => {
    getWeather.mockResolvedValue(weatherFixture({ alerts: [] }));
    renderCard();
    expect(await screen.findByText("Sem alertas ativos")).toBeInTheDocument();
  });

  it("mostra carregando e depois erro", async () => {
    getWeather.mockRejectedValue(new Error("Erro 500"));
    renderCard();
    expect(screen.getByLabelText("Carregando clima")).toBeInTheDocument();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível carregar o clima. Erro 500"
    );
  });
});
