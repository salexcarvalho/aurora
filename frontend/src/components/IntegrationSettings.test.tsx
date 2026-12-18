import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api", () => ({
  api: {
    integrationProviderStatus: vi.fn(() =>
      Promise.resolve({
        google: { configured: true, capabilities: ["mail", "calendar"] },
        microsoft: { configured: true, capabilities: ["mail", "calendar"] },
      })
    ),
    listIntegrationAccounts: vi.fn(() =>
      Promise.resolve([
        {
          id: "account-1",
          provider: "microsoft",
          email: "owner@outlook.com",
          display_name: "Outlook Pessoal",
          color: "#a78bfa",
          capabilities_json: ["mail"],
          status: "connected",
          error_code: null,
          error_message: null,
          ai_triage_enabled: false,
          sync_interval_minutes: 15,
          last_sync_at: null,
          next_sync_at: null,
        },
      ])
    ),
    getPersonalSettings: vi.fn(() =>
      Promise.resolve({
        timezone: "America/Sao_Paulo",
        weather_city: null,
        digest_auto: true,
        digest_speak: true,
        digest_length: "short",
      })
    ),
    updateIntegrationAccount: vi.fn((_id: string, body: Record<string, unknown>) =>
      Promise.resolve({ id: "account-1", ...body })
    ),
    startIntegrationOAuth: vi.fn(),
    syncIntegrationAccount: vi.fn(),
    disconnectIntegrationAccount: vi.fn(),
    updatePersonalSettings: vi.fn(),
  },
}));

import { api } from "../lib/api";
import { IntegrationSettings } from "./IntegrationSettings";

function renderSettings() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <IntegrationSettings />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("IntegrationSettings", () => {
  beforeEach(() => vi.clearAllMocks());

  it("mostra Google/Microsoft e mantém triagem por IA opt-in", async () => {
    renderSettings();
    expect(await screen.findByText("Outlook Pessoal")).toBeInTheDocument();
    expect(screen.getByText("Conectar Gmail")).toBeInTheDocument();
    expect(screen.getByText("Conectar Microsoft Mail")).toBeInTheDocument();
    expect(screen.getByText("Conectar Microsoft Agenda")).toBeInTheDocument();
    const checkbox = screen.getByLabelText(/Triagem por IA nesta conta/);
    expect(checkbox).not.toBeChecked();
    fireEvent.click(checkbox);
    await waitFor(() =>
      expect(api.updateIntegrationAccount).toHaveBeenCalledWith("account-1", {
        ai_triage_enabled: true,
      })
    );
  });

  it("não oferece sincronizar conta alimentada por arquivo local", async () => {
    vi.mocked(api.listIntegrationAccounts).mockResolvedValueOnce([
      {
        id: "local-1",
        provider: "outlook-web",
        email: "outlook-web@local",
        display_name: "Outlook (web)",
        color: "#38bdf8",
        capabilities_json: ["calendar"],
        status: "local_file",
        error_code: null,
        error_message: null,
        ai_triage_enabled: false,
        sync_interval_minutes: 15,
        last_sync_at: null,
        next_sync_at: null,
      },
    ] as never);
    renderSettings();
    expect(await screen.findByText("Outlook (web)")).toBeInTheDocument();
    expect(screen.queryByLabelText("Sincronizar conta")).not.toBeInTheDocument();
  });

  it("esconde campos sem consumidor e a cidade duplicada, mas preserva-os ao salvar", async () => {
    vi.mocked(api.updatePersonalSettings).mockResolvedValue({
      timezone: "America/Sao_Paulo",
      weather_city: "Santos",
      digest_auto: false,
      digest_speak: false,
      digest_length: "medium",
    });
    vi.mocked(api.getPersonalSettings).mockResolvedValueOnce({
      timezone: "America/Sao_Paulo",
      weather_city: "Santos",
      digest_auto: false,
      digest_speak: false,
      digest_length: "short",
    });
    renderSettings();
    await screen.findByText("Outlook Pessoal");

    expect(screen.queryByLabelText(/Cidade para o clima/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Digest na primeira ativação/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Ler o digest em voz alta/)).not.toBeInTheDocument();
    expect(screen.getByText("Resumo pessoal (digest)")).toBeInTheDocument();

    await waitFor(() => expect(screen.getByLabelText(/Tamanho/)).toHaveValue("short"));
    fireEvent.change(screen.getByLabelText(/Tamanho/), { target: { value: "medium" } });
    fireEvent.click(screen.getByRole("button", { name: /Salvar preferências/ }));

    await waitFor(() =>
      expect(api.updatePersonalSettings).toHaveBeenCalledWith({
        timezone: "America/Sao_Paulo",
        weather_city: "Santos",
        digest_auto: false,
        digest_speak: false,
        digest_length: "medium",
      })
    );
  });
});
