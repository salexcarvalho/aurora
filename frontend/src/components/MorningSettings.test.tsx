import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AuroraMorningSettings } from "../types/aurora";

vi.mock("../lib/auroraApi", async () => {
  const actual = await vi.importActual<typeof import("../lib/auroraApi")>("../lib/auroraApi");
  return {
    ...actual,
    auroraApi: {
      getMorningSettings: vi.fn(),
      updateMorningSettings: vi.fn(),
      testAzureConnection: vi.fn(),
      testMetricsSource: vi.fn(),
      testGithubConnection: vi.fn(),
    },
  };
});

import { AuroraApiError, auroraApi } from "../lib/auroraApi";
import {
  MorningSettings,
  buildUpdate,
  draftFromSettings,
  patPayload,
  saveErrorMessage,
} from "./MorningSettings";

const SECRET = "pat-super-secreto-123";
const SOURCE_TOKEN = "token-fonte-super-secreto-456";
const GITHUB_TOKEN = "github_pat_super_secreto_789";

function settingsFixture(overrides: Partial<AuroraMorningSettings> = {}): AuroraMorningSettings {
  return {
    enabled: true,
    run_at: "07:30",
    weekdays: [0, 1, 2, 3, 4],
    speak_on_greeting: true,
    weather: {
      city_name: "São Paulo",
      uf: "SP",
      lat: -23.55,
      lon: -46.63,
      source: "INMET",
    },
    azure: { organization: "minha-org", projects: ["Alfa", "Beta"], pat_configured: true },
    metrics: {
      sources: [
        {
          id: "magnetus",
          name: "Magnetus IA",
          base_url: "https://magnetus.example.com",
          enabled: true,
          has_token: true,
        },
      ],
    },
    github: { has_token: false },
    meetbot: {
      url: "https://meetbot.local/api",
      enabled: true,
      last_sent_at: "2026-11-15T11:00:00Z",
      last_error: "timeout",
      consecutive_failures: 2,
    },
    ...overrides,
  };
}

function renderSection() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MorningSettings />
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(auroraApi.getMorningSettings).mockResolvedValue(settingsFixture());
  vi.mocked(auroraApi.updateMorningSettings).mockImplementation(async (body) =>
    settingsFixture({
      weather: {
        city_name: body.weather?.city_name ?? "São Paulo",
        uf: null,
        lat: null,
        lon: null,
        source: "INMET",
      },
    })
  );
});

describe("MorningSettings", () => {
  it("mostra liga/desliga, horário, dias, saudação, clima, Azure e meeting-bot", async () => {
    renderSection();

    expect(
      await screen.findByRole("heading", { name: /Bom dia & Integrações/ })
    ).toBeInTheDocument();
    expect(await screen.findByLabelText(/Gerar o Bom dia automaticamente/)).toBeChecked();
    expect(screen.getByLabelText(/Falar o resumo na primeira saudação/)).toBeChecked();
    expect(screen.getByLabelText("Horário")).toHaveValue("07:30");
    const dias = within(screen.getByRole("group", { name: "Dias da semana" }));
    expect(dias.getByLabelText("Seg")).toBeChecked();
    expect(dias.getByLabelText("Sáb")).not.toBeChecked();
    expect(screen.getByLabelText(/Cidade/)).toHaveValue("São Paulo");
    expect(screen.getByText(/fonte: INMET/)).toBeInTheDocument();
    expect(screen.getByLabelText("Organização")).toHaveValue("minha-org");
    expect(screen.getByLabelText(/Projetos/)).toHaveValue("Alfa, Beta");
    expect(screen.getByText(/PAT configurado ✓/)).toBeInTheDocument();
    expect(screen.getByText("https://meetbot.local/api")).toBeInTheDocument();
    expect(screen.getByText("timeout")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
  });

  it("salva sem PAT quando não foi tocado e envia a cidade só se mudou (sem uf)", async () => {
    renderSection();
    fireEvent.change(await screen.findByLabelText(/Cidade/), { target: { value: "Santos-SP" } });

    fireEvent.click(screen.getByRole("button", { name: /Salvar Bom dia/ }));

    await waitFor(() => expect(auroraApi.updateMorningSettings).toHaveBeenCalledOnce());
    const body = vi.mocked(auroraApi.updateMorningSettings).mock.calls[0][0];
    expect(body.weather).toEqual({ city_name: "Santos-SP" });
    expect(body.azure).toEqual({ organization: "minha-org", projects: ["Alfa", "Beta"] });
    expect(body).not.toHaveProperty("azure_pat");
    expect(await screen.findByText("Salvo.")).toBeInTheDocument();
  });

  it("não reenvia a cidade quando ela não mudou", async () => {
    renderSection();
    fireEvent.change(await screen.findByLabelText("Horário"), { target: { value: "08:00" } });
    fireEvent.click(screen.getByRole("button", { name: /Salvar Bom dia/ }));

    await waitFor(() => expect(auroraApi.updateMorningSettings).toHaveBeenCalledOnce());
    expect(vi.mocked(auroraApi.updateMorningSettings).mock.calls[0][0]).not.toHaveProperty(
      "weather"
    );
  });

  it("503 do cofre vira mensagem clara e não mostra o PAT", async () => {
    vi.mocked(auroraApi.updateMorningSettings).mockRejectedValue(
      new AuroraApiError("Cofre de credenciais não configurado", 503)
    );
    renderSection();
    fireEvent.change(await screen.findByLabelText(/Token de acesso pessoal/), {
      target: { value: SECRET },
    });
    fireEvent.click(screen.getByRole("button", { name: /Salvar Bom dia/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /cofre de credenciais \(chave-mestra\)/
    );
    expect(document.body.textContent).not.toContain(SECRET);
  });

  it("PAT é write-only: campo password, enviado ao salvar e nunca exibido depois", async () => {
    renderSection();
    const campo = await screen.findByLabelText(/Token de acesso pessoal/);
    expect(campo).toHaveAttribute("type", "password");
    expect(campo).toHaveValue("");

    fireEvent.change(campo, { target: { value: SECRET } });
    fireEvent.click(screen.getByRole("button", { name: /Salvar Bom dia/ }));

    await waitFor(() => expect(auroraApi.updateMorningSettings).toHaveBeenCalledOnce());
    expect(vi.mocked(auroraApi.updateMorningSettings).mock.calls[0][0].azure_pat).toBe(SECRET);
    await screen.findByText("Salvo.");
    expect(screen.getByLabelText(/Token de acesso pessoal/)).toHaveValue("");
    expect(document.body.textContent).not.toContain(SECRET);
    expect(screen.getByText(/PAT configurado ✓/)).toBeInTheDocument();
  });

  it("Limpar PAT envia string vazia; Manter PAT desfaz", async () => {
    renderSection();
    fireEvent.click(await screen.findByRole("button", { name: "Limpar PAT" }));
    expect(screen.getByText(/será removido ao salvar/)).toBeInTheDocument();
    expect(screen.queryByText(/PAT configurado ✓/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Manter PAT" }));
    expect(screen.getByText(/PAT configurado ✓/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Limpar PAT" }));
    fireEvent.click(screen.getByRole("button", { name: /Salvar Bom dia/ }));
    await waitFor(() => expect(auroraApi.updateMorningSettings).toHaveBeenCalledOnce());
    expect(vi.mocked(auroraApi.updateMorningSettings).mock.calls[0][0].azure_pat).toBe("");
  });

  it("Testar conexão mostra sucesso e falha", async () => {
    vi.mocked(auroraApi.testAzureConnection)
      .mockResolvedValueOnce({ ok: true, user_display_name: "Usuário", count: 7 })
      .mockResolvedValueOnce({ ok: false, error: "401 não autorizado" });
    renderSection();
    const botao = await screen.findByRole("button", { name: /Testar conexão/ });

    fireEvent.click(botao);
    expect(await screen.findByRole("status")).toHaveTextContent("Conectado como Usuário · 7 itens");

    fireEvent.click(botao);
    expect(await screen.findByRole("alert")).toHaveTextContent("401 não autorizado");
  });

  it("testa com os valores do formulário, sem exigir salvar antes", async () => {
    vi.mocked(auroraApi.testAzureConnection).mockResolvedValue({ ok: true, count: 1 });
    renderSection();
    fireEvent.change(await screen.findByLabelText("Organização"), { target: { value: "outra" } });
    fireEvent.change(screen.getByLabelText(/Token de acesso pessoal/), {
      target: { value: SECRET },
    });

    fireEvent.click(screen.getByRole("button", { name: /Testar conexão/ }));

    await waitFor(() =>
      expect(auroraApi.testAzureConnection).toHaveBeenCalledWith({
        organization: "outra",
        projects: ["Alfa", "Beta"],
        azure_pat: SECRET,
      })
    );
  });

  it("estado de erro permite tentar de novo; carregando mostra aviso", async () => {
    vi.mocked(auroraApi.getMorningSettings).mockRejectedValueOnce(new Error("sem backend"));
    renderSection();
    expect(screen.getByText(/Carregando configurações do Bom dia/)).toBeInTheDocument();
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("sem backend");

    fireEvent.click(within(alerta).getByRole("button", { name: "Tentar de novo" }));
    expect(await screen.findByLabelText("Horário")).toBeInTheDocument();
  });
});

describe("MorningSettings: métricas de negócio e GitHub", () => {
  const saveButton = () => screen.getByRole("button", { name: /Salvar Bom dia/ });
  const sentBody = () => vi.mocked(auroraApi.updateMorningSettings).mock.calls[0][0];

  it("lista as fontes salvas sem token e marca token configurado", async () => {
    renderSection();

    expect(await screen.findByLabelText("Nome da fonte")).toHaveValue("Magnetus IA");
    expect(screen.getByLabelText("URL base da fonte")).toHaveValue("https://magnetus.example.com");
    expect(screen.getByLabelText("Fonte ativa")).toBeChecked();
    const token = screen.getByLabelText("Token de serviço (somente leitura)");
    expect(token).toHaveAttribute("type", "password");
    expect(token).toHaveValue("");
    expect(screen.getByText(/Token configurado ✓/)).toBeInTheDocument();
    expect(screen.queryByText(/Token GitHub configurado/)).not.toBeInTheDocument();
  });

  it("não envia metrics_sources nem tokens quando nada mudou nelas", async () => {
    renderSection();
    fireEvent.change(await screen.findByLabelText("Horário"), { target: { value: "08:00" } });
    fireEvent.click(saveButton());

    await waitFor(() => expect(auroraApi.updateMorningSettings).toHaveBeenCalledOnce());
    expect(sentBody()).not.toHaveProperty("metrics_sources");
    expect(sentBody()).not.toHaveProperty("github_token");
  });

  it("adiciona fonte nova, envia o token só ao salvar e nunca o exibe depois", async () => {
    renderSection();
    await screen.findByLabelText("Horário");
    fireEvent.click(screen.getByRole("button", { name: /Adicionar fonte/ }));
    const names = screen.getAllByLabelText("Nome da fonte");
    const urls = screen.getAllByLabelText("URL base da fonte");
    const tokens = screen.getAllByLabelText("Token de serviço (somente leitura)");
    fireEvent.change(names[1], { target: { value: "  ScoutManager " } });
    fireEvent.change(urls[1], { target: { value: " http://host.docker.internal:3001 " } });
    fireEvent.change(tokens[1], { target: { value: SOURCE_TOKEN } });
    fireEvent.click(saveButton());

    await waitFor(() => expect(auroraApi.updateMorningSettings).toHaveBeenCalledOnce());
    expect(sentBody().metrics_sources).toEqual([
      {
        id: "magnetus",
        name: "Magnetus IA",
        base_url: "https://magnetus.example.com",
        enabled: true,
      },
      {
        name: "ScoutManager",
        base_url: "http://host.docker.internal:3001",
        enabled: true,
        token: SOURCE_TOKEN,
      },
    ]);
    await screen.findByText("Salvo.");
    expect(document.body.textContent).not.toContain(SOURCE_TOKEN);
  });

  it("desativar, limpar token e remover mudam o corpo; Manter token desfaz", async () => {
    renderSection();
    fireEvent.click(await screen.findByLabelText("Fonte ativa"));
    fireEvent.click(screen.getByRole("button", { name: "Limpar token da fonte Magnetus IA" }));
    expect(screen.getByText("O token será removido ao salvar.")).toBeInTheDocument();
    expect(screen.queryByText(/Token configurado ✓/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Manter token da fonte Magnetus IA" }));
    fireEvent.click(screen.getByRole("button", { name: "Limpar token da fonte Magnetus IA" }));
    fireEvent.click(saveButton());

    await waitFor(() => expect(auroraApi.updateMorningSettings).toHaveBeenCalledOnce());
    expect(sentBody().metrics_sources).toEqual([
      {
        id: "magnetus",
        name: "Magnetus IA",
        base_url: "https://magnetus.example.com",
        enabled: false,
        token: "",
      },
    ]);
  });

  it("remover a única fonte envia lista vazia", async () => {
    renderSection();
    fireEvent.click(await screen.findByRole("button", { name: "Remover fonte Magnetus IA" }));
    expect(screen.getByText("Nenhuma fonte configurada.")).toBeInTheDocument();
    fireEvent.click(saveButton());

    await waitFor(() => expect(auroraApi.updateMorningSettings).toHaveBeenCalledOnce());
    expect(sentBody().metrics_sources).toEqual([]);
  });

  it("testa a fonte com os valores do formulário e mostra sucesso ou falha", async () => {
    vi.mocked(auroraApi.testMetricsSource)
      .mockResolvedValueOnce({ ok: true, count: 8, stale: false })
      .mockResolvedValueOnce({ ok: false, error: "A fonte recusou o token" });
    renderSection();
    fireEvent.change(await screen.findByLabelText("URL base da fonte"), {
      target: { value: "https://outra.example.com " },
    });
    fireEvent.change(screen.getByLabelText("Token de serviço (somente leitura)"), {
      target: { value: SOURCE_TOKEN },
    });
    const botao = screen.getByRole("button", { name: "Testar fonte Magnetus IA" });

    fireEvent.click(botao);
    expect(await screen.findByText(/Fonte respondeu · 8 métricas/)).toBeInTheDocument();
    expect(auroraApi.testMetricsSource).toHaveBeenCalledWith({
      source_id: "magnetus",
      base_url: "https://outra.example.com",
      token: SOURCE_TOKEN,
    });

    fireEvent.click(botao);
    expect(await screen.findByRole("alert")).toHaveTextContent("A fonte recusou o token");
    expect(document.body.textContent).not.toContain(`token: ${SOURCE_TOKEN}`);
  });

  it("limita o número de fontes", async () => {
    vi.mocked(auroraApi.getMorningSettings).mockResolvedValue(
      settingsFixture({
        metrics: {
          sources: Array.from({ length: 10 }, (_, i) => ({
            id: `s${i}`,
            name: `Fonte ${i}`,
            base_url: "http://a",
            enabled: true,
            has_token: false,
          })),
        },
      })
    );
    renderSection();

    expect(await screen.findByRole("button", { name: /Adicionar fonte/ })).toBeDisabled();
  });

  it("token GitHub é write-only: envia ao salvar, limpa com string vazia e testa", async () => {
    vi.mocked(auroraApi.testGithubConnection).mockResolvedValue({ ok: true, login: "usuario" });
    renderSection();
    const campo = await screen.findByLabelText("Token GitHub (somente leitura)");
    expect(campo).toHaveAttribute("type", "password");
    expect(screen.getByRole("button", { name: /Testar token GitHub/ })).toBeDisabled();

    fireEvent.change(campo, { target: { value: GITHUB_TOKEN } });
    fireEvent.click(screen.getByRole("button", { name: /Testar token GitHub/ }));
    expect(await screen.findByText(/Conectado como usuario/)).toBeInTheDocument();
    expect(auroraApi.testGithubConnection).toHaveBeenCalledWith(GITHUB_TOKEN);

    fireEvent.click(saveButton());
    await waitFor(() => expect(auroraApi.updateMorningSettings).toHaveBeenCalledOnce());
    expect(sentBody().github_token).toBe(GITHUB_TOKEN);
    await screen.findByText("Salvo.");
    expect(screen.getByLabelText("Token GitHub (somente leitura)")).toHaveValue("");
    expect(document.body.textContent).not.toContain(GITHUB_TOKEN);
  });

  it("limpar o token GitHub salvo envia string vazia", async () => {
    vi.mocked(auroraApi.getMorningSettings).mockResolvedValue(
      settingsFixture({ github: { has_token: true } })
    );
    renderSection();
    expect(await screen.findByText(/Token GitHub configurado ✓/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Limpar token GitHub" }));
    expect(screen.getByText(/será removido ao salvar/)).toBeInTheDocument();
    fireEvent.click(saveButton());

    await waitFor(() => expect(auroraApi.updateMorningSettings).toHaveBeenCalledOnce());
    expect(sentBody().github_token).toBe("");
  });

  it("falha do teste do GitHub aparece como alerta sem o token", async () => {
    vi.mocked(auroraApi.testGithubConnection).mockResolvedValue({
      ok: false,
      error: "GitHub recusou o token",
    });
    renderSection();
    fireEvent.change(await screen.findByLabelText("Token GitHub (somente leitura)"), {
      target: { value: GITHUB_TOKEN },
    });
    fireEvent.click(screen.getByRole("button", { name: /Testar token GitHub/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent("GitHub recusou o token");
    expect(screen.getByRole("alert").textContent).not.toContain(GITHUB_TOKEN);
  });
});

describe("helpers", () => {
  it("patPayload: texto troca, vazio+limpar remove, nada não mexe", () => {
    expect(patPayload("  abc ", false)).toBe("abc");
    expect(patPayload("", true)).toBe("");
    expect(patPayload("  ", false)).toBeNull();
  });

  it("buildUpdate normaliza projetos e ordena dias; cidade só se mudou", () => {
    const draft = {
      ...draftFromSettings(settingsFixture()),
      projects: " Alfa ,, Beta ",
      weekdays: [4, 0],
    };
    const body = buildUpdate(draft, null, "São Paulo");
    expect(body.azure.projects).toEqual(["Alfa", "Beta"]);
    expect(body.weekdays).toEqual([0, 4]);
    expect(body).not.toHaveProperty("weather");
    expect(buildUpdate({ ...draft, city_name: "Santos" }, null, "Outra").weather).toEqual({
      city_name: "Santos",
    });
  });

  it("saveErrorMessage: 503 explica a chave-mestra; demais mostram a mensagem", () => {
    expect(saveErrorMessage(new AuroraApiError("x", 503))).toMatch(/chave-mestra/);
    expect(saveErrorMessage(new AuroraApiError("x", 503))).toMatch(/credencial/);
    expect(saveErrorMessage(new AuroraApiError("azure_pat inválido", 422))).toBe(
      "azure_pat inválido"
    );
  });
});
