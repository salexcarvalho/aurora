import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type {
  AuroraSession,
  AuroraSessionDetail,
  AuroraSessionResume,
  AuroraSessionTask,
} from "../types/aurora";
import SessoesDefault, { SessoesPage } from "./Sessoes";

const api = vi.hoisted(() => ({
  listSessions: vi.fn(),
  createSession: vi.fn(),
  getSession: vi.fn(),
  listSessionEvents: vi.fn(),
  resumeSession: vi.fn(),
  addSessionContext: vi.fn(),
  addSessionDecision: vi.fn(),
  addSessionTask: vi.fn(),
  dispatchSessionTask: vi.fn(),
  decideSessionTask: vi.fn(),
  completeSessionTask: vi.fn(),
}));

const auth = vi.hoisted(() => ({ canManage: true }));

vi.mock("../lib/auroraApi", () => ({ auroraApi: api }));
vi.mock("../lib/auth", () => ({
  useAuth: () => ({ hasPermission: () => auth.canManage }),
}));

const STAMP = "2026-11-14T12:00:00Z";
const SESSION_ID = "s1";

function session(overrides: Partial<AuroraSession> = {}): AuroraSession {
  return {
    id: SESSION_ID,
    title: "Migrar o módulo de agenda",
    project_id: null,
    orchestrator_model: "claude-opus-5-5",
    status: "active",
    owner_user_id: "u1",
    created_at: STAMP,
    updated_at: STAMP,
    ...overrides,
  };
}

function task(overrides: Partial<AuroraSessionTask> = {}): AuroraSessionTask {
  return {
    id: "t-ready",
    session_id: SESSION_ID,
    objective: "Escrever testes da agenda",
    minimal_context: "",
    limits: [],
    acceptance_criteria: ["Cobertura acima de 80%"],
    worktree: null,
    executor_model: "claude-sonnet-5-5",
    risk: "low",
    mechanical: false,
    sensitive_actions: [],
    status: "ready",
    created_at: STAMP,
    updated_at: STAMP,
    ...overrides,
  };
}

const PENDING = task({
  id: "t-pend",
  objective: "Publicar a versão nova",
  risk: "high",
  sensitive_actions: ["push", "deploy"],
  status: "pending_approval",
});
const READY = task();
const RUNNING = task({ id: "t-run", objective: "Refatorar o serviço", status: "in_progress" });

function detail(overrides: Partial<AuroraSessionDetail> = {}): AuroraSessionDetail {
  return {
    ...session(),
    context: [
      { id: "c1", kind: "goal", content: "Entregar até sexta", active: true, created_at: STAMP },
      {
        id: "c2",
        kind: "note",
        content: "Nota antiga descartada",
        active: false,
        created_at: STAMP,
      },
    ],
    decisions: [
      {
        id: "d1",
        title: "Usar SSE em vez de polling",
        rationale: "Menos carga no backend",
        alternatives: [],
        status: "accepted",
        created_at: STAMP,
      },
    ],
    tasks: [PENDING, READY, RUNNING],
    runs: [],
    handoffs: [
      {
        id: "h1",
        task_id: "t-run",
        from_role: "executor",
        to_role: "orchestrator",
        summary: "Serviço refatorado, falta revisar",
        artifacts: [],
        next_steps: ["Revisar diff"],
        created_at: STAMP,
      },
    ],
    artifacts: [
      {
        id: "a1",
        task_id: null,
        kind: "link",
        label: "PR rascunho",
        uri: "https://example.com/pr/1",
        created_at: STAMP,
      },
      {
        id: "a2",
        task_id: null,
        kind: "file",
        label: "Relatório",
        uri: "javascript:alert(1)",
        created_at: STAMP,
      },
    ],
    ...overrides,
  };
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <SessoesPage />
    </QueryClientProvider>
  );
}

async function taskCard(objective: string) {
  return within(await screen.findByRole("listitem", { name: `Tarefa: ${objective}` }));
}

describe("SessoesPage", () => {
  beforeEach(() => {
    for (const fn of Object.values(api)) fn.mockReset();
    auth.canManage = true;
    api.listSessions.mockResolvedValue([session()]);
    api.getSession.mockResolvedValue(detail());
    api.listSessionEvents.mockResolvedValue([]);
  });

  it("filtra as sessões do Estúdio: selo, ocultar e só elas (a lista é refeita pelo backend)", async () => {
    const plain = session({ id: "plain", title: "Sessão comum" });
    const studio = session({ id: "studio", title: "Estúdio: exportar csv", studio: true });
    api.listSessions.mockImplementation(async (filter = "include") => {
      if (filter === "exclude") return [plain];
      if (filter === "only") return [studio];
      return [plain, studio];
    });
    renderPage();

    const list = await screen.findByRole("list", { name: "Lista de sessões" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    expect(within(list).getByText("Estúdio")).toBeInTheDocument(); // selo só na sessão do Estúdio

    const filter = screen.getByLabelText("Filtrar sessões");
    fireEvent.change(filter, { target: { value: "exclude" } });
    await waitFor(() => expect(api.listSessions).toHaveBeenLastCalledWith("exclude"));
    await waitFor(() => expect(screen.queryByText("Estúdio: exportar csv")).toBeNull());
    expect(screen.getByText("Sessão comum")).toBeInTheDocument();

    fireEvent.change(filter, { target: { value: "only" } });
    await waitFor(() => expect(api.listSessions).toHaveBeenLastCalledWith("only"));
    expect(await screen.findByText("Estúdio: exportar csv")).toBeInTheDocument();
    expect(screen.queryByText("Sessão comum")).toBeNull();
  });

  it("filtro sem resultado mostra mensagem própria", async () => {
    api.listSessions.mockImplementation(async (filter = "include") =>
      filter === "only" ? [] : [session()]
    );
    renderPage();
    await screen.findByRole("list", { name: "Lista de sessões" });
    fireEvent.change(screen.getByLabelText("Filtrar sessões"), { target: { value: "only" } });
    expect(await screen.findByText("Nenhuma sessão neste filtro.")).toBeInTheDocument();
  });

  it("exporta nomeado e default", () => {
    expect(SessoesDefault).toBe(SessoesPage);
  });

  it("renderiza o snapshot: contexto ativo, tarefas por status, decisões, handoffs e artefatos", async () => {
    renderPage();

    expect(
      await screen.findByRole("heading", { name: "Migrar o módulo de agenda" })
    ).toBeInTheDocument();
    expect(screen.getByText("Entregar até sexta")).toBeInTheDocument();
    expect(screen.queryByText("Nota antiga descartada")).not.toBeInTheDocument();

    for (const label of ["Aguardando aprovação", "Pronta", "Em andamento"]) {
      expect(screen.getByRole("region", { name: label })).toBeInTheDocument();
    }
    expect(screen.queryByRole("region", { name: "Concluída" })).not.toBeInTheDocument();

    expect(screen.getByText("Usar SSE em vez de polling")).toBeInTheDocument();
    expect(screen.getByText("Serviço refatorado, falta revisar")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "PR rascunho" })).toHaveAttribute(
      "href",
      "https://example.com/pr/1"
    );
    expect(screen.queryByRole("link", { name: "Relatório" })).not.toBeInTheDocument();
    expect(screen.getByText("javascript:alert(1)")).toBeInTheDocument();
  });

  it("destaca as aprovações pendentes no topo da sessão", async () => {
    renderPage();

    const banner = within(await screen.findByRole("region", { name: "Aprovações pendentes" }));
    expect(banner.getByRole("heading", { name: "Aprovações pendentes (1)" })).toBeInTheDocument();
    expect(banner.getByText("Publicar a versão nova")).toBeInTheDocument();
    expect(banner.getByText("(push, deploy)")).toBeInTheDocument();

    fireEvent.click(
      banner.getByRole("button", { name: "Ir para a tarefa: Publicar a versão nova" })
    );
    expect(document.activeElement).toHaveAttribute("id", "session-task-t-pend");
  });

  it("não mostra o destaque quando não há aprovação pendente", async () => {
    api.getSession.mockResolvedValue(detail({ tasks: [READY] }));
    renderPage();

    await screen.findByText("Entregar até sexta");
    expect(screen.queryByRole("region", { name: "Aprovações pendentes" })).not.toBeInTheDocument();
  });

  it("lista a timeline de eventos, do mais recente para o mais antigo", async () => {
    api.listSessionEvents.mockResolvedValue([
      { id: 1, type: "session.created", payload: {}, actor: "u1", created_at: STAMP },
      { id: 2, type: "task.dispatched", payload: {}, actor: "u1", created_at: STAMP },
      { id: 3, type: "tipo.novo", payload: {}, actor: "system", created_at: STAMP },
    ]);
    renderPage();

    const list = await screen.findByRole("list", { name: "Eventos da sessão" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("tipo.novo");
    expect(rows[1]).toHaveTextContent("Pacote despachado (registrado)");
    expect(rows[2]).toHaveTextContent("Sessão criada");
    expect(api.listSessionEvents).toHaveBeenCalledWith(SESSION_ID);
  });

  it("mostra estado vazio e erro na timeline sem derrubar a sessão", async () => {
    renderPage();
    expect(await screen.findByText("Nenhum evento registrado.")).toBeInTheDocument();
  });

  it("mostra erro da timeline em alerta", async () => {
    api.listSessionEvents.mockRejectedValue(new Error("Erro 500 nos eventos"));
    renderPage();
    expect(await screen.findByText("Erro 500 nos eventos")).toBeInTheDocument();
    expect(screen.getByText("Entregar até sexta")).toBeInTheDocument();
  });

  it("não oferece push, merge nem deploy como botão", async () => {
    renderPage();
    await screen.findByText("Entregar até sexta");
    for (const nome of [/push/i, /merge/i, /deploy/i]) {
      expect(screen.queryByRole("button", { name: nome })).not.toBeInTheDocument();
    }
  });

  it("aprovar tarefa pendente chama a decisão com a tarefa e o veredito certos", async () => {
    api.decideSessionTask.mockResolvedValue({ ...PENDING, status: "ready" });
    renderPage();

    const card = await taskCard("Publicar a versão nova");
    fireEvent.click(card.getByRole("button", { name: "Aprovar tarefa" }));
    fireEvent.change(card.getByLabelText("Motivo da aprovação"), {
      target: { value: "  Revisei o escopo  " },
    });
    fireEvent.click(card.getByRole("button", { name: "Confirmar aprovação" }));

    await waitFor(() =>
      expect(api.decideSessionTask).toHaveBeenCalledWith("t-pend", "approved", "Revisei o escopo")
    );
    await waitFor(() => expect(api.getSession).toHaveBeenCalledTimes(2));
  });

  it("rejeitar tarefa pendente envia rejected", async () => {
    api.decideSessionTask.mockResolvedValue({ ...PENDING, status: "blocked" });
    renderPage();

    const card = await taskCard("Publicar a versão nova");
    fireEvent.click(card.getByRole("button", { name: "Rejeitar" }));

    await waitFor(() => expect(api.decideSessionTask).toHaveBeenCalledWith("t-pend", "rejected"));
  });

  it("tarefa pending_approval mostra aviso e não permite dispatch", async () => {
    renderPage();

    const card = await taskCard("Publicar a versão nova");
    expect(card.getByRole("status")).toHaveTextContent(/aguardando sua aprovação/i);
    expect(card.getByRole("status")).toHaveTextContent("push, deploy");
    const dispatch = card.getByRole("button", { name: "Despachar" });
    expect(dispatch).toBeDisabled();

    fireEvent.click(dispatch);
    expect(api.dispatchSessionTask).not.toHaveBeenCalled();
  });

  it("despacha tarefa pronta e informa que nada foi executado", async () => {
    api.dispatchSessionTask.mockResolvedValue({
      task_id: "t-ready",
      session_id: SESSION_ID,
      orchestrator_model: "claude-opus-5-5",
      executor_model: "claude-sonnet-5-5",
      objective: "Escrever testes da agenda",
      approval: "not_required",
      forbidden_actions: ["push", "merge", "deploy", "delete"],
      executes_automatically: false,
      packet_hash: "abcdef0123456789",
    });
    renderPage();

    const card = await taskCard("Escrever testes da agenda");
    fireEvent.click(card.getByRole("button", { name: "Despachar" }));

    await waitFor(() => expect(api.dispatchSessionTask).toHaveBeenCalledWith("t-ready"));
    expect(await card.findByText(/nada foi executado automaticamente/i)).toBeInTheDocument();
  });

  it("conclui tarefa em andamento com o resultado escolhido", async () => {
    api.completeSessionTask.mockResolvedValue({ ...RUNNING, status: "done" });
    renderPage();

    const card = await taskCard("Refatorar o serviço");
    fireEvent.click(card.getByRole("button", { name: "Concluir" }));

    await waitFor(() => expect(api.completeSessionTask).toHaveBeenCalledWith("t-run", "done"));
  });

  it("mostra o erro do backend quando a ação falha", async () => {
    api.decideSessionTask.mockRejectedValue(new Error("Tarefa não está pendente de aprovação."));
    renderPage();

    const card = await taskCard("Publicar a versão nova");
    fireEvent.click(card.getByRole("button", { name: "Aprovar tarefa" }));
    fireEvent.change(card.getByLabelText("Motivo da aprovação"), { target: { value: "ok" } });
    fireEvent.click(card.getByRole("button", { name: "Confirmar aprovação" }));

    expect(await card.findByRole("alert")).toHaveTextContent("Tarefa não está pendente");
  });

  it("retoma a sessão pedindo sugestão ao Opus só quando o checkbox está marcado", async () => {
    const resume: AuroraSessionResume = {
      session: session(),
      active_context: [],
      tasks_by_status: { pending_approval: [PENDING] },
      decisions: [],
      recent_handoffs: [],
      artifacts: [],
      suggestion: {
        requested: true,
        model: "claude-opus-5-5",
        text: "Aprove a tarefa pendente.",
        error: null,
      },
    };
    api.resumeSession.mockResolvedValue(resume);
    renderPage();

    await screen.findByText("Entregar até sexta");
    fireEvent.click(screen.getByRole("button", { name: "Retomar sessão" }));
    await waitFor(() => expect(api.resumeSession).toHaveBeenLastCalledWith(SESSION_ID, false));

    fireEvent.click(screen.getByRole("checkbox", { name: "Pedir sugestão ao Opus" }));
    fireEvent.click(screen.getByRole("button", { name: "Retomar sessão" }));
    await waitFor(() => expect(api.resumeSession).toHaveBeenLastCalledWith(SESSION_ID, true));
    expect(await screen.findByText("Aprove a tarefa pendente.")).toBeInTheDocument();
  });

  it("cria uma sessão pelo título", async () => {
    api.createSession.mockResolvedValue(session({ id: "s2", title: "Nova frente" }));
    renderPage();

    await screen.findByText("Entregar até sexta");
    fireEvent.change(screen.getByRole("textbox", { name: "Título da sessão" }), {
      target: { value: "  Nova frente  " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Criar sessão" }));

    await waitFor(() => expect(api.createSession).toHaveBeenCalledWith({ title: "Nova frente" }));
  });

  it("adiciona contexto com tipo e conteúdo", async () => {
    api.addSessionContext.mockResolvedValue({});
    renderPage();

    await screen.findByText("Entregar até sexta");
    fireEvent.change(screen.getByLabelText("Tipo de contexto"), {
      target: { value: "constraint" },
    });
    fireEvent.change(screen.getByLabelText("Conteúdo do contexto"), {
      target: { value: "Sem mudar o schema" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Adicionar contexto" }));

    await waitFor(() =>
      expect(api.addSessionContext).toHaveBeenCalledWith(SESSION_ID, {
        kind: "constraint",
        content: "Sem mudar o schema",
      })
    );
  });

  it("adiciona tarefa com critérios por linha e ações sensíveis", async () => {
    api.addSessionTask.mockResolvedValue({});
    renderPage();

    await screen.findByText("Entregar até sexta");
    fireEvent.change(screen.getByLabelText("Objetivo da tarefa"), {
      target: { value: "Rodar lint" },
    });
    fireEvent.change(screen.getByLabelText("Critérios de aceite (um por linha)"), {
      target: { value: "Sem erros\n\nSem avisos " },
    });
    fireEvent.click(screen.getByRole("checkbox", { name: "push" }));
    fireEvent.click(screen.getByRole("button", { name: "Adicionar tarefa" }));

    await waitFor(() =>
      expect(api.addSessionTask).toHaveBeenCalledWith(SESSION_ID, {
        objective: "Rodar lint",
        acceptance_criteria: ["Sem erros", "Sem avisos"],
        risk: "medium",
        sensitive_actions: ["push"],
      })
    );
  });

  it("registra decisão", async () => {
    api.addSessionDecision.mockResolvedValue({});
    renderPage();

    await screen.findByText("Entregar até sexta");
    fireEvent.change(screen.getByLabelText("Título da decisão"), {
      target: { value: "Usar Redis" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Registrar decisão" }));

    await waitFor(() =>
      expect(api.addSessionDecision).toHaveBeenCalledWith(SESSION_ID, {
        title: "Usar Redis",
        rationale: "",
      })
    );
  });

  it("mostra estado vazio sem sessões", async () => {
    api.listSessions.mockResolvedValue([]);
    renderPage();

    expect(await screen.findByText(/nenhuma sessão ainda/i)).toBeInTheDocument();
    expect(api.getSession).not.toHaveBeenCalled();
  });

  it("mostra erro ao falhar a listagem", async () => {
    api.listSessions.mockRejectedValue(new Error("Erro 500"));
    renderPage();

    expect(await screen.findByRole("alert")).toHaveTextContent("Erro 500");
  });
});
