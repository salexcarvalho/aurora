import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type {
  AuroraExecuteApproval,
  AuroraSessionDetail,
  AuroraSessionRun,
  AuroraSessionTask,
} from "../types/aurora";
import { SessoesPage } from "./Sessoes";

const api = vi.hoisted(() => ({
  listSessions: vi.fn(),
  getSession: vi.fn(),
  listSessionEvents: vi.fn(),
  decideSessionTask: vi.fn(),
  dispatchSessionTask: vi.fn(),
  completeSessionTask: vi.fn(),
  approveSessionTaskExecution: vi.fn(),
  executeSessionTask: vi.fn(),
  addSessionHandoff: vi.fn(),
  addSessionArtifact: vi.fn(),
  deactivateSessionContext: vi.fn(),
}));
const auth = vi.hoisted(() => ({ canManage: true }));

vi.mock("../lib/auroraApi", () => ({ auroraApi: api }));
vi.mock("../lib/auth", () => ({
  useAuth: () => ({ hasPermission: () => auth.canManage }),
}));

const STAMP = "2026-11-14T12:00:00Z";
const SID = "s1";
const RUNNING_TITLE = "Refatorar o serviço";
const READY_TITLE = "Escrever testes";
const PENDING_TITLE = "Publicar a versão";
const TOKEN = "tok-super-secreto";

function task(overrides: Partial<AuroraSessionTask>): AuroraSessionTask {
  return {
    id: "t",
    session_id: SID,
    objective: "x",
    minimal_context: "",
    limits: [],
    acceptance_criteria: ["ok"],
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

const TASKS = [
  task({
    id: "t-pend",
    objective: PENDING_TITLE,
    status: "pending_approval",
    sensitive_actions: ["push"],
  }),
  task({ id: "t-ready", objective: READY_TITLE, status: "ready" }),
  task({ id: "t-run", objective: RUNNING_TITLE, status: "in_progress" }),
];

function run(overrides: Partial<AuroraSessionRun> = {}): AuroraSessionRun {
  return {
    id: "r1",
    session_task_id: "t-run",
    state: "running",
    branch: "aurora/session-refatorar",
    worktree_path: null,
    pr_url: null,
    created_at: STAMP,
    finished_at: null,
    ...overrides,
  };
}

function detail(runs: AuroraSessionRun[] = []): AuroraSessionDetail {
  return {
    id: SID,
    title: "Sessão de teste",
    project_id: "p1",
    orchestrator_model: "claude-opus-5-5",
    status: "active",
    owner_user_id: "u1",
    created_at: STAMP,
    updated_at: STAMP,
    context: [
      { id: "c1", kind: "goal", content: "Entregar até sexta", active: true, created_at: STAMP },
    ],
    decisions: [],
    tasks: TASKS,
    handoffs: [],
    artifacts: [],
    runs,
  };
}

function approval(expiresInMs = 30 * 60 * 1000): AuroraExecuteApproval {
  return {
    task_id: "t-run",
    packet_hash: "abcdef0123456789abcdef",
    approval_token: TOKEN,
    header: "X-Aurora-Approval",
    expires_at: new Date(Date.now() + expiresInMs).toISOString(),
  };
}

function failure(status: number, code: string | null, message: string) {
  return Object.assign(new Error(message), { status, code });
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <SessoesPage />
    </QueryClientProvider>
  );
}

async function card(objective: string) {
  return within(await screen.findByRole("listitem", { name: `Tarefa: ${objective}` }));
}

function button(scope: ReturnType<typeof within>, name: string) {
  return scope.getByRole("button", { name });
}

async function approveExecution(scope: ReturnType<typeof within>) {
  fireEvent.click(button(scope, "Aprovar execução"));
  fireEvent.click(button(scope, "Confirmar aprovação da execução"));
  await waitFor(() => expect(button(scope, "Executar")).toBeEnabled());
}

beforeEach(() => {
  for (const fn of Object.values(api)) fn.mockReset();
  auth.canManage = true;
  api.listSessions.mockResolvedValue([{ ...detail(), context: undefined }]);
  api.getSession.mockResolvedValue(detail());
});

describe("Aprovar execução e Executar", () => {
  it("tarefa só pronta (não despachada): aprovar e executar ficam desabilitados com a razão", async () => {
    renderPage();
    const ready = await card(READY_TITLE);

    expect(button(ready, "Aprovar execução")).toBeDisabled();
    expect(button(ready, "Executar")).toBeDisabled();
    expect(ready.getByText(/despache a tarefa antes/i)).toBeInTheDocument();
  });

  it("tarefa pendente de aprovação não oferece execução", async () => {
    renderPage();
    const pending = await card(PENDING_TITLE);

    expect(pending.queryByRole("button", { name: "Executar" })).not.toBeInTheDocument();
    expect(pending.queryByRole("button", { name: "Aprovar execução" })).not.toBeInTheDocument();
  });

  it("em andamento: Executar começa desabilitado e a aprovação exige confirmação explícita", async () => {
    api.approveSessionTaskExecution.mockResolvedValue(approval());
    renderPage();
    const running = await card(RUNNING_TITLE);

    expect(button(running, "Executar")).toBeDisabled();
    fireEvent.click(button(running, "Aprovar execução"));
    expect(api.approveSessionTaskExecution).not.toHaveBeenCalled();
    expect(running.getByRole("group", { name: /confirmar aprovação da execução/i })).toHaveFocus();

    fireEvent.click(button(running, "Cancelar"));
    expect(api.approveSessionTaskExecution).not.toHaveBeenCalled();
    expect(button(running, "Executar")).toBeDisabled();
  });

  it("aprovada a execução, Executar chama a API com o token e nada é exibido em tela", async () => {
    api.approveSessionTaskExecution.mockResolvedValue(approval());
    api.executeSessionTask.mockResolvedValue({
      task: TASKS[2],
      run: run({ state: "dispatched" }),
    });
    renderPage();
    const running = await card(RUNNING_TITLE);

    await approveExecution(running);
    expect(api.approveSessionTaskExecution).toHaveBeenCalledWith("t-run");
    expect(api.executeSessionTask).not.toHaveBeenCalled();
    expect(running.getByText(/nada roda até você clicar em executar/i)).toBeInTheDocument();
    expect(screen.queryByText(TOKEN)).not.toBeInTheDocument();

    fireEvent.click(button(running, "Executar"));

    await waitFor(() => expect(api.executeSessionTask).toHaveBeenCalledWith("t-run", TOKEN));
    expect(await running.findByText(/execução no orca/i)).toHaveTextContent("dispatched");
    expect(running.queryByRole("button", { name: "Executar" })).not.toBeInTheDocument();
  });

  it("erro 403 de execução desligada é explicado e exige nova aprovação", async () => {
    api.approveSessionTaskExecution.mockResolvedValue(approval());
    api.executeSessionTask.mockRejectedValue(failure(403, "execution_disabled", "desligada"));
    renderPage();
    const running = await card(RUNNING_TITLE);

    await approveExecution(running);
    fireEvent.click(button(running, "Executar"));

    expect(await running.findByRole("alert")).toHaveTextContent(/execução está desligada/i);
    await waitFor(() => expect(button(running, "Executar")).toBeDisabled());
  });

  it("erro 403 genérico mostra o prefixo de recusa", async () => {
    api.approveSessionTaskExecution.mockResolvedValue(approval());
    api.executeSessionTask.mockRejectedValue(
      failure(403, "approval_expired", "Aprovação expirada.")
    );
    renderPage();
    const running = await card(RUNNING_TITLE);

    await approveExecution(running);
    fireEvent.click(button(running, "Executar"));

    expect(await running.findByRole("alert")).toHaveTextContent(
      "Ação recusada (403): Aprovação expirada."
    );
  });

  it("erro 409 na aprovação mostra o conflito e mantém Executar desabilitado", async () => {
    api.approveSessionTaskExecution.mockRejectedValue(
      failure(409, "already_executed", "A tarefa já tem um run ativo ou concluído.")
    );
    renderPage();
    const running = await card(RUNNING_TITLE);

    fireEvent.click(button(running, "Aprovar execução"));
    fireEvent.click(button(running, "Confirmar aprovação da execução"));

    expect(await running.findByRole("alert")).toHaveTextContent(/já tem uma execução ativa/i);
    expect(button(running, "Executar")).toBeDisabled();
    expect(api.executeSessionTask).not.toHaveBeenCalled();
  });

  it("409 sem código usa o prefixo de conflito de estado", async () => {
    api.approveSessionTaskExecution.mockRejectedValue(failure(409, null, "Sessão encerrada."));
    renderPage();
    const running = await card(RUNNING_TITLE);

    fireEvent.click(button(running, "Aprovar execução"));
    fireEvent.click(button(running, "Confirmar aprovação da execução"));

    expect(await running.findByRole("alert")).toHaveTextContent(
      "Conflito de estado (409): Sessão encerrada."
    );
  });

  it("aprovação já expirada não habilita Executar", async () => {
    api.approveSessionTaskExecution.mockResolvedValue(approval(-1000));
    renderPage();
    const running = await card(RUNNING_TITLE);

    fireEvent.click(button(running, "Aprovar execução"));
    fireEvent.click(button(running, "Confirmar aprovação da execução"));
    await waitFor(() => expect(api.approveSessionTaskExecution).toHaveBeenCalled());

    expect(button(running, "Executar")).toBeDisabled();
  });

  it("run ativo vindo da API substitui os botões pelo estado da execução", async () => {
    api.getSession.mockResolvedValue(detail([run()]));
    renderPage();
    const running = await card(RUNNING_TITLE);

    expect(running.getByRole("status", { name: "" })).toHaveTextContent("running");
    expect(running.queryByRole("button", { name: "Executar" })).not.toBeInTheDocument();
    expect(running.queryByRole("button", { name: "Aprovar execução" })).not.toBeInTheDocument();
  });

  it("run em erro permite aprovar e executar de novo", async () => {
    api.getSession.mockResolvedValue(detail([run({ state: "error" })]));
    renderPage();
    const running = await card(RUNNING_TITLE);

    expect(button(running, "Aprovar execução")).toBeEnabled();
  });
});

describe("Aprovar tarefa com motivo", () => {
  it("cancelar a confirmação não chama a API", async () => {
    renderPage();
    const pending = await card(PENDING_TITLE);

    fireEvent.click(button(pending, "Aprovar tarefa"));
    fireEvent.click(button(pending, "Cancelar"));

    expect(api.decideSessionTask).not.toHaveBeenCalled();
    expect(button(pending, "Aprovar tarefa")).toBeInTheDocument();
  });

  it("motivo vazio é recusado com mensagem e sem chamada", async () => {
    renderPage();
    const pending = await card(PENDING_TITLE);

    fireEvent.click(button(pending, "Aprovar tarefa"));
    fireEvent.click(button(pending, "Confirmar aprovação"));

    expect(pending.getByLabelText("Motivo da aprovação")).toHaveAttribute("aria-invalid", "true");
    expect(pending.getByText(/motivo da aprovação: informe um valor/i)).toBeInTheDocument();
    expect(api.decideSessionTask).not.toHaveBeenCalled();
  });
});

describe("Formulário de handoff", () => {
  async function openHandoff() {
    renderPage();
    const running = await card(RUNNING_TITLE);
    fireEvent.click(button(running, "Registrar handoff"));
    return running;
  }

  it("só aparece para tarefa em andamento", async () => {
    renderPage();
    const ready = await card(READY_TITLE);
    expect(ready.queryByRole("button", { name: "Registrar handoff" })).not.toBeInTheDocument();
  });

  it("valida os campos obrigatórios e não envia", async () => {
    const running = await openHandoff();

    fireEvent.change(running.getByLabelText("De (papel)"), { target: { value: " " } });
    fireEvent.click(button(running, "Registrar handoff"));

    expect(running.getByRole("alert")).toHaveTextContent("Corrija 2 campo(s)");
    expect(running.getByLabelText("De (papel)")).toHaveAttribute("aria-invalid", "true");
    expect(running.getByText(/resumo: informe um valor/i)).toBeInTheDocument();
    expect(api.addSessionHandoff).not.toHaveBeenCalled();
  });

  it("respeita os limites do schema (papel 60, passos 30)", async () => {
    const running = await openHandoff();

    fireEvent.change(running.getByLabelText("Para (papel)"), { target: { value: "x".repeat(61) } });
    fireEvent.change(running.getByLabelText("Resumo do handoff"), { target: { value: "ok" } });
    fireEvent.change(running.getByLabelText("Próximos passos (um por linha)"), {
      target: { value: Array.from({ length: 31 }, (_, i) => `passo ${i}`).join("\n") },
    });
    fireEvent.click(button(running, "Registrar handoff"));

    expect(running.getByText(/para: no máximo 60 caracteres/i)).toBeInTheDocument();
    expect(running.getByText(/próximos passos: no máximo 30 itens/i)).toBeInTheDocument();
    expect(api.addSessionHandoff).not.toHaveBeenCalled();
  });

  it("envia o handoff limpo para a tarefa certa e fecha o formulário", async () => {
    api.addSessionHandoff.mockResolvedValue({});
    const running = await openHandoff();

    fireEvent.change(running.getByLabelText("Resumo do handoff"), {
      target: { value: "  Serviço refatorado  " },
    });
    fireEvent.change(running.getByLabelText("Próximos passos (um por linha)"), {
      target: { value: "Revisar diff\n\n  Abrir PR  " },
    });
    fireEvent.click(button(running, "Registrar handoff"));

    await waitFor(() =>
      expect(api.addSessionHandoff).toHaveBeenCalledWith("t-run", {
        from_role: "executor",
        to_role: "orchestrator",
        summary: "Serviço refatorado",
        next_steps: ["Revisar diff", "Abrir PR"],
      })
    );
    await waitFor(() =>
      expect(running.queryByLabelText("Resumo do handoff")).not.toBeInTheDocument()
    );
  });

  it("mostra o erro 409 do backend sem fechar o formulário", async () => {
    api.addSessionHandoff.mockRejectedValue(
      failure(409, null, "Handoff exige tarefa 'in_progress'.")
    );
    const running = await openHandoff();

    fireEvent.change(running.getByLabelText("Resumo do handoff"), { target: { value: "feito" } });
    fireEvent.click(button(running, "Registrar handoff"));

    expect(await running.findByRole("alert")).toHaveTextContent("Conflito de estado (409)");
    expect(running.getByLabelText("Resumo do handoff")).toBeInTheDocument();
  });
});

describe("Formulário de artefato", () => {
  it("valida rótulo e endereço antes de enviar", async () => {
    renderPage();
    await screen.findByText("Entregar até sexta");

    const form = within(screen.getByRole("form", { name: "Registrar artefato" }));
    fireEvent.change(form.getByLabelText("Rótulo do artefato"), {
      target: { value: "x".repeat(201) },
    });
    fireEvent.click(form.getByRole("button", { name: "Registrar artefato" }));

    expect(form.getByText(/rótulo: no máximo 200 caracteres/i)).toBeInTheDocument();
    expect(form.getByText(/endereço: informe um valor/i)).toBeInTheDocument();
    expect(api.addSessionArtifact).not.toHaveBeenCalled();
  });

  it("envia o artefato com tipo, tarefa opcional e textos aparados", async () => {
    api.addSessionArtifact.mockResolvedValue({});
    renderPage();
    await screen.findByText("Entregar até sexta");

    const form = within(screen.getByRole("form", { name: "Registrar artefato" }));
    fireEvent.change(form.getByLabelText("Tipo de artefato"), { target: { value: "pr_draft" } });
    fireEvent.change(form.getByLabelText("Rótulo do artefato"), {
      target: { value: " PR rascunho " },
    });
    fireEvent.change(form.getByLabelText(/endereço do artefato/i), {
      target: { value: " https://example.com/pr/1 " },
    });
    fireEvent.change(form.getByLabelText("Tarefa do artefato"), { target: { value: "t-run" } });
    fireEvent.click(form.getByRole("button", { name: "Registrar artefato" }));

    await waitFor(() =>
      expect(api.addSessionArtifact).toHaveBeenCalledWith(SID, {
        task_id: "t-run",
        kind: "pr_draft",
        label: "PR rascunho",
        uri: "https://example.com/pr/1",
      })
    );
    await waitFor(() => expect(form.getByLabelText("Rótulo do artefato")).toHaveValue(""));
  });

  it("sem tarefa escolhida envia task_id nulo", async () => {
    api.addSessionArtifact.mockResolvedValue({});
    renderPage();
    await screen.findByText("Entregar até sexta");

    const form = within(screen.getByRole("form", { name: "Registrar artefato" }));
    fireEvent.change(form.getByLabelText("Rótulo do artefato"), { target: { value: "Relatório" } });
    fireEvent.change(form.getByLabelText(/endereço do artefato/i), {
      target: { value: "docs/r.md" },
    });
    fireEvent.click(form.getByRole("button", { name: "Registrar artefato" }));

    await waitFor(() =>
      expect(api.addSessionArtifact).toHaveBeenCalledWith(SID, {
        task_id: null,
        kind: "link",
        label: "Relatório",
        uri: "docs/r.md",
      })
    );
  });
});

describe("Desativar contexto", () => {
  it("pede confirmação e chama o endpoint com sessão e item", async () => {
    api.deactivateSessionContext.mockResolvedValue({});
    renderPage();
    await screen.findByText("Entregar até sexta");

    fireEvent.click(
      screen.getByRole("button", { name: /desativar contexto: entregar até sexta/i })
    );
    expect(api.deactivateSessionContext).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Confirmar desativação" }));

    await waitFor(() => expect(api.deactivateSessionContext).toHaveBeenCalledWith(SID, "c1"));
    await waitFor(() => expect(api.getSession).toHaveBeenCalledTimes(2));
  });

  it("cancelar não desativa nada", async () => {
    renderPage();
    await screen.findByText("Entregar até sexta");

    fireEvent.click(screen.getByRole("button", { name: /desativar contexto/i }));
    fireEvent.keyDown(screen.getByRole("group", { name: /confirmar desativação/i }), {
      key: "Escape",
    });

    expect(api.deactivateSessionContext).not.toHaveBeenCalled();
    expect(screen.queryByRole("group", { name: /confirmar desativação/i })).not.toBeInTheDocument();
  });

  it("mostra a falha do backend", async () => {
    api.deactivateSessionContext.mockRejectedValue(failure(409, null, "Sessão encerrada."));
    renderPage();
    await screen.findByText("Entregar até sexta");

    fireEvent.click(screen.getByRole("button", { name: /desativar contexto/i }));
    fireEvent.click(screen.getByRole("button", { name: "Confirmar desativação" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Conflito de estado (409)");
  });
});

describe("Sem squads.manage", () => {
  beforeEach(() => {
    auth.canManage = false;
  });

  it("esconde ações e formulários e avisa que é somente leitura", async () => {
    renderPage();
    const running = await card(RUNNING_TITLE);

    expect(running.getByText(/somente leitura/i)).toBeInTheDocument();
    for (const name of ["Executar", "Aprovar execução", "Registrar handoff", "Concluir"]) {
      expect(running.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    expect(screen.queryByRole("button", { name: /desativar contexto/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Registrar artefato" })).not.toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Adicionar tarefa" })).not.toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Nova sessão" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retomar sessão" })).toBeDisabled();
  });
});
