import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { auroraApi } from "../lib/auroraApi";
import {
  agendaFixture,
  morningBriefingFixture,
  uptimeTargetFixture,
  weatherFixture,
} from "../test/auroraFixture";
import { Dashboard } from "./Dashboard";

vi.mock("../lib/auth", () => ({
  useAuth: () => ({ user: { name: "Arthur" } }),
}));

vi.mock("../lib/api", () => ({
  authorizedFetch: vi.fn().mockResolvedValue({ ok: false, status: 503, json: async () => ({}) }),
  api: {
    health: vi.fn().mockResolvedValue({ status: "ok", db: "ok", llm: "configured" }),
    listAgents: vi.fn().mockResolvedValue([
      {
        id: "aurora",
        name: "Aurora",
        role: "Orquestrador",
        color: "blue",
        enabled: true,
        order: 1,
      },
    ]),
    listProjects: vi.fn().mockResolvedValue([]),
    listTasks: vi.fn().mockResolvedValue([]),
    listBriefings: vi.fn().mockResolvedValue([]),
    getBriefing: vi.fn(),
    getRadarLatest: vi.fn().mockResolvedValue(null),
    listLocalProjects: vi.fn().mockResolvedValue({ roots: [], projects: [] }),
    listToolShortcuts: vi.fn().mockResolvedValue([]),
    getPersonalSettings: vi.fn().mockResolvedValue({
      digest_auto: false,
      digest_speak: false,
      digest_length: "short",
      timezone: "America/Sao_Paulo",
      weather_city: null,
    }),
    personalSummary: vi
      .fn()
      .mockResolvedValue({ action_emails: 0, headlines: 0, next_event: null }),
    listCalendar: vi.fn().mockResolvedValue([]),
    listEmails: vi.fn().mockResolvedValue([]),
    listNewsTopics: vi.fn().mockResolvedValue([]),
    listNews: vi.fn().mockResolvedValue([]),
    generateDigest: vi.fn(),
  },
}));

vi.mock("../lib/auroraApi", () => ({
  auroraApi: {
    getAgendaToday: vi.fn(),
    getWeather: vi.fn(),
    getUptime: vi.fn(),
    getMorningBriefing: vi.fn(),
    getNow: vi.fn(),
  },
}));

const DEFAULT_CARDS = [
  "tasks",
  "radar-ia",
  "briefing",
  "calendar",
  "agenda-outlook",
  "weather",
  "health",
  "morning-briefing",
  "agora",
];

function renderDashboard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

function cardIdsInVisualOrder(container: HTMLElement) {
  return Array.from(container.querySelectorAll<HTMLElement>("[data-cockpit-card]"))
    .sort((a, b) => Number(a.style.order) - Number(b.style.order))
    .map((card) => card.dataset.cockpitCard);
}

describe("Dashboard", () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.mocked(auroraApi.getAgendaToday).mockResolvedValue(agendaFixture());
    vi.mocked(auroraApi.getWeather).mockResolvedValue(weatherFixture());
    vi.mocked(auroraApi.getUptime).mockResolvedValue({
      targets: [uptimeTargetFixture({ name: "API Aurora" })],
      open_incidents: [],
    });
    vi.mocked(auroraApi.getMorningBriefing).mockResolvedValue(morningBriefingFixture());
    vi.mocked(auroraApi.getNow).mockResolvedValue({
      generated_at: "2026-11-14T09:00:00",
      quiet_hours: false,
      items: [],
    });
  });

  it("renderiza a estrutura principal do Command Center", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <Dashboard />
        </MemoryRouter>
      </QueryClientProvider>
    );

    expect(
      screen.getByRole("heading", { name: /bom dia|boa tarde|boa noite/i })
    ).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Briefing do dia" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Tarefas" })).toBeInTheDocument();
    expect(document.querySelector('[data-cockpit-card="radar-ia"]')).toHaveTextContent("Radar IA");
    expect(screen.queryByRole("heading", { name: "Caixa de entrada" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Radar de notícias" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Morning Jest" })).not.toBeInTheDocument();
    expect(
      screen.getByRole("textbox", { name: "Campo de comando do Cockpit" })
    ).toBeInTheDocument();
  });

  it("mostra o Radar IA logo depois de Tarefas e destacado por padrão", async () => {
    const { container } = renderDashboard();
    await screen.findByRole("heading", { name: "Briefing do dia" });

    expect(cardIdsInVisualOrder(container)).toEqual(DEFAULT_CARDS);
    expect(container.querySelector('[data-cockpit-card="radar-ia"]')).toHaveClass("ring-1");
  });

  it("mostra Agenda Outlook e Clima logo depois da Agenda, sem destaque", async () => {
    const { container } = renderDashboard();
    await screen.findByRole("heading", { name: "Briefing do dia" });

    const order = cardIdsInVisualOrder(container);
    expect(order.indexOf("agenda-outlook")).toBe(order.indexOf("calendar") + 1);
    expect(order.indexOf("weather")).toBe(order.indexOf("agenda-outlook") + 1);
    expect(await screen.findByText("Agenda Outlook · hoje")).toBeInTheDocument();
    expect(await screen.findByText(/^Clima ·/)).toBeInTheDocument();

    const highlighted = container.querySelectorAll("[data-cockpit-card].ring-1");
    expect(highlighted).toHaveLength(4);
    for (const id of ["agenda-outlook", "weather"]) {
      expect(container.querySelector(`[data-cockpit-card="${id}"]`)).not.toHaveClass("ring-1");
    }
  });

  it("preferências antigas com quatro destaques não promovem os cards novos", async () => {
    window.localStorage.setItem(
      "aurora.cockpit.cards.v1",
      JSON.stringify({
        order: ["calendar", "tasks", "briefing", "radar-ia"],
        highlighted: ["calendar", "tasks", "briefing", "radar-ia"],
      })
    );
    const { container } = renderDashboard();
    await screen.findByRole("heading", { name: "Briefing do dia" });

    expect(cardIdsInVisualOrder(container)).toEqual([
      "calendar",
      "agenda-outlook",
      "weather",
      "health",
      "morning-briefing",
      "agora",
      "tasks",
      "briefing",
      "radar-ia",
    ]);
    expect(container.querySelectorAll("[data-cockpit-card].ring-1")).toHaveLength(4);
    expect(container.querySelector('[data-cockpit-card="weather"]')).not.toHaveClass("ring-1");
  });

  it("não quebra com preferências antigas que citam cards removidos", async () => {
    window.localStorage.setItem(
      "aurora.cockpit.cards.v1",
      JSON.stringify({
        order: ["emails", "news", "morning-jest", "tasks", "briefing", "calendar"],
        highlighted: ["tasks", "briefing", "calendar", "emails"],
      })
    );
    const { container } = renderDashboard();
    await screen.findByRole("heading", { name: "Briefing do dia" });

    expect(cardIdsInVisualOrder(container)).toEqual(DEFAULT_CARDS);
    expect(screen.queryByRole("heading", { name: "Caixa de entrada" })).not.toBeInTheDocument();
  });

  it("não quebra com JSON inválido no localStorage", async () => {
    window.localStorage.setItem("aurora.cockpit.cards.v1", "{quebrado");
    const { container } = renderDashboard();
    await screen.findByRole("heading", { name: "Briefing do dia" });

    expect(cardIdsInVisualOrder(container)).toEqual(DEFAULT_CARDS);
  });
});
