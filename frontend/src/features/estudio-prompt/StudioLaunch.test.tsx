import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuroraApiError } from "../../lib/auroraApi";
import type {
  StudioLaunchOptions,
  StudioLaunchPreview,
  StudioLaunchProject,
} from "../../types/estudio";
import { StudioLaunch } from "./StudioLaunch";

const mocks = vi.hoisted(() => ({
  launchOptions: vi.fn(),
  launchPreview: vi.fn(),
  launchOrca: vi.fn(),
  launchVscode: vi.fn(),
  approveSessionTaskExecution: vi.fn(),
  executeSessionTask: vi.fn(),
  getSession: vi.fn(),
}));

vi.mock("../../lib/auroraStudioApi", async () => {
  const actual = await vi.importActual<typeof import("../../lib/auroraStudioApi")>(
    "../../lib/auroraStudioApi"
  );
  return {
    ...actual,
    auroraStudioApi: {
      launchOptions: mocks.launchOptions,
      launchPreview: mocks.launchPreview,
      launchOrca: mocks.launchOrca,
      launchVscode: mocks.launchVscode,
    },
  };
});

vi.mock("../../lib/auroraApi", async () => {
  const actual = await vi.importActual<typeof import("../../lib/auroraApi")>("../../lib/auroraApi");
  return {
    ...actual,
    auroraApi: {
      approveSessionTaskExecution: mocks.approveSessionTaskExecution,
      executeSessionTask: mocks.executeSessionTask,
      getSession: mocks.getSession,
    },
  };
});

const BUSSOLA: StudioLaunchProject = {
  id: "bussola",
  name: "Bússola",
  group: "pessoal",
  restricted: false,
  default_ide: "orca",
  orca_available: true,
  orca_reason: null,
};
const CORP: StudioLaunchProject = {
  id: "corp",
  name: "Produto Corp",
  group: "corp",
  restricted: true,
  default_ide: "vscode",
  orca_available: false,
  orca_reason: "projeto restrito (R3)",
};

function options(overrides: Partial<StudioLaunchOptions> = {}): StudioLaunchOptions {
  return {
    project: null,
    suggested_projects: [BUSSOLA],
    projects: [BUSSOLA, CORP],
    default_ide: null,
    ides: {
      orca: { available: true },
      vscode: { available: true },
    },
    requires_us_id: false,
    us_candidates: [],
    execution_enabled: true,
    use_speckit: false,
    approved_corp: true,
    prompt_hash: "hash-aprovado",
    ...overrides,
  };
}

const PREVIEW: StudioLaunchPreview = {
  launch_hash: "abcdef0123456789abcdef0123456789",
  preview: {
    summary: "Criar uma worktree nova de Bússola (base main) no Orca.",
    project: BUSSOLA,
    ide: "orca",
    base_branch: "main",
    branch_pattern: "aurora/session-<resumo>-<id>",
    executor_model: "claude-sonnet-5-5",
    prompt_hash: "hash-aprovado-longo",
    prompt_len: 321,
    acceptance_criteria: ["403 sem permissão", "pytest passa"],
    prohibitions: ["Sem push, PR, merge, deploy ou exclusão."],
    use_speckit: false,
    warnings: [],
    execution_enabled: true,
    command: null,
  },
};

const onAdapt = vi.fn();

function renderLaunch(adaptDisabled = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <StudioLaunch
        sessionId="s1"
        promptHash="hash-aprovado"
        onAdapt={onAdapt}
        adaptDisabled={adaptDisabled}
      />
    </QueryClientProvider>
  );
}

async function ready() {
  renderLaunch();
  return screen.findByLabelText("Projeto");
}

async function previewAndConfirm() {
  await ready();
  fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));
  fireEvent.click(await screen.findByRole("button", { name: "Aprovar e executar" }));
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.launchOptions.mockResolvedValue(options());
  mocks.launchPreview.mockResolvedValue(PREVIEW);
  mocks.launchOrca.mockResolvedValue({
    task_id: "t1",
    packet_hash: "p".repeat(64),
    project_id: "bussola",
    branch: "aurora/session-x-1234",
    reused: false,
  });
  mocks.approveSessionTaskExecution.mockResolvedValue({
    task_id: "t1",
    packet_hash: "p".repeat(64),
    approval_token: "token-uso-unico",
    header: "X-Aurora-Approval",
    expires_at: "2099-01-01T00:00:00Z",
  });
  mocks.executeSessionTask.mockResolvedValue({ task: {}, run: { id: "r1" } });
  mocks.getSession.mockResolvedValue({ runs: [] });
});

describe("Estúdio de Prompt — lançamento (opções)", () => {
  it("pré-seleciona o projeto sugerido e a IDE padrão; o VS Code está disponível", async () => {
    const select = await ready();
    expect(select).toHaveValue("bussola");
    expect(screen.getByRole("radio", { name: /Orca/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /Orca/ })).toBeEnabled();
    expect(screen.getByRole("radio", { name: /VS Code/ })).toBeEnabled();
    expect(screen.queryByRole("textbox", { name: /ID da User Story/ })).toBeNull();
    expect(screen.getByRole("checkbox", { name: /worktree nova/ })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: /Usar Spec Kit/ })).not.toBeChecked();
    expect(mocks.launchOrca).not.toHaveBeenCalled();
  });

  it("projeto Corp: Orca desabilitado (R3), VS Code padrão, Spec Kit oculto e pede o ID da US", async () => {
    await ready();
    fireEvent.change(screen.getByLabelText("Projeto"), { target: { value: "corp" } });
    expect(screen.getByRole("radio", { name: /Orca/ })).toBeDisabled();
    expect(screen.getByText(/projeto restrito \(R3\)/)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /VS Code/ })).toBeChecked();
    expect(screen.queryByRole("checkbox", { name: /Usar Spec Kit/ })).toBeNull();
    expect(screen.getByRole("checkbox", { name: /\.code-workspace/ })).toBeChecked();
    expect(screen.getByRole("textbox", { name: /ID da User Story/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ver prévia" })).toBeDisabled();
    expect(screen.getByText(/Informe o ID da US do Azure DevOps/)).toBeInTheDocument();
  });

  it("avisa quando as opções não carregam", async () => {
    mocks.launchOptions.mockRejectedValue(new AuroraApiError("x", 500));
    renderLaunch();
    expect(await screen.findByText(/Não consegui carregar as opções/)).toBeInTheDocument();
  });
});

describe("Estúdio de Prompt — lançamento (prévia e execução)", () => {
  it("a prévia não executa nada e mostra critérios, proibições, modelo e hash do lançamento", async () => {
    await ready();
    fireEvent.click(screen.getByRole("checkbox", { name: /Usar Spec Kit/ }));
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));

    const panel = await screen.findByRole("region", { name: "Prévia do lançamento" });
    expect(mocks.launchPreview).toHaveBeenCalledWith("s1", {
      project_id: "bussola",
      ide: "orca",
      new_worktree: true,
      use_speckit: true,
    });
    expect(within(panel).getByText("403 sem permissão")).toBeInTheDocument();
    expect(within(panel).getByText(/Sem push/)).toBeInTheDocument();
    expect(within(panel).getByText("claude-sonnet-5-5")).toBeInTheDocument();
    expect(within(panel).getByText(/hash abcdef012345/)).toBeInTheDocument();
    expect(mocks.launchOrca).not.toHaveBeenCalled();
    expect(mocks.executeSessionTask).not.toHaveBeenCalled();
  });

  it("trocar a escolha invalida a prévia e exige gerar de novo", async () => {
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));
    await screen.findByRole("button", { name: "Aprovar e executar" });
    fireEvent.click(screen.getByRole("checkbox", { name: /Usar Spec Kit/ }));
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Aprovar e executar" })).toBeNull()
    );
    expect(screen.getByRole("button", { name: "Ver prévia" })).toBeEnabled();
  });

  it("um clique encadeia tarefa, aprovação de uso único e execução, nessa ordem, e acompanha o run", async () => {
    mocks.getSession.mockResolvedValue({
      runs: [
        {
          id: "r1",
          session_task_id: "t1",
          state: "running",
          branch: "aurora/session-x-1234",
        },
      ],
    });
    await previewAndConfirm();

    expect(await screen.findByText(/Execução no Orca: em execução/)).toBeInTheDocument();
    expect(mocks.launchOrca).toHaveBeenCalledWith("s1", PREVIEW.launch_hash);
    expect(mocks.approveSessionTaskExecution).toHaveBeenCalledWith("t1");
    expect(mocks.executeSessionTask).toHaveBeenCalledWith("t1", "token-uso-unico");
    const order = [
      mocks.launchOrca.mock.invocationCallOrder[0],
      mocks.approveSessionTaskExecution.mock.invocationCallOrder[0],
      mocks.executeSessionTask.mock.invocationCallOrder[0],
    ];
    expect(order).toEqual([...order].sort((a, b) => a - b));
    expect(screen.getByRole("link", { name: "Sessões" })).toHaveAttribute("href", "/sessoes");
    expect(screen.queryByRole("button", { name: "Aprovar e executar" })).toBeNull();
    expect(screen.queryByText(/token-uso-unico/)).toBeNull();
  });

  it("falha na aprovação para antes de executar, diz a etapa e permite tentar de novo", async () => {
    mocks.approveSessionTaskExecution.mockRejectedValueOnce(
      new AuroraApiError("fora", 403, "execution_disabled")
    );
    await previewAndConfirm();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Emitir a aprovação de uso único");
    expect(alert).toHaveTextContent(/execução está desligada/);
    expect(mocks.executeSessionTask).not.toHaveBeenCalled();

    fireEvent.click(await screen.findByRole("button", { name: "Aprovar e executar" }));
    expect(await screen.findByText(/Execução no Orca/)).toBeInTheDocument();
    expect(mocks.launchOrca).toHaveBeenCalledTimes(2);
    expect(mocks.executeSessionTask).toHaveBeenCalledTimes(1);
  });

  it("execução desligada no backend: alerta e sem botão habilitado", async () => {
    mocks.launchPreview.mockResolvedValue({
      ...PREVIEW,
      preview: { ...PREVIEW.preview, execution_enabled: false },
    });
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));
    expect(await screen.findByText(/execução está desligada neste ambiente/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Aprovar e executar" })).toBeDisabled();
  });

  it("erro de prévia vira mensagem acionável (sem critério de aceite)", async () => {
    mocks.launchPreview.mockRejectedValue(new AuroraApiError("x", 422, "no_acceptance_criteria"));
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/critério de aceite/);
  });

  it("mostra o aviso de Spec Kit citado sem a opção marcada", async () => {
    mocks.launchPreview.mockResolvedValue({
      ...PREVIEW,
      preview: { ...PREVIEW.preview, warnings: ["O prompt aprovado cita etapas Spec Kit."] },
    });
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));
    expect(await screen.findByText(/cita etapas Spec Kit/)).toBeInTheDocument();
  });
});

const VSCODE_PREVIEW: StudioLaunchPreview = {
  launch_hash: "0123456789abcdef0123456789abcdef",
  preview: {
    ...PREVIEW.preview,
    summary: "Abrir Produto Corp no VS Code e deixar 400 caracteres no campo do Claude Code.",
    project: CORP,
    ide: "vscode",
    base_branch: "",
    branch_pattern: "",
    executor_model: "",
    acceptance_criteria: [],
    prohibitions: ["A Aurora só abre o projeto e deixa a mensagem no campo do Claude Code."],
    command: "/corp-work-item 2048",
    use_workspace: true,
    us_id: 2048,
  },
};

const VSCODE_RESULT = {
  status: "ok",
  launcher: "code-cli",
  project_id: "corp",
  target: "workspace",
  workspace: "produto.code-workspace",
  reused: false,
};

async function pickCorp(usId = "2048") {
  await ready();
  fireEvent.change(screen.getByLabelText("Projeto"), { target: { value: "corp" } });
  fireEvent.change(screen.getByRole("textbox", { name: /ID da User Story/ }), {
    target: { value: usId },
  });
}

describe("Estúdio de Prompt — lançamento no VS Code (fase 4)", () => {
  beforeEach(() => {
    mocks.launchVscode.mockResolvedValue(VSCODE_RESULT);
    mocks.launchPreview.mockResolvedValue(VSCODE_PREVIEW);
  });

  it("Corp: pede o ID, mostra o comando na prévia e confirma em UM clique sem tocar no fluxo do Orca", async () => {
    await pickCorp();
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));

    const panel = await screen.findByRole("region", { name: "Prévia do lançamento" });
    expect(mocks.launchPreview).toHaveBeenCalledWith("s1", {
      project_id: "corp",
      ide: "vscode",
      new_worktree: false,
      use_speckit: false,
      use_workspace: true,
      us_id: 2048,
    });
    expect(within(panel).getByText("/corp-work-item 2048")).toBeInTheDocument();
    expect(within(panel).queryByText("Base")).toBeNull();
    expect(within(panel).queryByText("Critérios de aceite")).toBeNull();
    expect(mocks.launchVscode).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Aprovar e executar" }));
    expect(await screen.findByText(/VS Code aberto/)).toBeInTheDocument();
    expect(mocks.launchVscode).toHaveBeenCalledWith("s1", VSCODE_PREVIEW.launch_hash);
    expect(screen.getByText(/workspace produto\.code-workspace/)).toBeInTheDocument();
    expect(screen.getByText(/sem ter sido enviado/)).toBeInTheDocument();
    expect(mocks.launchOrca).not.toHaveBeenCalled();
    expect(mocks.approveSessionTaskExecution).not.toHaveBeenCalled();
    expect(mocks.executeSessionTask).not.toHaveBeenCalled();
    expect(mocks.getSession).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Aprovar e executar" })).toBeNull();
  });

  it("ID inválido bloqueia a prévia; 'Informar depois' libera sem ID", async () => {
    await pickCorp("abc");
    expect(screen.getByText(/ID da US inválido/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ver prévia" })).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: /Informar depois/ }));
    expect(screen.getByRole("textbox", { name: /ID da User Story/ })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));
    await screen.findByRole("region", { name: "Prévia do lançamento" });
    expect(mocks.launchPreview).toHaveBeenCalledWith(
      "s1",
      expect.objectContaining({ ide: "vscode", us_id: null })
    );
  });

  it("os chips das atividades da sprint preenchem o ID", async () => {
    mocks.launchOptions.mockResolvedValue(
      options({
        us_candidates: [
          { id: 4096, title: "Filtro por período", type: "User Story", state: "Active" },
        ],
      })
    );
    await ready();
    fireEvent.change(screen.getByLabelText("Projeto"), { target: { value: "corp" } });
    fireEvent.click(screen.getByRole("button", { name: /#4096 Filtro por período/ }));
    expect(screen.getByRole("textbox", { name: /ID da User Story/ })).toHaveValue("4096");
    expect(screen.getByRole("button", { name: "Ver prévia" })).toBeEnabled();
  });

  it("projeto pessoal no VS Code: sem campo de US, worktree nova desligada, workspace desligado por padrão", async () => {
    await ready();
    fireEvent.click(screen.getByRole("radio", { name: /VS Code/ }));
    expect(screen.queryByRole("textbox", { name: /ID da User Story/ })).toBeNull();
    expect(screen.getByRole("checkbox", { name: /\.code-workspace/ })).not.toBeChecked();
    const worktree = screen.getByRole("checkbox", { name: /Criar worktree nova/ });
    expect(worktree).toBeEnabled();
    expect(worktree).not.toBeChecked();
    fireEvent.click(screen.getByRole("checkbox", { name: /\.code-workspace/ }));
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));
    await screen.findByRole("region", { name: "Prévia do lançamento" });
    expect(mocks.launchPreview).toHaveBeenCalledWith("s1", {
      project_id: "bussola",
      ide: "vscode",
      new_worktree: false,
      use_speckit: false,
      use_workspace: true,
      us_id: null,
    });
  });

  it("projeto restrito no VS Code: a opção de worktree nova fica desabilitada e explicada", async () => {
    await ready();
    fireEvent.change(screen.getByLabelText("Projeto"), { target: { value: "corp" } });
    const worktree = screen.getByRole("checkbox", { name: /Criar worktree nova/ });
    expect(worktree).toBeDisabled();
    expect(worktree).not.toBeChecked();
    expect(screen.getByText(/Sem worktree nova: Projeto restrito \(R3\)/)).toBeInTheDocument();
  });

  it("falha do host vira mensagem acionável e permite tentar de novo", async () => {
    mocks.launchVscode.mockRejectedValueOnce(
      new AuroraApiError(
        "Agente 'vscode' desligado. Defina LOCAL_AGENT_VSCODE_ENABLED=true.",
        503,
        "host_disabled"
      )
    );
    await pickCorp();
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));
    fireEvent.click(await screen.findByRole("button", { name: "Aprovar e executar" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Abrir no VS Code");
    expect(alert).toHaveTextContent(/LOCAL_AGENT_VSCODE_ENABLED/);
    fireEvent.click(await screen.findByRole("button", { name: "Aprovar e executar" }));
    expect(await screen.findByText(/VS Code aberto/)).toBeInTheDocument();
    expect(mocks.launchVscode).toHaveBeenCalledTimes(2);
  });

  it("mensagem inicial acima do limite mostra o erro de tamanho na prévia", async () => {
    mocks.launchPreview.mockRejectedValue(new AuroraApiError("x", 422, "prompt_too_long"));
    await pickCorp();
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/7000 caracteres/);
    expect(mocks.launchVscode).not.toHaveBeenCalled();
  });
});

const WORKTREE_BRANCH = "aurora/estudio-exportar-csv-ab12cd34";

const WORKTREE_PREVIEW: StudioLaunchPreview = {
  launch_hash: "fedcba9876543210fedcba9876543210",
  preview: {
    ...PREVIEW.preview,
    summary: `Criar a worktree ${WORKTREE_BRANCH} de Bússola (base main, sem push) e abrir o VS Code nela.`,
    ide: "vscode",
    base_branch: "main",
    branch_pattern: WORKTREE_BRANCH,
    executor_model: "",
    acceptance_criteria: [],
    prohibitions: ["Sem push, PR, merge, deploy ou exclusão pela Aurora."],
    use_workspace: false,
    us_id: null,
    new_worktree: true,
  },
};

describe("Estúdio de Prompt — worktree nova no VS Code (v3)", () => {
  beforeEach(() => {
    mocks.launchPreview.mockResolvedValue(WORKTREE_PREVIEW);
    mocks.launchVscode.mockResolvedValue({
      ...VSCODE_RESULT,
      project_id: "bussola",
      target: "worktree",
      workspace: null,
      branch: WORKTREE_BRANCH,
    });
  });

  async function pickWorktree() {
    await ready();
    fireEvent.click(screen.getByRole("radio", { name: /VS Code/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Criar worktree nova/ }));
  }

  it("pede a prévia com new_worktree, desliga o workspace e mostra base e branch", async () => {
    await pickWorktree();
    expect(screen.getByRole("checkbox", { name: /\.code-workspace/ })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));
    const panel = await screen.findByRole("region", { name: "Prévia do lançamento" });
    expect(mocks.launchPreview).toHaveBeenCalledWith("s1", {
      project_id: "bussola",
      ide: "vscode",
      new_worktree: true,
      use_speckit: false,
      use_workspace: false,
      us_id: null,
    });
    expect(within(panel).getByText(WORKTREE_BRANCH)).toBeInTheDocument();
    expect(within(panel).getByText(/main \(sem push\)/)).toBeInTheDocument();
    expect(within(panel).getByText(/worktree nova, em \.claude\/worktrees/)).toBeInTheDocument();
    expect(screen.getByText(/duas aprovações R2/)).toBeInTheDocument();
    expect(mocks.launchVscode).not.toHaveBeenCalled();
  });

  it("confirma em UM clique e informa a branch criada, sem tocar no fluxo do Orca", async () => {
    await pickWorktree();
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));
    fireEvent.click(await screen.findByRole("button", { name: "Aprovar e executar" }));
    expect(await screen.findByText(/VS Code aberto/)).toBeInTheDocument();
    expect(mocks.launchVscode).toHaveBeenCalledWith("s1", WORKTREE_PREVIEW.launch_hash);
    expect(screen.getByText(/Abri a worktree nova de Bússola/)).toBeInTheDocument();
    expect(screen.getByText(WORKTREE_BRANCH)).toBeInTheDocument();
    expect(mocks.launchOrca).not.toHaveBeenCalled();
    expect(mocks.approveSessionTaskExecution).not.toHaveBeenCalled();
  });

  it("recusa do host em projeto restrito aparece com o passo que falhou e permite tentar de novo", async () => {
    mocks.launchVscode.mockRejectedValueOnce(
      new AuroraApiError(
        "Projeto restrito (R3): a Aurora não cria worktree aqui.",
        403,
        "policy_denied"
      )
    );
    await pickWorktree();
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));
    fireEvent.click(await screen.findByRole("button", { name: "Aprovar e executar" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Abrir no VS Code");
    expect(alert).toHaveTextContent(/Projeto restrito nunca recebe worktree nova/);
    expect(await screen.findByRole("button", { name: "Aprovar e executar" })).toBeEnabled();
  });

  it("desmarcar a worktree volta a abrir só a pasta (new_worktree falso)", async () => {
    await pickWorktree();
    fireEvent.click(screen.getByRole("checkbox", { name: /Criar worktree nova/ }));
    expect(screen.getByRole("checkbox", { name: /\.code-workspace/ })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));
    await screen.findByRole("region", { name: "Prévia do lançamento" });
    expect(mocks.launchPreview).toHaveBeenCalledWith(
      "s1",
      expect.objectContaining({ ide: "vscode", new_worktree: false })
    );
  });
});

const ADAPT_BUTTON = "Adaptar ao formato Corp";

describe("Estúdio de Prompt — adaptação ao formato Corp (v2, D-08)", () => {
  beforeEach(() => {
    mocks.launchOptions.mockResolvedValue(options({ approved_corp: false }));
  });

  it("projeto Corp com prompt fora do modo Corp oferece a adaptação e pede a rodada com o projeto", async () => {
    renderLaunch();
    await screen.findByLabelText("Projeto");
    expect(screen.queryByRole("button", { name: ADAPT_BUTTON })).toBeNull(); // nenhum projeto escolhido
    fireEvent.change(screen.getByLabelText("Projeto"), { target: { value: "corp" } });
    const button = screen.getByRole("button", { name: ADAPT_BUTTON });
    expect(button).toBeEnabled();
    expect(screen.getByText(/aprova o texto adaptado de novo/)).toBeInTheDocument();
    fireEvent.click(button);
    expect(onAdapt).toHaveBeenCalledWith("corp");
    expect(mocks.launchVscode).not.toHaveBeenCalled();
  });

  it("projeto pessoal não oferece a adaptação", async () => {
    renderLaunch();
    await screen.findByLabelText("Projeto");
    fireEvent.change(screen.getByLabelText("Projeto"), { target: { value: "bussola" } });
    expect(screen.queryByRole("button", { name: ADAPT_BUTTON })).toBeNull();
  });

  it("prompt já aprovado no modo Corp não oferece a adaptação", async () => {
    mocks.launchOptions.mockResolvedValue(options({ approved_corp: true }));
    renderLaunch();
    await screen.findByLabelText("Projeto");
    fireEvent.change(screen.getByLabelText("Projeto"), { target: { value: "corp" } });
    expect(screen.queryByRole("button", { name: ADAPT_BUTTON })).toBeNull();
  });

  it("rodada em andamento ou limite de rodadas desabilita o botão", async () => {
    renderLaunch(true);
    await screen.findByLabelText("Projeto");
    fireEvent.change(screen.getByLabelText("Projeto"), { target: { value: "corp" } });
    expect(screen.getByRole("button", { name: ADAPT_BUTTON })).toBeDisabled();
  });
});
