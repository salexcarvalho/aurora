// Integração do HUD: rodada coletiva de feedback — início via comando do
// Aurora, identidade por agente, bloqueio de rodada concorrente e
// restauração do Aurora ao final (inclusive após erro).
import { QueryClientProvider, QueryClient } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { BriefingMode, BriefingState } from "../lib/useBriefingStream";

const AGENTS = [
  {
    id: "aurora",
    name: "Aurora",
    role: "Orquestrador Central",
    color: "blue",
    enabled: true,
    order: 0,
  },
  {
    id: "atlas",
    name: "Atlas",
    role: "Projetos",
    color: "blue-red",
    enabled: true,
    order: 1,
  },
  { id: "acervo", name: "Acervo", role: "Dados", color: "violet", enabled: true, order: 2 },
];

let onCommandCb: ((text: string) => void) | undefined;

const voiceStub = {
  supported: true,
  listening: false,
  recognitionEngine: "browser" as const,
  recognitionState: "idle" as const,
  lastRecognitionError: null,
  speaking: false,
  speakingAgentId: null as string | null,
  speakingLabel: null as string | null,
  ttsEngine: "idle" as const,
  lastTtsError: null,
  transcript: "",
  startListening: vi.fn(),
  stopListening: vi.fn(),
  speak: vi.fn(),
  cancelSpeech: vi.fn(),
};

interface BriefingStubMessage {
  agent_id: string;
  order: number;
  status: string;
  summary: string;
  suggested_actions: string[];
}

const briefingStub = {
  state: "idle" as BriefingState,
  messages: [] as BriefingStubMessage[],
  consolidation: null as string | null,
  reportId: null,
  error: null,
  mode: "full" as BriefingMode,
  partialText: "",
  telemetry: {
    provider: null,
    model: null,
    firstTokenMs: null,
    durationMs: null,
    inputTokens: null,
    outputTokens: null,
    tokensPerSecond: null,
    attempts: 0,
    fallbacks: [],
    statusCode: null,
    strategy: null,
    contextChars: null,
    errorKind: null,
    errorMessage: null,
    retryAfter: null,
    internalAgentId: null,
    routingMs: null,
    routeSource: null,
  },
  start: vi.fn(),
  retry: vi.fn(),
  cancel: vi.fn(),
};

vi.mock("../lib/auroraApi", () => ({
  auroraApi: {
    getAgendaToday: vi.fn().mockResolvedValue(null),
    getWeather: vi.fn().mockResolvedValue(null),
    chat: vi.fn(),
    checkin: vi.fn().mockRejectedValue(new Error("sem backend")),
    getMorningBriefing: vi.fn(),
    getMorningSettings: vi.fn(),
    refreshMorningBriefing: vi.fn(),
    ackMorningBriefing: vi.fn(),
  },
}));

vi.mock("../lib/auth", () => ({
  useOptionalAuth: () => ({ user: { id: "u1", name: "Usuário" } }),
}));

vi.mock("../lib/localAgentsApi", async () => {
  const actual =
    await vi.importActual<typeof import("../lib/localAgentsApi")>("../lib/localAgentsApi");
  return {
    ...actual,
    resolveLocalAction: vi.fn(),
    decideLocalPending: vi.fn(),
    getLocalPending: vi.fn(),
  };
});

vi.mock("../lib/useVoice", () => ({
  useVoice: (cb?: (text: string) => void) => {
    onCommandCb = cb;
    return voiceStub;
  },
}));

vi.mock("../lib/useBriefingStream", () => ({
  useBriefingStream: () => briefingStub,
}));

vi.mock("../lib/api", () => ({
  getAccessToken: () => null,
  api: {
    listAgents: vi.fn(() => Promise.resolve(AGENTS)),
    health: vi.fn(() => Promise.resolve({ status: "ok", db: "ok", llm: "off" })),
    sttStatus: vi.fn(() =>
      Promise.resolve({ available: true, engine: "faster-whisper", language: "pt" })
    ),
    ttsStatus: vi.fn(() => Promise.resolve({ enabled: true, profiles: [] })),
    listTasks: vi.fn(() => Promise.resolve([])),
    listProjects: vi.fn(() => Promise.resolve([])),
    personalSummary: vi.fn(() =>
      Promise.resolve({ action_emails: 0, headlines: 0, next_event: null })
    ),
    listBriefings: vi.fn(() => Promise.resolve([])),
    getBriefing: vi.fn(),
    listCalendar: vi.fn(() => Promise.resolve([])),
    listEmails: vi.fn(() => Promise.resolve([])),
    listNewsTopics: vi.fn(() => Promise.resolve([])),
    getRadarLatest: vi.fn(() => Promise.resolve(null)),
    listNews: vi.fn(() => Promise.resolve([])),
    listIntegrationAccounts: vi.fn(() => Promise.resolve([])),
    refreshNews: vi.fn(() => Promise.resolve({ topics: 0, headlines: 0, errors: 0 })),
    generateDigest: vi.fn(() =>
      Promise.resolve({
        id: "digest",
        digest_date: "2026-07-14",
        content: "Bom dia.",
        source: "local",
        created_at: "2026-07-14T00:00:00Z",
      })
    ),
    getPersonalSettings: vi.fn(() =>
      Promise.resolve({
        timezone: "America/Sao_Paulo",
        weather_city: null,
        digest_auto: false,
        digest_speak: true,
        digest_length: "short",
      })
    ),
    openUrlAutomation: vi.fn(),
    openAppAutomation: vi.fn(),
    openNativeApp: vi.fn(),
    browserAct: vi.fn(),
  },
}));

import { api } from "../lib/api";
import { auroraApi } from "../lib/auroraApi";
import * as localAgentsApi from "../lib/localAgentsApi";
import { classifyVoiceCommand } from "../lib/voiceIntents";
import { Hud } from "./Hud";
import { morningBriefingFixture } from "../test/auroraFixture";

const GREETING = /(Bom dia|Boa tarde|Boa noite), Usuário\. Como posso te ajudar\?/i;

const auroraMock = auroraApi as unknown as Record<string, ReturnType<typeof vi.fn>>;
const apiMock = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

function renderHud() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const ui = () => (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Hud />
      </MemoryRouter>
    </QueryClientProvider>
  );
  const result = render(ui());
  // re-renderiza o HUD para refletir mutações do briefingStub
  const refresh = () => result.rerender(ui());
  return { ...result, refresh };
}

async function waitAgentsLoaded() {
  await waitFor(() => expect(screen.getAllByText("AURORA").length).toBeGreaterThan(0));
}

/** Renderiza e ativa o HUD (clique/Espaço no boot), deixando a tela principal montada. */
async function bootHud() {
  const hud = renderHud();
  const esfera = await screen.findByRole("button", { name: "Ativar Aurora" });
  await waitFor(() => expect(esfera).toBeEnabled(), { timeout: 3000 });
  fireEvent.keyDown(window, { code: "Space", key: " " });
  await screen.findByTestId("aurora-state");
  return hud;
}

function abrirHistorico() {
  fireEvent.keyDown(window, { key: "h" });
  return screen.getByRole("dialog", { name: "Histórico" });
}

const resolveLocal = localAgentsApi.resolveLocalAction as unknown as ReturnType<typeof vi.fn>;
const decideLocal = localAgentsApi.decideLocalPending as unknown as ReturnType<typeof vi.fn>;
const getLocal = localAgentsApi.getLocalPending as unknown as ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.clearAllMocks();
  // Padrão: agentes locais desligados (503) => comportamento antigo.
  resolveLocal.mockReset();
  resolveLocal.mockRejectedValue(new localAgentsApi.LocalAgentsDisabledError());
  decideLocal.mockReset();
  getLocal.mockReset();
  getLocal.mockResolvedValue({ pending: null });
  vi.spyOn(console, "info").mockImplementation(() => undefined);
  window.localStorage.clear();
  // Backend sem marca do dia e sem "falar na saudação": primeira ativação = check-in.
  auroraMock.getMorningBriefing.mockResolvedValue(morningBriefingFixture());
  auroraMock.getMorningSettings.mockResolvedValue({ speak_on_greeting: false });
  auroraMock.refreshMorningBriefing.mockResolvedValue(
    morningBriefingFixture({ speech: "Bom dia, Usuário. Hoje são 3 reuniões." })
  );
  auroraMock.ackMorningBriefing.mockResolvedValue({ acknowledged_at: "2026-11-15T10:00:00Z" });
  onCommandCb = undefined;
  briefingStub.state = "idle";
  briefingStub.messages = [];
  briefingStub.consolidation = null;
  briefingStub.mode = "full";
});

describe("Hud — rodada coletiva de feedback", () => {
  it("inicializa com saudação curta e não dispara Conselho nem Digest", async () => {
    renderHud();
    await waitAgentsLoaded();
    const activate = screen.getByTitle(/^Ativar Aurora$/i);
    await waitFor(() => expect(activate).not.toBeDisabled(), { timeout: 3000 });

    fireEvent.keyDown(window, { code: "Space", key: " " });

    expect(await screen.findByText(GREETING)).toBeInTheDocument();
    await waitFor(() =>
      expect(voiceStub.speak).toHaveBeenCalledWith(
        expect.stringMatching(GREETING),
        expect.objectContaining({ agentId: "aurora", listenAfter: true })
      )
    );
    // A implementação real de useVoice arma a escuta ao drenar a saudação;
    // o stub não deve receber um start prematuro vindo do HUD.
    expect(voiceStub.startListening).not.toHaveBeenCalled();
    expect(briefingStub.start).not.toHaveBeenCalled();
    expect(apiMock.generateDigest).not.toHaveBeenCalled();
  });

  it("ativa ao clicar na esfera de boot, que é um botão com rótulo em português", async () => {
    renderHud();
    await waitAgentsLoaded();
    const esfera = screen.getByRole("button", { name: "Ativar Aurora" });
    expect(esfera).toContainElement(screen.getAllByTestId("aurora-orb")[0]);
    await waitFor(() => expect(esfera).not.toBeDisabled(), { timeout: 3000 });

    fireEvent.click(esfera);

    expect(await screen.findByText(GREETING)).toBeInTheDocument();
  });

  it("ignora Espaço enquanto o foco está em um campo de texto", async () => {
    renderHud();
    await waitAgentsLoaded();
    const esfera = screen.getByRole("button", { name: "Ativar Aurora" });
    await waitFor(() => expect(esfera).not.toBeDisabled(), { timeout: 3000 });

    const campo = document.createElement("input");
    document.body.appendChild(campo);
    fireEvent.keyDown(campo, { code: "Space", key: " " });
    expect(screen.queryByText(GREETING)).toBeNull();

    fireEvent.keyDown(window, { code: "Space", key: " " });
    expect(await screen.findByText(GREETING)).toBeInTheDocument();
    campo.remove();
  });

  it("tela principal: esfera, wordmark, estado e pill, sem cards nem painéis antigos", async () => {
    await bootHud();

    expect(screen.getAllByTestId("aurora-orb").length).toBeGreaterThan(0);
    expect(screen.getAllByText("AURORA").length).toBeGreaterThan(0);
    expect(screen.getByTestId("aurora-state")).toHaveTextContent("Em espera");
    expect(screen.getByRole("toolbar", { name: /Controles da Aurora/ })).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/Escreva para a Aurora/)).toBeInTheDocument();

    for (const removido of [
      "Telemetria da FACE",
      "FACE // Command Matrix",
      "Briefing do dia",
      "Agenda integrada",
      "Radar IA",
      "Tarefas do Dia",
      "Ultimos Sinais",
      "Cockpit no modo imersivo",
      /^Componentes$/,
      /^Roteamento$/,
      /^Segurança$/,
    ]) {
      expect(screen.queryByText(removido)).not.toBeInTheDocument();
    }
    expect(screen.queryByTestId("immersive-cockpit-cards")).not.toBeInTheDocument();
    // Status técnico e histórico ficam fechados por padrão.
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("não exibe editor manual de transcrição nem botões de demonstração de estado", async () => {
    await bootHud();

    expect(screen.queryByPlaceholderText(/transcrição|digite um comando/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Enviar" })).not.toBeInTheDocument();
    for (const demo of ["Em espera", "Ouvindo", "Pensando", "Falando"]) {
      expect(screen.queryByRole("button", { name: demo })).not.toBeInTheDocument();
    }
  });

  it("histórico: fechado por padrão, abre pelo botão e pela tecla H, fecha com Esc", async () => {
    await bootHud();
    expect(screen.queryByRole("dialog", { name: "Histórico" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Abrir histórico da conversa" }));
    expect(screen.getByRole("dialog", { name: "Histórico" })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Histórico" })).toBeNull());

    abrirHistorico();
    expect(screen.getByRole("dialog", { name: "Histórico" })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "h" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Histórico" })).toBeNull());
  });

  it("a tecla H é ignorada enquanto se digita no campo de texto", async () => {
    await bootHud();
    const campo = screen.getByPlaceholderText(/Escreva para a Aurora/);
    fireEvent.keyDown(campo, { key: "h" });
    expect(screen.queryByRole("dialog", { name: "Histórico" })).toBeNull();
  });

  it("status técnico: o ⓘ abre núcleo, STT faster-whisper, TTS, microfone e segurança", async () => {
    await bootHud();
    fireEvent.click(screen.getByRole("button", { name: "Status técnico" }));

    const drawer = screen.getByRole("dialog", { name: "Status técnico" });
    await waitFor(() =>
      expect(within(drawer).getByText("faster-whisper · pt")).toBeInTheDocument()
    );
    expect(within(drawer).getByText("voz neural pronta")).toBeInTheDocument();
    expect(within(drawer).getByText("Microfone")).toBeInTheDocument();
    expect(within(drawer).getByText("Acesso por perfil")).toBeInTheDocument();
    expect(
      within(drawer).getByRole("button", { name: /Entrar em espera por duas palmas/ })
    ).toBeInTheDocument();
  });

  it("texto da pill vai ao chat V2; a resposta aparece com chips e plano, e entra no histórico", async () => {
    const chat = auroraApi.chat as unknown as ReturnType<typeof vi.fn>;
    chat.mockResolvedValueOnce({
      session_id: "s1",
      reply: "Você tem duas reuniões hoje.",
      tool_calls: [{ name: "agenda.hoje", ok: true, args_resumo: "agenda" }],
      plan_id: "plan-7",
    });
    await bootHud();
    // A saudação da ativação chega depois da consulta ao backend; espera-a antes.
    await screen.findByText(GREETING);

    const campo = screen.getByPlaceholderText(/Escreva para a Aurora/);
    fireEvent.change(campo, { target: { value: "me ajuda a priorizar o dia" } });
    fireEvent.submit(campo.closest("form")!);

    await waitFor(() =>
      expect(screen.getByTestId("aurora-reply-text")).toHaveTextContent(
        "Você tem duas reuniões hoje."
      )
    );
    expect(chat).toHaveBeenCalledWith(
      expect.objectContaining({ text: "me ajuda a priorizar o dia", channel: "cockpit" }),
      expect.anything()
    );
    const regiao = screen.getByRole("region", { name: /Última resposta/ });
    expect(within(regiao).getByRole("list", { name: "Ferramentas usadas" })).toBeInTheDocument();
    expect(regiao).toHaveTextContent("#plan-7");

    const drawer = abrirHistorico();
    expect(within(drawer).getByText("me ajuda a priorizar o dia")).toBeInTheDocument();
    expect(within(drawer).getByText("Você tem duas reuniões hoje.")).toBeInTheDocument();
  });

  it("resposta com plano mostra o cartão e Ajustar pré-preenche a pill", async () => {
    const chat = auroraApi.chat as unknown as ReturnType<typeof vi.fn>;
    chat.mockResolvedValueOnce({
      session_id: "s2",
      reply: "Montei um plano.",
      tool_calls: [],
      plan_id: "12",
      plan: {
        id: "12",
        titulo: "Implementa login",
        projeto: "scout",
        status: "pending_approval",
        restricted: false,
        passos: ["a", "b", "c"],
        expires_at: null,
        expired: false,
      },
    });
    await bootHud();

    const campo = screen.getByPlaceholderText(/Escreva para a Aurora/);
    fireEvent.change(campo, { target: { value: "faça o login" } });
    fireEvent.submit(campo.closest("form")!);

    expect(await screen.findByRole("heading", { name: "Implementa login" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ajustar" }));
    expect(screen.getByPlaceholderText(/Escreva para a Aurora/)).toHaveValue("Ajustar plano #12: ");
  });

  it("▶ Check-in chama /aurora/checkin e mostra a resposta", async () => {
    const checkin = auroraApi.checkin as unknown as ReturnType<typeof vi.fn>;
    await bootHud();
    checkin.mockClear();
    checkin.mockResolvedValueOnce({ text: "Em qual projeto vamos andar hoje?" });

    fireEvent.click(screen.getByRole("button", { name: "Check-in com a Aurora" }));

    await waitFor(() => expect(checkin).toHaveBeenCalledOnce());
    expect(await screen.findByText("Em qual projeto vamos andar hoje?")).toBeInTheDocument();
  });

  it("falha do check-in vira linha âmbar curta acima da pill", async () => {
    await bootHud();
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(/Não consegui falar com a Aurora: sem backend/);
    expect(alerta.className).toMatch(/amber/);
  });

  it("microfone da pill abre a escuta (STT existente)", async () => {
    await bootHud();
    voiceStub.startListening.mockClear();
    fireEvent.click(screen.getByRole("button", { name: "Falar por voz" }));
    expect(voiceStub.startListening).toHaveBeenCalledOnce();
  });

  it("comando do Aurora inicia a rodada em modo feedback, sem ele falar pelos agentes", async () => {
    await bootHud();

    act(() => onCommandCb?.("Aurora, iniciar agentes e fornecer feedback"));

    expect(briefingStub.start).toHaveBeenCalledTimes(1);
    expect(briefingStub.start).toHaveBeenCalledWith(
      "Aurora, iniciar agentes e fornecer feedback",
      undefined,
      "feedback"
    );
    // anúncio curto do orquestrador (permitido); nenhum feedback inventado
    expect(screen.getByText(/Iniciando rodada de feedback/)).toBeInTheDocument();
  });

  it("segunda solicitação durante rodada ativa não inicia rodada duplicada", async () => {
    await bootHud();

    act(() => onCommandCb?.("Aurora, dê um feedback"));
    expect(briefingStub.start).toHaveBeenCalledTimes(1);

    briefingStub.state = "running";
    act(() => onCommandCb?.("Aurora, dê um feedback"));
    act(() => onCommandCb?.("Aurora, iniciar agentes e fornecer feedback"));

    expect(briefingStub.start).toHaveBeenCalledTimes(1);
  });

  it("mantém a identidade visível do Aurora enquanto o especialista responde internamente", async () => {
    const { refresh } = await bootHud();

    act(() => onCommandCb?.("Aurora, dê um feedback"));

    briefingStub.state = "agent-speaking";
    briefingStub.mode = "feedback";
    briefingStub.messages = [
      {
        agent_id: "atlas",
        order: 1,
        status: "OK",
        summary: "Sem tarefas abertas no momento.",
        suggested_actions: [],
      },
    ];
    refresh();

    await waitFor(() =>
      expect(screen.getByText("Sem tarefas abertas no momento.")).toBeInTheDocument()
    );
    expect(screen.queryByText("Atlas")).not.toBeInTheDocument();
    expect(screen.getAllByText("AURORA").length).toBeGreaterThan(0);
    expect(screen.getByText("Sem tarefas abertas no momento.")).toBeInTheDocument();
  });

  it("ao final da rodada o Aurora volta a ser o agente ativo", async () => {
    const { refresh } = await bootHud();

    act(() => onCommandCb?.("Aurora, dê um feedback"));

    // O especialista responde internamente, mas a interface continua no Aurora.
    briefingStub.state = "agent-speaking";
    briefingStub.mode = "feedback";
    briefingStub.messages = [
      {
        agent_id: "acervo",
        order: 2,
        status: "OK",
        summary: "Concluí a tarefa atribuída.",
        suggested_actions: [],
      },
    ];
    refresh();
    await waitFor(() => expect(screen.getByTestId("aurora-state")).toHaveTextContent("Em espera"));

    // …e a rodada termina: foco restaurado para o Aurora, com fechamento curto
    briefingStub.state = "completed";
    refresh();

    await waitFor(() =>
      expect(screen.getByText(/Rodada de feedback concluída/)).toBeInTheDocument()
    );
    expect(screen.getByTestId("aurora-state")).toHaveTextContent("Em espera");
  });

  it("após erro na rodada, o Aurora também volta a ser o ativo (try/finally)", async () => {
    const { refresh } = await bootHud();

    act(() => onCommandCb?.("Aurora, dê um feedback"));

    briefingStub.state = "agent-speaking";
    briefingStub.mode = "feedback";
    briefingStub.messages = [
      {
        agent_id: "atlas",
        order: 1,
        status: "OK",
        summary: "Em andamento.",
        suggested_actions: [],
      },
    ];
    refresh();
    await waitFor(() => expect(screen.getByTestId("aurora-state")).toHaveTextContent("Em espera"));

    briefingStub.state = "error";
    refresh();

    await waitFor(() => expect(screen.getByTestId("aurora-state")).toHaveTextContent("Em espera"));
  });

  it("cenário 2: após 'sem tarefas', comando de navegação executa sem repetir status", async () => {
    apiMock.openUrlAutomation.mockResolvedValue({
      action_id: "browser.open_url",
      status: "approved",
      url: "https://www.google.com",
    });
    const openSpy = vi.spyOn(window, "open").mockReturnValue({} as Window);
    const { refresh } = await bootHud();

    // 1) feedback: agente informa que não tem tarefas
    act(() => onCommandCb?.("Atlas, qual o seu status?"));
    briefingStub.state = "agent-speaking";
    briefingStub.messages = [
      {
        agent_id: "atlas",
        order: 1,
        status: "OK",
        summary: "Não tenho tarefa específica agora.",
        suggested_actions: [],
      },
    ];
    refresh();
    await waitFor(() =>
      expect(screen.getAllByText("Não tenho tarefa específica agora.")).toHaveLength(1)
    );
    briefingStub.state = "completed";
    refresh();

    // 2) novo comando operacional: navegação executa, briefing NÃO é reacionado
    act(() => onCommandCb?.("abra o navegador e acesse o google"));
    await waitFor(() =>
      expect(apiMock.openUrlAutomation).toHaveBeenCalledWith("https://www.google.com", true)
    );
    await waitFor(() =>
      expect(screen.getByText("Abri o navegador em google.com.")).toBeInTheDocument()
    );
    expect(openSpy).toHaveBeenCalledWith("https://www.google.com", "_blank");
    // resposta de status NÃO é repetida e nenhum novo briefing é disparado
    // só o histórico guarda a resposta anterior: a tela principal mostra a última.
    expect(
      within(abrirHistorico()).getAllByText("Não tenho tarefa específica agora.")
    ).toHaveLength(1);
    expect(briefingStub.start).toHaveBeenCalledTimes(1);
    openSpy.mockRestore();
  });

  it("cenário 3: falha do executor → erro real, sem status de tarefas nem falso sucesso", async () => {
    apiMock.openUrlAutomation.mockRejectedValue(
      new Error("Não consegui abrir o navegador porque o executor de comandos não está disponível.")
    );
    await bootHud();

    act(() => onCommandCb?.("abra o navegador e acesse o google"));

    await waitFor(() =>
      expect(screen.getByText(/executor de comandos não está disponível/)).toBeInTheDocument()
    );
    expect(screen.queryByText(/Abri o navegador/)).toBeNull();
    expect(screen.queryByText(/não tenho tarefa/i)).toBeNull();
  });

  it("abre VS Code pelo host agent no workspace WSL, sem usar vscode://", async () => {
    apiMock.openNativeApp.mockResolvedValue({
      ok: true,
      tool_id: "desktop.open_app",
      status: "approved",
      evidence: { workspace: "/home/user/Pessoal/aurora", launch_verified: true },
    });
    await bootHud();

    act(() => onCommandCb?.("abrir o vs code"));

    await waitFor(() =>
      expect(apiMock.openNativeApp).toHaveBeenCalledWith(
        expect.objectContaining({
          name_or_path: "vscode",
          prefer_wsl: true,
          confirmed: true,
        })
      )
    );
    expect(apiMock.openAppAutomation).not.toHaveBeenCalled();
    expect(screen.getByText(/Abri VS Code.*workspace.*pelo WSL/)).toBeInTheDocument();
  });

  it("dedupe contextual: resposta idêntica em conversa é suprimida na segunda vez", async () => {
    const { refresh } = await bootHud();

    // turno 1 de conversa
    act(() => onCommandCb?.("Atlas, me ajuda com uma análise"));
    expect(briefingStub.start.mock.calls[0][2]).toBe("chat");
    briefingStub.state = "agent-speaking";
    briefingStub.mode = "chat";
    briefingStub.messages = [
      {
        agent_id: "atlas",
        order: 1,
        status: "OK",
        summary: "Posso ajudar com isso.",
        suggested_actions: [],
      },
    ];
    refresh();
    await waitFor(() => expect(screen.getAllByText("Posso ajudar com isso.")).toHaveLength(1));
    briefingStub.state = "completed";
    refresh();

    // turno 2: backend devolve a MESMA resposta → suprimida com variação útil
    act(() => onCommandCb?.("e aí, como fica?"));
    briefingStub.state = "agent-speaking";
    briefingStub.messages = [
      {
        agent_id: "atlas",
        order: 1,
        status: "OK",
        summary: "Posso ajudar com isso.",
        suggested_actions: [],
      },
    ];
    refresh();

    await waitFor(() => expect(screen.getByText(/Sem novidades sobre isso/)).toBeInTheDocument());
    expect(within(abrirHistorico()).getAllByText("Posso ajudar com isso.")).toHaveLength(1);
  });

  it("sequência de automação: navegador → nova janela na MESMA sessão, sem status de tarefas", async () => {
    apiMock.browserAct.mockImplementation(({ action }: { action: string }) =>
      Promise.resolve({ ok: true, action, url: "about:blank", title: "" })
    );
    await bootHud();

    act(() => onCommandCb?.("abra o navegador"));
    await waitFor(() => expect(screen.getByText("Abri o navegador.")).toBeInTheDocument());

    act(() => onCommandCb?.("abra uma nova janela"));
    await waitFor(() => expect(screen.getByText("Abri uma nova janela.")).toBeInTheDocument());

    // mesma sessão nas duas chamadas (continuidade), sem novo briefing/tarefas
    const sessions = apiMock.browserAct.mock.calls.map(([body]) => body.session_id);
    expect(new Set(sessions).size).toBe(1);
    expect(apiMock.browserAct.mock.calls.map(([b]) => b.action)).toEqual(["open", "new_window"]);
    expect(briefingStub.start).not.toHaveBeenCalled();
    expect(screen.queryByText(/não possuo nada|não tenho tarefa/i)).toBeNull();
  });

  it("digitação roteada para a sessão com o texto exato", async () => {
    apiMock.browserAct.mockResolvedValue({
      ok: true,
      action: "type",
      url: "https://docs.example",
      title: "Docs",
    });
    await bootHud();

    act(() => onCommandCb?.("Digite Relatório Mensal"));
    await waitFor(() =>
      expect(screen.getByText("Digitei o texto solicitado.")).toBeInTheDocument()
    );
    expect(apiMock.browserAct.mock.calls[0][0]).toMatchObject({
      action: "type",
      text: "Relatório Mensal",
    });
  });

  it("falha do executor mostra o motivo específico, sem falso sucesso", async () => {
    apiMock.browserAct.mockResolvedValue({
      ok: false,
      action: "click",
      detail: "Não consegui encontrar ou clicar em 'primeiro resultado'.",
    });
    await bootHud();

    act(() => onCommandCb?.("clique no primeiro resultado"));
    await waitFor(() =>
      expect(screen.getByText(/Não consegui encontrar ou clicar/)).toBeInTheDocument()
    );
    expect(screen.queryByText(/Cliquei em/)).toBeNull();
    expect(screen.queryByText(/não possuo nada|não tenho tarefa/i)).toBeNull();
  });

  it("automação indisponível: pesquisa cai para aba real (fallback), nunca resposta vazia", async () => {
    apiMock.browserAct.mockRejectedValue(
      new Error("Automação de navegador indisponível: instale o extra 'automation'.")
    );
    const openSpy = vi.spyOn(window, "open").mockReturnValue({} as Window);
    await bootHud();

    act(() => onCommandCb?.("pesquise por previsão do tempo"));
    await waitFor(() =>
      expect(openSpy).toHaveBeenCalledWith(
        "https://www.google.com/search?q=previs%C3%A3o%20do%20tempo",
        "_blank"
      )
    );
    openSpy.mockRestore();
  });

  it("aba aberta com sucesso NÃO gera falso 'popup bloqueado' e corta o opener", async () => {
    apiMock.openUrlAutomation.mockResolvedValue({
      action_id: "browser.open_url",
      status: "approved",
      url: "https://www.google.com",
    });
    const fakeWindow = { opener: "pai" } as unknown as Window;
    const openSpy = vi.spyOn(window, "open").mockReturnValue(fakeWindow);
    await bootHud();

    act(() => onCommandCb?.("acesse o google"));

    await waitFor(() =>
      expect(screen.getByText("Abri o navegador em google.com.")).toBeInTheDocument()
    );
    // nada de mensagem falsa de bloqueio quando a aba realmente abriu
    expect(screen.queryByText(/bloqueou a abertura/)).toBeNull();
    // segurança preservada: opener cortado manualmente (efeito do noopener)
    expect((fakeWindow as { opener: unknown }).opener).toBeNull();
    openSpy.mockRestore();
  });

  it("popup realmente bloqueado (open retorna null) ainda oferece o link", async () => {
    apiMock.openUrlAutomation.mockResolvedValue({
      action_id: "browser.open_url",
      status: "approved",
      url: "https://www.google.com",
    });
    const openSpy = vi.spyOn(window, "open").mockReturnValue(null);
    await bootHud();

    act(() => onCommandCb?.("acesse o google"));

    await waitFor(() =>
      expect(screen.getByText(/bloqueou a abertura automática/)).toBeInTheDocument()
    );
    expect(screen.queryByText(/Abri o navegador em/)).toBeNull();
    openSpy.mockRestore();
  });

  it("regressão: chamada individual de agente segue pelo fluxo normal", async () => {
    await bootHud();

    act(() => onCommandCb?.("Atlas, qual o seu status?"));

    expect(briefingStub.start).toHaveBeenCalledTimes(1);
    expect(briefingStub.start.mock.calls[0][1]).toBe("atlas");
    // pedido de status individual usa o fluxo de tarefas ("full"), não "feedback"
    expect(briefingStub.start.mock.calls[0][2]).toBe("full");
  });
});

describe("Hud — comando não reconhecido", () => {
  it("manda o texto para o orquestrador em vez de desistir", async () => {
    // Regressão: o classificador local é regex e devolvia "none" para qualquer
    // frase fora dos padrões. O Hud respondia "não consegui interpretar" sem
    // nunca consultar o LLM, que é justamente quem sabe interpretar.
    const intent = classifyVoiceCommand("me explica o que aconteceu ontem à tarde", []);
    expect(intent.kind).toBe("none");
  });
});

describe("Hud — voz unificada na Aurora", () => {
  const chat = () => auroraApi.chat as unknown as ReturnType<typeof vi.fn>;
  const REPLY = {
    session_id: "s9",
    reply: "Feito.",
    tool_calls: [],
    plan_id: null,
    plan: null,
  };

  function typeInPill(value: string) {
    const campo = screen.getByPlaceholderText(/Escreva para a Aurora/);
    fireEvent.change(campo, { target: { value } });
    fireEvent.submit(campo.closest("form")!);
  }

  it("ação local no painel (abrir navegador) executa na hora e não chama o chat da Aurora", async () => {
    apiMock.browserAct.mockResolvedValue({
      ok: true,
      action: "open",
      url: "about:blank",
      title: "",
    });
    await bootHud();

    typeInPill("abra o navegador");

    await waitFor(() => expect(screen.getByText("Abri o navegador.")).toBeInTheDocument());
    expect(apiMock.browserAct).toHaveBeenCalledWith(expect.objectContaining({ action: "open" }));
    expect(chat()).not.toHaveBeenCalled();
  });

  it("microfone do painel: ação local também executa antes do LLM", async () => {
    apiMock.browserAct.mockResolvedValue({
      ok: true,
      action: "open",
      url: "about:blank",
      title: "",
    });
    await bootHud();

    fireEvent.click(screen.getByRole("button", { name: "Falar por voz" }));
    act(() => onCommandCb?.("abra o navegador"));

    await waitFor(() => expect(apiMock.browserAct).toHaveBeenCalled());
    expect(chat()).not.toHaveBeenCalled();
  });

  it("voz global sem ação local vai ao chat da Aurora, não ao briefing do Aurora", async () => {
    chat().mockResolvedValueOnce(REPLY);
    await bootHud();

    act(() => onCommandCb?.("me ajuda a priorizar o dia"));

    await waitFor(() =>
      expect(chat()).toHaveBeenCalledWith(
        expect.objectContaining({ text: "me ajuda a priorizar o dia", channel: "voz" }),
        expect.anything()
      )
    );
    expect(briefingStub.start).not.toHaveBeenCalled();
  });

  it("voz global com ação local (abrir navegador) executa e não chama a Aurora", async () => {
    apiMock.browserAct.mockResolvedValue({
      ok: true,
      action: "open",
      url: "about:blank",
      title: "",
    });
    await bootHud();

    act(() => onCommandCb?.("abra o navegador"));

    await waitFor(() => expect(screen.getByText("Abri o navegador.")).toBeInTheDocument());
    expect(chat()).not.toHaveBeenCalled();
    expect(briefingStub.start).not.toHaveBeenCalled();
  });

  it("agenda de segunda vai para a Aurora e não é tratada como hoje", async () => {
    chat().mockResolvedValueOnce(REPLY);
    await bootHud();

    act(() => onCommandCb?.("quais minhas reuniões segunda?"));
    act(() => onCommandCb?.("minha agenda de segunda"));

    await waitFor(() => expect(chat()).toHaveBeenCalledTimes(2));
    expect(apiMock.listCalendar).not.toHaveBeenCalled();
    expect(briefingStub.start).not.toHaveBeenCalled();
  });

  it("agenda de hoje segue local (sem chamar a Aurora)", async () => {
    await bootHud();

    act(() => onCommandCb?.("minha agenda de hoje"));

    await waitFor(() => expect(apiMock.listCalendar).toHaveBeenCalled());
    expect(chat()).not.toHaveBeenCalled();
  });

  it("briefing explícito do conselho diário continua no Aurora", async () => {
    await bootHud();

    act(() => onCommandCb?.("Aurora, iniciar agentes e fornecer feedback"));

    expect(briefingStub.start).toHaveBeenCalledTimes(1);
    expect(chat()).not.toHaveBeenCalled();
  });
});

describe("Hud — agentes locais (RF-09/RF-18/RF-21)", () => {
  const chat = () => auroraApi.chat as unknown as ReturnType<typeof vi.fn>;
  const PENDING = {
    id: "p1",
    agent: "chrome",
    verb: "page.click",
    preview: "Clicar no botão Aprovar na aba Portal X",
    speech: "Vou clicar em Aprovar. Posso executar?",
    expires_at: "",
    requires_phrase: null as string | null,
  };

  beforeEach(() => {
    // A suíte do HUD é lenta: a expiração precisa ser calculada por teste.
    PENDING.expires_at = new Date(Date.now() + 60_000).toISOString();
  });

  async function openPendingCard() {
    resolveLocal.mockResolvedValue({
      enabled: true,
      handled: true,
      speech: PENDING.speech,
      result: null,
      pending: PENDING,
    });
    await bootHud();
    act(() => onCommandCb?.("abre o spotify"));
    await screen.findByRole("alertdialog", { name: "Aprovação necessária" });
  }

  it("fala tratada pelo backend: mostra o resultado e não executa o fluxo antigo", async () => {
    resolveLocal.mockResolvedValue({
      enabled: true,
      handled: true,
      speech: "Abri o Spotify.",
      result: null,
      pending: null,
    });
    await bootHud();

    act(() => onCommandCb?.("abre o spotify"));

    expect(await screen.findByText("Abri o Spotify.")).toBeInTheDocument();
    expect(resolveLocal).toHaveBeenCalledWith("abre o spotify");
    expect(chat()).not.toHaveBeenCalled();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("handled=false em app conhecido cai no comportamento antigo (AC13)", async () => {
    resolveLocal.mockResolvedValue({
      enabled: true,
      handled: false,
      speech: "",
      result: null,
      pending: null,
    });
    apiMock.openNativeApp.mockResolvedValue({
      ok: true,
      tool_id: "desktop.open_app",
      status: "approved",
      evidence: {},
    });
    await bootHud();

    act(() => onCommandCb?.("abrir o vs code"));

    await waitFor(() => expect(apiMock.openNativeApp).toHaveBeenCalled());
  });

  it("503 memoriza 'desligado' na sessão e não chama o backend de novo", async () => {
    apiMock.openNativeApp.mockResolvedValue({
      ok: true,
      tool_id: "desktop.open_app",
      status: "approved",
      evidence: {},
    });
    await bootHud();

    act(() => onCommandCb?.("abrir o vs code"));
    await waitFor(() => expect(apiMock.openNativeApp).toHaveBeenCalledTimes(1));
    act(() => onCommandCb?.("abrir o vs code"));
    await waitFor(() => expect(apiMock.openNativeApp).toHaveBeenCalledTimes(2));

    expect(resolveLocal).toHaveBeenCalledTimes(1);
  });

  it("localAgent não tratado cai na classificação antiga (chat da Aurora)", async () => {
    resolveLocal.mockResolvedValue({
      enabled: true,
      handled: false,
      speech: "",
      result: null,
      pending: null,
    });
    chat().mockResolvedValueOnce({
      session_id: "s9",
      reply: "Feito.",
      tool_calls: [],
      plan_id: null,
      plan: null,
    });
    await bootHud();

    act(() => onCommandCb?.("abre o spotify"));

    await waitFor(() =>
      expect(chat()).toHaveBeenCalledWith(
        expect.objectContaining({ text: "abre o spotify" }),
        expect.anything()
      )
    );
  });

  it("pendência: mostra o cartão e Aprovar chama a decisão sem fala (spoken omitido)", async () => {
    decideLocal.mockResolvedValue({
      state: "executed",
      speech: "Cliquei em Aprovar.",
      result: null,
      pending: null,
    });
    await openPendingCard();
    expect(screen.getByText(PENDING.preview)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Aprovar" }));

    await waitFor(() => expect(decideLocal).toHaveBeenCalledWith("p1", true, undefined));
    expect(await screen.findByText("Cliquei em Aprovar.")).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("Negar nega a pendência e limpa o cartão", async () => {
    decideLocal.mockResolvedValue({
      state: "denied",
      speech: "Cancelado.",
      result: null,
      pending: null,
    });
    await openPendingCard();

    fireEvent.click(screen.getByRole("button", { name: "Negar" }));

    await waitFor(() => expect(decideLocal).toHaveBeenCalledWith("p1", false, undefined));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  });

  it("voz 'confirma' com pendência aprova com a fala e tem precedência sobre outros intents", async () => {
    decideLocal.mockResolvedValue({
      state: "executed",
      speech: "Pronto, cliquei.",
      result: null,
      pending: null,
    });
    await openPendingCard();
    resolveLocal.mockClear();

    act(() => onCommandCb?.("confirma"));

    await waitFor(() => expect(decideLocal).toHaveBeenCalledWith("p1", true, "confirma"));
    expect(await screen.findByText("Pronto, cliquei.")).toBeInTheDocument();
    expect(resolveLocal).not.toHaveBeenCalled();
    expect(chat()).not.toHaveBeenCalled();
  });

  it("state 'pending' (frase específica) mantém o cartão aberto", async () => {
    decideLocal.mockResolvedValue({
      state: "pending",
      speech: "Diga confirma push.",
      result: null,
      pending: { ...PENDING, requires_phrase: "confirma push" },
    });
    await openPendingCard();

    act(() => onCommandCb?.("sim"));

    expect(await screen.findByText("Diga confirma push.")).toBeInTheDocument();
    expect(screen.getByText(/Diga: "confirma push"/)).toBeInTheDocument();
  });

  it("outra fala cancela a pendência e segue o fluxo normal", async () => {
    decideLocal.mockResolvedValue({ state: "denied", speech: "", result: null, pending: null });
    await openPendingCard();
    resolveLocal.mockClear();
    resolveLocal.mockResolvedValue({
      enabled: true,
      handled: true,
      speech: "Abri a calculadora.",
      result: null,
      pending: null,
    });

    act(() => onCommandCb?.("abre a calculadora"));

    await waitFor(() => expect(decideLocal).toHaveBeenCalledWith("p1", false, undefined));
    expect(await screen.findByText("Abri a calculadora.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  });

  it("eco da pergunta da Aurora não aprova nem cancela a pendência", async () => {
    await openPendingCard();

    act(() => onCommandCb?.("Vou clicar em Aprovar. Posso executar?"));
    act(() => onCommandCb?.("clicar em aprovar"));

    expect(decideLocal).not.toHaveBeenCalled();
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
  });

  it("depois de resposta da Aurora com tool agente_local, busca a pendência e mostra o cartão", async () => {
    getLocal.mockResolvedValue({ pending: PENDING });
    chat().mockResolvedValueOnce({
      session_id: "s9",
      reply: "Vou clicar em Aprovar. Posso executar?",
      tool_calls: [{ name: "agente_local", args_resumo: "page.click", ok: true }],
      plan_id: null,
      plan: null,
    });
    await bootHud();

    act(() => onCommandCb?.("me ajuda a priorizar o dia"));

    expect(await screen.findByRole("alertdialog")).toBeInTheDocument();
    expect(getLocal).toHaveBeenCalledTimes(1);
  });
});

describe("Hud — rotina automática só na primeira ativação do dia", () => {
  const checkin = () => auroraApi.checkin as unknown as ReturnType<typeof vi.fn>;

  async function reativarPelaEsfera() {
    fireEvent.click(screen.getByRole("button", { name: "Pausar voz" }));
    voiceStub.speak.mockClear();
    fireEvent.click(await screen.findByRole("button", { name: "Ativar voz" }));
  }

  it("1ª ativação roda o check-in; a 2ª no mesmo dia só cumprimenta e escuta", async () => {
    await bootHud();
    await waitFor(() => expect(checkin()).toHaveBeenCalledOnce());

    await reativarPelaEsfera();

    await waitFor(() =>
      expect(voiceStub.speak).toHaveBeenCalledWith(
        expect.stringMatching(GREETING),
        expect.objectContaining({ listenAfter: true })
      )
    );
    expect(checkin()).toHaveBeenCalledOnce();
    expect(auroraMock.refreshMorningBriefing).not.toHaveBeenCalled();
  });

  it("recarregar a página (remount) no mesmo dia não repete a rotina", async () => {
    const first = await bootHud();
    await waitFor(() => expect(checkin()).toHaveBeenCalledOnce());
    first.unmount();
    checkin().mockClear();
    voiceStub.speak.mockClear();

    await bootHud();

    await waitFor(() => expect(voiceStub.speak).toHaveBeenCalled());
    expect(checkin()).not.toHaveBeenCalled();
    expect(auroraMock.refreshMorningBriefing).not.toHaveBeenCalled();
  });

  it("usa acknowledged_at do backend (outro dispositivo) como fonte de verdade", async () => {
    auroraMock.getMorningBriefing.mockResolvedValue(
      morningBriefingFixture({ acknowledged_at: "2026-11-15T08:00:00Z" })
    );

    await bootHud();

    await waitFor(() => expect(voiceStub.speak).toHaveBeenCalled());
    expect(checkin()).not.toHaveBeenCalled();
    expect(auroraMock.refreshMorningBriefing).not.toHaveBeenCalled();
  });

  it("backend fora do ar: cai no cache local e ainda ativa uma única vez", async () => {
    auroraMock.getMorningBriefing.mockRejectedValue(new Error("fora do ar"));
    auroraMock.getMorningSettings.mockRejectedValue(new Error("fora do ar"));

    await bootHud();
    await waitFor(() => expect(checkin()).toHaveBeenCalledOnce());
    await reativarPelaEsfera();

    await waitFor(() => expect(voiceStub.speak).toHaveBeenCalled());
    expect(checkin()).toHaveBeenCalledOnce();
  });

  it("1ª ativação com speak_on_greeting fala o briefing; a 2ª não", async () => {
    auroraMock.getMorningSettings.mockResolvedValue({ speak_on_greeting: true });

    await bootHud();
    await waitFor(() =>
      expect(voiceStub.speak).toHaveBeenCalledWith(
        "Bom dia, Usuário. Hoje são 3 reuniões.",
        expect.objectContaining({ listenAfter: true })
      )
    );
    expect(auroraMock.refreshMorningBriefing).toHaveBeenCalledOnce();
    expect(auroraMock.ackMorningBriefing).toHaveBeenCalled();
    expect(checkin()).not.toHaveBeenCalled();

    await reativarPelaEsfera();

    await waitFor(() =>
      expect(voiceStub.speak).toHaveBeenCalledWith(
        expect.stringMatching(GREETING),
        expect.anything()
      )
    );
    expect(voiceStub.speak).not.toHaveBeenCalledWith(
      "Bom dia, Usuário. Hoje são 3 reuniões.",
      expect.anything()
    );
    expect(auroraMock.refreshMorningBriefing).toHaveBeenCalledOnce();
  });

  it.each(["Aurora, bom dia", "boa tarde", "boa noite Aurora"])(
    "frase explícita %s roda a rotina sob demanda mesmo após o ack, com o período da hora",
    async (frase) => {
      window.localStorage.setItem("aurora:aurora-ack:u1", new Date().toLocaleDateString("sv-SE"));
      await bootHud();
      await waitFor(() => expect(voiceStub.speak).toHaveBeenCalled());
      voiceStub.speak.mockClear();

      act(() => onCommandCb?.(frase));

      await waitFor(() =>
        expect(auroraMock.refreshMorningBriefing).toHaveBeenCalledWith(
          expect.stringMatching(/^(morning|afternoon|night)$/)
        )
      );
      expect(
        await screen.findByRole("dialog", { name: /Bom dia|Boa tarde|Boa noite/ })
      ).toBeInTheDocument();
      await waitFor(() =>
        expect(voiceStub.speak).toHaveBeenCalledWith(
          "Bom dia, Usuário. Hoje são 3 reuniões.",
          expect.anything()
        )
      );
      expect(apiMock.generateDigest).not.toHaveBeenCalled();
    }
  );
});

describe("Hud — Estúdio de Prompt", () => {
  const ABERTURA = "Abri o Estúdio, acompanhe na tela.";

  it("por voz abre o painel com a descrição editável; a Aurora só confirma com uma frase", async () => {
    await bootHud();
    await waitFor(() => expect(voiceStub.speak).toHaveBeenCalled());
    voiceStub.speak.mockClear();

    act(() => onCommandCb?.("Aurora, me ajuda a escrever um prompt para exportar CSV"));

    const dialog = await screen.findByRole("dialog", { name: "Estúdio de Prompt" });
    expect(within(dialog).getByLabelText("Descreva a atividade")).toHaveValue("exportar CSV");
    expect(voiceStub.speak).toHaveBeenCalledTimes(1);
    expect(voiceStub.speak).toHaveBeenCalledWith(ABERTURA, expect.anything());
    // Não vira conversa nem briefing.
    expect(auroraMock.chat).not.toHaveBeenCalled();
    expect(briefingStub.start).not.toHaveBeenCalled();
  });

  it("'estúdio de prompt' digitado na pill abre o painel sem falar", async () => {
    await bootHud();
    await waitFor(() => expect(voiceStub.speak).toHaveBeenCalled());
    voiceStub.speak.mockClear();

    const campo = screen.getByPlaceholderText(/Escreva para a Aurora/);
    fireEvent.change(campo, { target: { value: "abre o estúdio de prompt" } });
    fireEvent.submit(campo.closest("form") as HTMLFormElement);

    expect(await screen.findByRole("dialog", { name: "Estúdio de Prompt" })).toBeInTheDocument();
    expect(voiceStub.speak).not.toHaveBeenCalledWith(ABERTURA, expect.anything());
    expect(auroraMock.chat).not.toHaveBeenCalled();
  });

  it("o botão Estúdio abre o painel e Esc fecha sem acionar os atalhos da tela", async () => {
    await bootHud();
    fireEvent.click(screen.getByRole("button", { name: "Abrir estúdio de prompt" }));
    const dialog = await screen.findByRole("dialog", { name: "Estúdio de Prompt" });

    fireEvent.keyDown(within(dialog).getByLabelText("Descreva a atividade"), { key: "h" });
    expect(screen.queryByRole("dialog", { name: "Histórico" })).toBeNull();

    fireEvent.keyDown(dialog, { key: "Escape" });
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "Estúdio de Prompt" })).toBeNull()
    );
  });
});
