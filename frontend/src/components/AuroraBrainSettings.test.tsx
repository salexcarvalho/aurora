import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AuroraBrainStatus } from "../types";

function statusFixture(overrides: Partial<AuroraBrainStatus["budget"]> = {}): AuroraBrainStatus {
  return {
    provider_active: "openrouter",
    provider_order: ["openrouter"],
    anthropic_active: false,
    anthropic_key_configured: false,
    models: {
      chief: "claude-sonnet-5-5",
      agent: "claude-sonnet-5-5",
      consolidation: "claude-sonnet-5-5",
      fast: "claude-haiku-5-5",
    },
    prompt_caching: true,
    tool_max_iterations: 6,
    budget: {
      month: "2026-11",
      spent_usd: 50,
      budget_usd: 200,
      pct: 25,
      degraded: false,
      blocked: false,
      next_threshold: 50,
      fired_thresholds: [],
      thresholds: [50, 80, 100],
      degrade_pct: 90,
      ...overrides,
    },
    usage_month: {},
    cli: { agent: "claude", enabled: true, available: true, via: "host-agent" },
  };
}

vi.mock("../lib/api", () => ({
  api: {
    auroraBrainStatus: vi.fn(),
    testAuroraBrain: vi.fn(),
  },
}));

import { api } from "../lib/api";
import { AuroraBrainSettings, formatUsd } from "./AuroraBrainSettings";

function renderSection() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <AuroraBrainSettings />
    </QueryClientProvider>
  );
}

describe("AuroraBrainSettings", () => {
  beforeEach(() => vi.clearAllMocks());

  it("mostra gasto vs teto, modelos por papel e instrução da chave no .env", async () => {
    vi.mocked(api.auroraBrainStatus).mockResolvedValue(statusFixture());
    renderSection();

    expect(await screen.findByText("US$ 50.00 de US$ 200.00 (25.0%)")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "25");
    expect(screen.getByText("Próximo alerta em 50% do teto.")).toBeInTheDocument();
    expect(screen.getAllByText("claude-sonnet-5-5")).toHaveLength(3);
    expect(screen.getByText("claude-haiku-5-5")).toBeInTheDocument();
    expect(screen.getByText("não configurada")).toBeInTheDocument();
    expect(screen.getByText("ANTHROPIC_API_KEY")).toBeInTheDocument();
    expect(screen.getByText("disponível")).toBeInTheDocument();
  });

  it("avisa degradação e bloqueio pelo teto", async () => {
    vi.mocked(api.auroraBrainStatus).mockResolvedValue(
      statusFixture({
        spent_usd: 210,
        pct: 105,
        degraded: true,
        blocked: true,
        next_threshold: null,
      })
    );
    renderSection();
    expect(
      await screen.findByText(/Teto atingido: a API está bloqueada e o CLI da assinatura/)
    ).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "100");
  });

  it("botão Testar Claude mostra latência, tokens, custo e a ferramenta usada", async () => {
    vi.mocked(api.auroraBrainStatus).mockResolvedValue(statusFixture());
    vi.mocked(api.testAuroraBrain).mockResolvedValue({
      ok: true,
      provider: "anthropic",
      model: "claude-haiku-5-5",
      source: "api",
      degraded: false,
      latency_ms: 812,
      iterations: 2,
      tool_calls: ["agora"],
      input_tokens: 110,
      output_tokens: 16,
      cache_read_tokens: 0,
      cache_write_tokens: 0,
      cost_usd: 0.000019,
      text: "São 14h.",
      error_kind: null,
      message: "Claude respondeu.",
    });
    renderSection();
    fireEvent.click(await screen.findByRole("button", { name: /Testar Claude/ }));

    expect(await screen.findByText(/claude-haiku-5-5 · 812 ms/)).toBeInTheDocument();
    expect(screen.getByText("ferramentas agora")).toBeInTheDocument();
    expect(screen.getByText("custo < US$ 0.0001")).toBeInTheDocument();
    expect(api.testAuroraBrain).toHaveBeenCalledTimes(1);
  });

  it("mostra erro claro quando falta a chave", async () => {
    vi.mocked(api.auroraBrainStatus).mockResolvedValue(statusFixture());
    vi.mocked(api.testAuroraBrain).mockResolvedValue({
      ok: false,
      provider: "anthropic",
      model: "claude-haiku-5-5",
      source: null,
      degraded: false,
      latency_ms: 1,
      iterations: 0,
      tool_calls: [],
      input_tokens: null,
      output_tokens: null,
      cache_read_tokens: null,
      cache_write_tokens: null,
      cost_usd: null,
      text: "",
      error_kind: "configuration",
      message: "ANTHROPIC_API_KEY não configurada no .env (reinicie o backend após definir).",
    });
    renderSection();
    fireEvent.click(await screen.findByRole("button", { name: /Testar Claude/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("ANTHROPIC_API_KEY não configurada");
  });

  it("mostra assinatura conectada, provedor configurado/ativo e nunca o token", async () => {
    vi.mocked(api.auroraBrainStatus).mockResolvedValue({
      ...statusFixture(),
      brain_provider: { configured: "auto", active: "claude_cli", fallback_reason: null },
      subscription: {
        token_configured: true,
        cli_installed: true,
        cli_version: "2.1.0",
        connected: true,
        checked_at: "2026-11-14T10:00:00Z",
        message: "ok",
      },
    });
    const { container } = renderSection();

    expect(await screen.findByText("assinatura conectada")).toBeInTheDocument();
    expect(screen.getByText("Automático")).toBeInTheDocument();
    expect(screen.getByText("Assinatura Claude (CLI)")).toBeInTheDocument();
    expect(screen.getByText("token configurado")).toBeInTheDocument();
    expect(screen.getByText("instalada (2.1.0)")).toBeInTheDocument();
    expect(screen.queryByText(/setup-token/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Fallback ativo/)).not.toBeInTheDocument();
    expect(container.textContent).not.toMatch(/sk-ant|oat01/);
  });

  it("mostra assinatura não conectada com instruções e motivo do fallback", async () => {
    vi.mocked(api.auroraBrainStatus).mockResolvedValue({
      ...statusFixture(),
      brain_provider: {
        configured: "auto",
        active: "anthropic_api",
        fallback_reason: "cota da assinatura esgotada",
      },
      subscription: {
        token_configured: false,
        cli_installed: false,
        cli_version: null,
        connected: false,
        checked_at: null,
        message: "Token ausente.",
      },
    });
    renderSection();

    expect(await screen.findByText("assinatura não conectada")).toBeInTheDocument();
    expect(screen.getByText("token ausente")).toBeInTheDocument();
    expect(screen.getByText("não instalada")).toBeInTheDocument();
    expect(screen.getByText("nunca")).toBeInTheDocument();
    expect(screen.getByText("claude setup-token")).toBeInTheDocument();
    expect(screen.getByText("CLAUDE_CODE_OAUTH_TOKEN")).toBeInTheDocument();
    expect(screen.getByText("API Anthropic")).toBeInTheDocument();
    expect(screen.getByText("Fallback ativo: cota da assinatura esgotada")).toBeInTheDocument();
  });

  it("mostra uso do mês por provedor, com custo zero na assinatura", async () => {
    vi.mocked(api.auroraBrainStatus).mockResolvedValue({
      ...statusFixture(),
      usage_by_provider: {
        claude_cli: { calls: 12, input_tokens: 3400, output_tokens: 800, cost_usd: 0 },
        anthropic_api: { calls: 3, input_tokens: 900, output_tokens: 200, cost_usd: 0.42 },
      },
    });
    renderSection();

    expect(
      await screen.findByText(/12 chamadas · entrada 3400 · saída 800 · US\$ 0 \(assinatura\)/)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/3 chamadas · entrada 900 · saída 200 · US\$ 0\.42/)
    ).toBeInTheDocument();
    // orçamento da API continua visível
    expect(screen.getByText("US$ 50.00 de US$ 200.00 (25.0%)")).toBeInTheDocument();
  });

  it("teste do cérebro mostra origem pela assinatura e fallback_reason", async () => {
    vi.mocked(api.auroraBrainStatus).mockResolvedValue(statusFixture());
    vi.mocked(api.testAuroraBrain).mockResolvedValue({
      ok: true,
      provider: "anthropic",
      model: "claude-haiku-5-5",
      source: "api",
      fallback_reason: "assinatura sem cota",
      degraded: false,
      latency_ms: 700,
      iterations: 1,
      tool_calls: [],
      input_tokens: 10,
      output_tokens: 5,
      cache_read_tokens: 0,
      cache_write_tokens: 0,
      cost_usd: 0.001,
      text: "ok",
      error_kind: null,
      message: "Claude respondeu.",
    });
    renderSection();
    fireEvent.click(await screen.findByRole("button", { name: /Testar Claude/ }));
    expect(await screen.findByText("Fallback: assinatura sem cota")).toBeInTheDocument();
  });

  it("teste via claude_cli indica a assinatura", async () => {
    vi.mocked(api.auroraBrainStatus).mockResolvedValue(statusFixture());
    vi.mocked(api.testAuroraBrain).mockResolvedValue({
      ok: true,
      provider: "claude_cli",
      model: "claude-sonnet-5-5",
      source: "claude_cli",
      fallback_reason: null,
      degraded: false,
      latency_ms: 900,
      iterations: 1,
      tool_calls: [],
      input_tokens: null,
      output_tokens: null,
      cache_read_tokens: null,
      cache_write_tokens: null,
      cost_usd: 0,
      text: "ok",
      error_kind: null,
      message: "ok",
    });
    renderSection();
    fireEvent.click(await screen.findByRole("button", { name: /Testar Claude/ }));
    expect(
      await screen.findByText(/Respondido pela assinatura Claude \(CLI\) · claude-sonnet-5-5/)
    ).toBeInTheDocument();
    expect(screen.queryByText(/^Fallback:/)).not.toBeInTheDocument();
  });

  it("tolera resposta de backend antigo sem os campos novos", async () => {
    vi.mocked(api.auroraBrainStatus).mockResolvedValue(statusFixture());
    renderSection();
    expect(await screen.findByText("US$ 50.00 de US$ 200.00 (25.0%)")).toBeInTheDocument();
    expect(screen.queryByText("Assinatura Claude")).not.toBeInTheDocument();
    expect(screen.queryByText("Uso do mês por provedor")).not.toBeInTheDocument();
    expect(screen.queryByText("Cérebro configurado")).not.toBeInTheDocument();
  });

  it("formata valores pequenos com 4 casas", () => {
    expect(formatUsd(0.0042)).toBe("US$ 0.0042");
    expect(formatUsd(12.5)).toBe("US$ 12.50");
    expect(formatUsd(0.00001)).toBe("< US$ 0.0001");
    expect(formatUsd(null)).toBe("—");
  });
});
