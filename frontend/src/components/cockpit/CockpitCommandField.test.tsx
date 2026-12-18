import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../lib/api", () => ({
  authorizedFetch: vi.fn().mockResolvedValue({ ok: false, status: 503, json: async () => ({}) }),
  api: {
    listLocalProjects: vi.fn().mockResolvedValue({
      roots: ["Pessoal"],
      projects: [
        {
          id: "a".repeat(24),
          name: "Aurora",
          root: "Pessoal",
          relative_path: "aurora",
          project_type: "python",
          branch: "main",
          modified_at: "2026-07-14T00:00:00Z",
          technologies: ["python"],
          documentation: "README.md",
        },
      ],
    }),
    listTasks: vi
      .fn()
      .mockResolvedValue([
        { id: "task-1", title: "Revisar contrato", status: "open", priority: "medium" },
      ]),
    listToolShortcuts: vi.fn().mockResolvedValue([]),
    createTask: vi.fn().mockResolvedValue({ id: "task-2" }),
    updateTask: vi.fn().mockResolvedValue({ id: "task-1" }),
    createToolShortcut: vi.fn().mockResolvedValue({ id: "tool-1" }),
    executeToolShortcut: vi.fn(),
    summarizeLocalProject: vi.fn().mockResolvedValue({
      summary: "Cockpit pessoal seguro.",
      summary_source: "documentation",
    }),
    openProjectInClaude: vi.fn(),
    openNativeApp: vi.fn(),
    openUrlAutomation: vi.fn(),
  },
}));

import { api, authorizedFetch } from "../../lib/api";
import { ROUTES } from "../../config/routes";
import { CockpitCommandField } from "./CockpitCommandField";

function LocationProbe() {
  return <output data-testid="pathname">{useLocation().pathname}</output>;
}

function renderField(initialPath = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initialPath]}>
        <CockpitCommandField />
        <LocationProbe />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

/** Responde só a `/aurora/agenda/sync`; as demais rotas (ex.: voz) mantêm o 503 padrão do mock. */
function mockAgendaSync(body: Record<string, unknown>) {
  vi.mocked(authorizedFetch).mockImplementation(
    async (path) =>
      ({
        ok: path === "/aurora/agenda/sync",
        status: path === "/aurora/agenda/sync" ? 200 : 503,
        json: async () => (path === "/aurora/agenda/sync" ? body : {}),
      }) as Response
  );
}

function enterCommand(command: string) {
  fireEvent.change(screen.getByRole("textbox", { name: "Campo de comando do Cockpit" }), {
    target: { value: command },
  });
  fireEvent.click(screen.getByRole("button", { name: "Revisar comando" }));
}

describe("CockpitCommandField", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("só conclui uma tarefa depois de confirmação", async () => {
    renderField();
    enterCommand("conclua a tarefa Revisar contrato");

    expect((await screen.findAllByText(/Confirme a conclusão/)).length).toBeGreaterThan(0);
    expect(api.updateTask).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /Confirmar/ }));

    await waitFor(() => expect(api.updateTask).toHaveBeenCalledWith("task-1", { status: "done" }));
  });

  it("revisa e cadastra uma ferramenta URL estruturada", async () => {
    renderField();
    enterCommand("adicione ferramenta Docs URL https://docs.python.org");

    expect((await screen.findAllByText(/Confirme o cadastro/)).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: /Confirmar/ }));

    await waitFor(() =>
      expect(api.createToolShortcut).toHaveBeenCalledWith({
        name: "Docs",
        kind: "url",
        target: "https://docs.python.org",
      })
    );
  });

  it("resume projeto por ID opaco sem enviar caminho", async () => {
    renderField();
    enterCommand("resuma o projeto Aurora");

    expect(await screen.findByText("Cockpit pessoal seguro.")).toBeInTheDocument();
    expect(api.summarizeLocalProject).toHaveBeenCalledWith("a".repeat(24));
  });

  it.each([
    "abrir tela de emails",
    "abrir tela de noticias",
    "abrir tela do digest",
    "abrir tela de briefing",
    "meus e-mails",
    "tem e-mail importante?",
    "atualizar notícias",
    "bom dia Aurora",
    "fazer o briefing do dia",
  ])("não navega para tela removida com %s", async (command) => {
    renderField("/tasks");
    enterCommand(command);

    await waitFor(() => expect(screen.getByTestId("pathname")).toHaveTextContent(ROUTES.cockpit));
  });

  it("sincroniza a agenda de verdade e informa o resultado", async () => {
    mockAgendaSync({ sincronizado: true, captured_at: "2026-11-15T10:00:00-03:00" });
    renderField();
    enterCommand("atualize a agenda");

    expect(await screen.findByText("Agenda sincronizada.")).toBeInTheDocument();
    expect(authorizedFetch).toHaveBeenCalledWith(
      "/aurora/agenda/sync",
      expect.objectContaining({ method: "POST" })
    );
  });

  it("mostra o motivo amigável quando o Hermes está desligado", async () => {
    mockAgendaSync({ sincronizado: false, motivo: "O gateway do Hermes está parado." });
    renderField();
    enterCommand("sincroniza a agenda");

    expect(await screen.findByText("O gateway do Hermes está parado.")).toBeInTheDocument();
  });

  it.each([
    ["minha agenda", ROUTES.calendar],
    ["abrir tela de clima", ROUTES.weather],
  ])("navega %s para a rota atual", async (command, path) => {
    renderField();
    enterCommand(command);

    await waitFor(() => expect(screen.getByTestId("pathname")).toHaveTextContent(path));
  });
});
