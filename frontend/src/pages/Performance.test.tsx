import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { PerformancePage } from "./Performance";

vi.mock("../lib/api", () => ({
  api: {
    performanceReport: vi.fn().mockResolvedValue({
      before: {},
      after: {},
      current: {
        agents: [
          {
            agent_id: "pilar",
            count: 2,
            avg_ms: 3000,
            p50_ms: 3000,
            p95_ms: 4200,
            p99_ms: 4200,
            max_ms: 4200,
          },
          {
            agent_id: "crivo",
            count: 1,
            avg_ms: 900,
            p50_ms: 900,
            p95_ms: 900,
            p99_ms: 900,
            max_ms: 900,
          },
        ],
        llm: {
          by_model: [
            {
              model: "openai/gpt-4o-mini",
              count: 9,
              avg_ms: 2100,
              p50_ms: 2000,
              p95_ms: 3300,
              p99_ms: 3300,
              max_ms: 3300,
              success_rate: 1,
            },
          ],
          cache: { hits: 3, misses: 6, hit_rate: 0.3333 },
          tokens: { input_est: 1200, output_est: 400, avg_context_chars: 900 },
          cost_usd: 0.0123,
        },
        tools: { by_tool: [] },
      },
    }),
    resetPerformanceMetrics: vi.fn(),
  },
}));

describe("PerformancePage", () => {
  it("mostra métricas de cache, custo e o agente mais lento por p95", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <PerformancePage />
        </MemoryRouter>
      </QueryClientProvider>
    );

    expect(screen.getByRole("heading", { name: "Custos & uso" })).toBeInTheDocument();

    expect(await screen.findByText("33%")).toBeInTheDocument();
    expect(screen.getByText("US$ 0.0123")).toBeInTheDocument();

    // pilar tem o maior p95 (4200 ms) e deve aparecer no card de destaque.
    const slowestCard = screen.getByText("Agente mais lento (p95)").parentElement!;
    expect(slowestCard).toHaveTextContent("4.200 ms");
    expect(slowestCard).toHaveTextContent("pilar");

    // as duas linhas de agente e o modelo aparecem nas tabelas.
    expect(screen.getAllByText("pilar").length).toBeGreaterThan(1);
    expect(screen.getByText("crivo")).toBeInTheDocument();
    expect(screen.getByText("openai/gpt-4o-mini")).toBeInTheDocument();
    expect(screen.getByText("Nenhuma ferramenta operacional executada.")).toBeInTheDocument();
  });
});
