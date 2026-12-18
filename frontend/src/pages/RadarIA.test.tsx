import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { radarReportFixture } from "../test/radarIaFixture";
import { RadarIAPage } from "./RadarIA";

const getRadarLatest = vi.fn();
const getRadarReport = vi.fn();
const listRadarReports = vi.fn();

vi.mock("../lib/api", () => ({
  api: {
    getRadarLatest: () => getRadarLatest(),
    getRadarReport: (date: string) => getRadarReport(date),
    listRadarReports: (limit?: number) => listRadarReports(limit),
  },
}));

function renderPage(path = "/radar-ia") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <RadarIAPage />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("RadarIAPage", () => {
  beforeEach(() => {
    getRadarLatest.mockReset();
    getRadarReport.mockReset();
    listRadarReports.mockReset();
  });

  it("renderiza o relatório completo e troca de data pelo histórico", async () => {
    getRadarLatest.mockResolvedValue(radarReportFixture());
    listRadarReports.mockResolvedValue([
      { date: "2026-11-13", headline: "Dia movimentado em IA", items_count: 6 },
      { date: "2026-11-12", headline: "Ontem", items_count: 1 },
    ]);
    getRadarReport.mockResolvedValue(
      radarReportFixture({
        date: "2026-11-12",
        headline: "Ontem em IA",
        items: [],
        market_pulse: [],
        watchlist: [],
        content_angle: null,
      })
    );
    renderPage();

    expect(await screen.findByText("Radar IA · 13/11/2026")).toBeInTheDocument();
    // Todos os itens (não só o top 5) + blocos laterais.
    expect(screen.getByText("Notícia 6")).toBeInTheDocument();
    expect(screen.getByText("Resumo 6")).toBeInTheDocument();
    expect(screen.getByText("Startup X capta US$ 100 mi")).toBeInTheDocument();
    expect(screen.getByText("Regulação europeia")).toBeInTheDocument();
    expect(screen.getByText("Post comparando lançamentos")).toBeInTheDocument();
    for (const link of screen.getAllByRole("link", { name: /Fonte/ })) {
      expect(link).toHaveAttribute("rel", "noopener noreferrer");
    }

    const select = screen.getByLabelText("Histórico");
    await waitFor(() => expect(select).not.toBeDisabled());
    fireEvent.change(select, { target: { value: "2026-11-12" } });

    expect(await screen.findByText("Radar IA · 12/11/2026")).toBeInTheDocument();
    expect(getRadarReport).toHaveBeenCalledWith("2026-11-12");
    expect(screen.getByText("Relatório sem itens nesta data.")).toBeInTheDocument();
    expect(screen.getByText("Sem sugestão de post hoje.")).toBeInTheDocument();
  });

  it("mostra estado vazio quando não há relatórios", async () => {
    getRadarLatest.mockResolvedValue(null);
    listRadarReports.mockResolvedValue([]);
    renderPage();

    expect(await screen.findByText("Primeiro relatório chega amanhã às 07:15")).toBeInTheDocument();
    expect(screen.getByLabelText("Histórico")).toBeDisabled();
  });

  it("mostra erro quando o relatório falha", async () => {
    getRadarReport.mockRejectedValue(new Error("Relatório do Radar IA não encontrado."));
    listRadarReports.mockResolvedValue([]);
    renderPage("/radar-ia?date=2026-01-01");

    expect(
      await screen.findByText(
        /Não foi possível carregar o relatório: Relatório do Radar IA não encontrado/
      )
    ).toBeInTheDocument();
  });
});
