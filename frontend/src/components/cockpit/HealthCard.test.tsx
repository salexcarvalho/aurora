import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { uptimeTargetFixture } from "../../test/auroraFixture";
import { HealthCard } from "./HealthCard";

const getUptime = vi.fn();

vi.mock("../../lib/auroraApi", () => ({
  auroraApi: { getUptime: () => getUptime() },
}));

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <HealthCard />
    </QueryClientProvider>
  );
}

describe("HealthCard", () => {
  beforeEach(() => getUptime.mockReset());

  it("mostra status, disponibilidade 24 h e latência p50 de cada alvo", async () => {
    getUptime.mockResolvedValue({
      targets: [
        uptimeTargetFixture(),
        uptimeTargetFixture({
          id: "t2",
          name: "Banco",
          status: "down",
          uptime_24h: 87.5,
          p50_ms: null,
        }),
        uptimeTargetFixture({ id: "t3", name: "Novo", status: "unknown", uptime_24h: null }),
      ],
      open_incidents: [],
    });
    renderCard();

    const list = within(await screen.findByRole("list", { name: "Serviços monitorados" }));
    const rows = list.getAllByRole("listitem");
    expect(rows.map((row) => row.getAttribute("data-status"))).toEqual(["up", "down", "unknown"]);
    expect(rows[0]).toHaveTextContent("API Aurora");
    expect(rows[0]).toHaveTextContent("99,9%");
    expect(rows[0]).toHaveTextContent("120 ms");
    expect(rows[1]).toHaveTextContent("87,5%");
    expect(rows[1]).toHaveTextContent("—");
    expect(rows[2]).toHaveTextContent("Sem dados");
    expect(screen.queryByTestId("tls-warning")).not.toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Incidentes abertos" })).not.toBeInTheDocument();
  });

  it("alerta TLS só abaixo de 14 dias e destaca incidentes abertos", async () => {
    getUptime.mockResolvedValue({
      targets: [
        uptimeTargetFixture({ id: "a", name: "Perto", tls_days_left: 13 }),
        uptimeTargetFixture({ id: "b", name: "No limite", tls_days_left: 14 }),
        uptimeTargetFixture({ id: "c", name: "Vencido", tls_days_left: -2 }),
      ],
      open_incidents: [{ target_id: "a", name: "Perto", started_at: "2026-11-13T09:30:00-03:00" }],
    });
    renderCard();

    const warnings = await screen.findAllByTestId("tls-warning");
    expect(warnings.map((w) => w.textContent)).toEqual([
      "Certificado TLS expira em 13 dias",
      "Certificado TLS expirado",
    ]);
    const incidents = within(screen.getByRole("list", { name: "Incidentes abertos" }));
    expect(incidents.getByText(/Incidente aberto:/)).toBeInTheDocument();
    expect(incidents.getByRole("listitem")).toHaveTextContent("Perto · desde 13/11 09:30");
  });

  it("mostra vazio, carregando e erro", async () => {
    getUptime.mockResolvedValueOnce({ targets: [], open_incidents: [] });
    const { unmount } = renderCard();
    expect(screen.getByLabelText("Carregando saúde")).toBeInTheDocument();
    expect(await screen.findByText("Nenhum serviço monitorado")).toBeInTheDocument();
    unmount();

    getUptime.mockRejectedValueOnce(new Error("Erro 500"));
    renderCard();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível carregar a saúde dos serviços. Erro 500"
    );
  });
});
