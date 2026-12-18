import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AuroraRun } from "../types/aurora";
import ExecucoesDefault, { ExecucoesPage } from "./Execucoes";

const getRuns = vi.fn();

vi.mock("../lib/auroraApi", () => ({
  auroraApi: { getRuns: () => getRuns() },
}));

const WORKTREE = "/work/orca/proj-alfa/aurora-feat-x";

function run(overrides: Partial<AuroraRun> = {}): AuroraRun {
  return {
    id: "r1",
    plan_id: "p1",
    project_id: "alfa",
    project_name: "Projeto Alfa",
    worktree_path: WORKTREE,
    branch: "aurora/feat-x",
    state: "running",
    last_snapshot: {
      tail: ["linha 1", "linha 2", "", "linha 3", "linha 4", "linha 5", "linha 6", "linha 7"],
      ahead: 1,
      dirty_count: 2,
      checked_at: "2026-11-14T12:00:00Z",
      agent_state: "working",
    },
    pr_url: null,
    created_at: "2026-11-14T11:00:00Z",
    finished_at: null,
    ...overrides,
  };
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ExecucoesPage />
    </QueryClientProvider>
  );
}

describe("ExecucoesPage", () => {
  beforeEach(() => {
    getRuns.mockReset();
  });

  it("exporta nomeado e default", () => {
    expect(ExecucoesDefault).toBe(ExecucoesPage);
  });

  it("renderiza a lista com projeto, branch e labels de estado em PT-BR", async () => {
    getRuns.mockResolvedValue({
      items: [
        run(),
        run({ id: "r2", project_name: "Projeto Beta", state: "dispatched", last_snapshot: null }),
        run({ id: "r3", project_name: "Projeto Gama", state: "asking" }),
        run({ id: "r4", project_name: "Projeto Delta", state: "done" }),
        run({ id: "r5", project_name: "Projeto Eps", state: "error" }),
      ],
    });
    renderPage();

    expect(await screen.findByText("Projeto Alfa")).toBeInTheDocument();
    expect(screen.getAllByText("aurora/feat-x")).toHaveLength(5);
    for (const label of ["Rodando", "Despachado", "Perguntando", "Concluído", "Erro"]) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
    expect(screen.getByText("Sem saída do terminal ainda.")).toBeInTheDocument();
  });

  it("mostra só as últimas 6 linhas não vazias do terminal", async () => {
    getRuns.mockResolvedValue({ items: [run()] });
    renderPage();

    const terminal = await screen.findByLabelText("Terminal de Projeto Alfa");
    expect(terminal.textContent).toContain("linha 7");
    expect(terminal.textContent).toContain("linha 2");
    expect(terminal.textContent).not.toContain("linha 1linha");
    expect(within(terminal).getAllByText(/^linha \d$/)).toHaveLength(6);
  });

  it("mostra o link do PR só quando existe", async () => {
    getRuns.mockResolvedValue({
      items: [
        run({ pr_url: "https://github.com/org/repo/pull/7" }),
        run({ id: "r2", project_name: "Sem PR" }),
      ],
    });
    renderPage();

    const links = await screen.findAllByRole("link", { name: /Ver PR/ });
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", "https://github.com/org/repo/pull/7");
    expect(links[0]).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("Abrir no Orca revela o caminho da worktree e copia", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    getRuns.mockResolvedValue({ items: [run()] });
    renderPage();

    const button = await screen.findByRole("button", { name: /Abrir no Orca/ });
    expect(screen.queryByText(WORKTREE)).not.toBeInTheDocument();
    fireEvent.click(button);
    expect(screen.getByText(WORKTREE)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Copiar caminho/ }));
    expect(writeText).toHaveBeenCalledWith(WORKTREE);
    expect(await screen.findByText("Copiado")).toBeInTheDocument();
  });

  it("mostra estado vazio", async () => {
    getRuns.mockResolvedValue({ items: [] });
    renderPage();
    expect(await screen.findByText("Nenhuma execução despachada ainda.")).toBeInTheDocument();
  });

  it("mostra erro", async () => {
    getRuns.mockRejectedValue(new Error("Erro 500"));
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Erro 500");
  });

  it("mostra carregamento enquanto busca", () => {
    getRuns.mockReturnValue(new Promise(() => undefined));
    renderPage();
    expect(screen.getByLabelText("Carregando conteúdo")).toBeInTheDocument();
  });
});
