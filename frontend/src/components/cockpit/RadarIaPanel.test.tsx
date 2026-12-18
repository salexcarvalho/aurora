import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { radarReportFixture } from "../../test/radarIaFixture";
import { RadarIaPanel } from "./RadarIaPanel";

const getRadarLatest = vi.fn();

vi.mock("../../lib/api", () => ({
  api: { getRadarLatest: () => getRadarLatest() },
}));

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <RadarIaPanel />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("RadarIaPanel", () => {
  beforeEach(() => {
    getRadarLatest.mockReset();
  });

  it("mostra data, headline e apenas os 5 primeiros itens com links seguros", async () => {
    getRadarLatest.mockResolvedValue(radarReportFixture());
    renderPanel();

    expect(await screen.findByText("Radar IA · 13/11/2026")).toBeInTheDocument();
    expect(screen.getByText("Dia movimentado em IA")).toBeInTheDocument();
    expect(screen.getByText("Notícia 1")).toBeInTheDocument();
    expect(screen.getByText("Notícia 5")).toBeInTheDocument();
    expect(screen.queryByText("Notícia 6")).not.toBeInTheDocument();
    expect(screen.getByText("Impacto alto")).toBeInTheDocument();
    expect(screen.getByText("Lançamento")).toBeInTheDocument();
    expect(screen.getByText("Importa porque 1")).toBeInTheDocument();

    const source = screen.getByRole("link", { name: /Fonte 1/ });
    expect(source).toHaveAttribute("href", "https://example.com/1");
    expect(source).toHaveAttribute("target", "_blank");
    expect(source).toHaveAttribute("rel", "noopener noreferrer");

    expect(screen.getByRole("link", { name: /Ver relatório completo/ })).toHaveAttribute(
      "href",
      "/radar-ia"
    );
  });

  it("mostra estado vazio quando ainda não há relatório", async () => {
    getRadarLatest.mockResolvedValue(null);
    renderPanel();

    expect(await screen.findByText("Primeiro relatório chega amanhã às 07:15")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Ver relatório completo/ })).not.toBeInTheDocument();
  });

  it("mostra erro sem quebrar o cockpit", async () => {
    getRadarLatest.mockRejectedValue(new Error("Erro 500"));
    renderPanel();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível carregar o Radar IA. Erro 500"
    );
  });
});
