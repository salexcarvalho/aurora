import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { weatherFixture } from "../test/auroraFixture";
import WeatherPageDefault, { WeatherPage } from "./WeatherPage";

const getWeather = vi.fn();

vi.mock("../lib/auroraApi", () => ({
  auroraApi: { getWeather: () => getWeather(), getAgendaToday: vi.fn() },
}));

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <WeatherPage />
    </QueryClientProvider>
  );
}

describe("WeatherPage", () => {
  beforeEach(() => {
    getWeather.mockReset();
  });

  it("exporta nomeado e default", () => {
    expect(WeatherPageDefault).toBe(WeatherPage);
  });

  it("renderiza agora, 12 horas, 3 dias e alertas completos", async () => {
    getWeather.mockResolvedValue(weatherFixture());
    renderPage();

    expect(await screen.findByText("Curitiba/PR")).toBeInTheDocument();
    expect(screen.getByText("22°C")).toBeInTheDocument();
    expect(screen.getByText("70%")).toBeInTheDocument();
    expect(screen.getByText("12 km/h")).toBeInTheDocument();
    expect(screen.getByText("Pancadas de chuva 3")).toBeInTheDocument();

    const hours = screen.getByRole("heading", { name: "Próximas 12 horas" }).closest("section")!;
    expect(within(hours).getAllByRole("listitem")).toHaveLength(12);

    const alerts = within(screen.getByRole("list", { name: "Alertas ativos" }));
    expect(alerts.getByText("Chuva intensa com rajadas de vento.")).toBeInTheDocument();
    expect(alerts.getByText(/Evite áreas alagadas/)).toBeInTheDocument();
    expect(alerts.getByText("Nível Laranja")).toBeInTheDocument();
    expect(alerts.getByText("INMET")).toBeInTheDocument();
    expect(alerts.getByText("Curitiba e região")).toBeInTheDocument();
    expect(alerts.getByText(/13\/11 12:00 → 14\/11 12:00/)).toBeInTheDocument();

    const links = alerts.getAllByRole("link", { name: /Ver alerta na fonte/ });
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", "https://alertas2.inmet.gov.br/1");
    expect(links[0]).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("mostra estado sem alertas", async () => {
    getWeather.mockResolvedValue(weatherFixture({ alerts: [], current: null }));
    renderPage();
    expect(await screen.findByText("Sem alertas ativos para a sua região.")).toBeInTheDocument();
    expect(screen.getByText("Condições atuais indisponíveis.")).toBeInTheDocument();
  });

  it("mostra erro", async () => {
    getWeather.mockRejectedValue(new Error("Erro 500"));
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Erro 500");
  });
});
