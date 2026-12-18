import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuroraApiError } from "../../lib/auroraApi";
import type { SseMessage } from "../../lib/sseClient";
import type { StudioRoundDetail } from "../../types/estudio";
import { EstudioPromptHost } from "./EstudioPromptHost";
import type { StudioSeed } from "./EstudioPromptDialog";

const mocks = vi.hoisted(() => ({
  createSession: vi.fn(),
  createRound: vi.fn(),
  getRound: vi.fn(),
  cancelRound: vi.fn(),
  approve: vi.fn(),
  launchOptions: vi.fn(),
  listProjects: vi.fn(),
  streamSse: vi.fn(),
  onMessage: null as null | ((message: unknown) => void),
}));

vi.mock("../../lib/auroraStudioApi", async () => {
  const actual = await vi.importActual<typeof import("../../lib/auroraStudioApi")>(
    "../../lib/auroraStudioApi"
  );
  return {
    ...actual,
    auroraStudioApi: {
      createSession: mocks.createSession,
      createRound: mocks.createRound,
      getRound: mocks.getRound,
      cancelRound: mocks.cancelRound,
      approve: mocks.approve,
      launchOptions: mocks.launchOptions,
      eventsPath: (id: string) => `/aurora/studio/sessions/${id}/events`,
    },
  };
});

vi.mock("../../lib/sseClient", () => ({
  SseHttpError: class SseHttpError extends Error {
    status = 0;
  },
  streamSse: mocks.streamSse,
}));

vi.mock("../../lib/api", () => ({
  api: { listProjects: mocks.listProjects },
}));

const SEED: StudioSeed = { text: "", mode: "text", nonce: 0 };
const VOICE_SEED: StudioSeed = { text: "exportar o cse v da tela", mode: "voice", nonce: 1 };

function roundDetail(overrides: Partial<StudioRoundDetail> = {}): StudioRoundDetail {
  return {
    round_no: 1,
    status: "completed",
    prompt_text: "Objetivo: exportar CSV.\nCritérios de aceite: 403 sem permissão.",
    prompt_hash: "hash-1",
    findings: {
      gaps: [
        {
          text: "Falta definir o separador.",
          role: "analista",
          rubric_rule: "objetivos verificáveis",
        },
      ],
      risks: ["Arquivo grande pode travar a tela."],
      open_questions: ["O CSV usa UTF-8 com BOM?"],
    },
    reviewers: [
      { role: "analista", ok: true },
      { role: "arquiteto", ok: true },
      { role: "qa", ok: true },
    ],
    assumptions: ["Somente leitura."],
    duration_ms: 48000,
    ...overrides,
  };
}

function emit(name: string, data: Record<string, unknown>, id: number) {
  act(() => {
    mocks.onMessage?.({ event: `studio.${name}`, id: String(id), data: JSON.stringify(data) });
  });
}

function renderHost(props: { open?: boolean; seed?: StudioSeed; onClose?: () => void } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const make = (open: boolean) => (
    <QueryClientProvider client={client}>
      <EstudioPromptHost open={open} seed={props.seed ?? SEED} onClose={props.onClose ?? vi.fn()} />
    </QueryClientProvider>
  );
  const view = render(make(props.open ?? true));
  return { ...view, setOpen: (open: boolean) => view.rerender(make(open)) };
}

async function startRound() {
  mocks.createSession.mockResolvedValue({ session_id: "s1", round_id: "r1" });
  fireEvent.click(screen.getByRole("button", { name: "Iniciar rodada" }));
  await screen.findByText("Aguardando a squad...");
  emit("round_started", { round_id: "r1", round_no: 1 }, 1);
}

function completeRound(roundId: string, roundNo: number, firstId: number) {
  emit("consolidation_started", { round_id: roundId }, firstId);
  emit(
    "round_completed",
    { round_id: roundId, prompt_hash: `hash-${roundNo}`, duration_ms: 48000 },
    firstId + 1
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  window.sessionStorage.clear();
  mocks.onMessage = null;
  mocks.listProjects.mockResolvedValue([]);
  mocks.launchOptions.mockResolvedValue({
    project: null,
    suggested_projects: [],
    projects: [],
    default_ide: null,
    ides: { orca: { available: true }, vscode: { available: false } },
    requires_us_id: false,
    us_candidates: [],
    execution_enabled: true,
    use_speckit: false,
    approved_corp: false,
    prompt_hash: "abcdef1234567890",
  });
  mocks.streamSse.mockImplementation(
    (_path: string, options: { onMessage: (m: SseMessage) => void; signal: AbortSignal }) => {
      mocks.onMessage = options.onMessage as (message: unknown) => void;
      return new Promise<void>((resolve) =>
        options.signal.addEventListener("abort", () => resolve())
      );
    }
  );
});

describe("Estúdio de Prompt — abrir e enviar a descrição", () => {
  it("mostra a transcrição de voz editável e só o texto editado segue ao backend", async () => {
    renderHost({ seed: VOICE_SEED });
    const field = screen.getByLabelText("Descreva a atividade");
    expect(field).toHaveValue("exportar o cse v da tela");
    expect(screen.getByRole("dialog", { name: "Estúdio de Prompt" })).toHaveAttribute(
      "aria-modal",
      "true"
    );

    fireEvent.change(field, { target: { value: "exportar o CSV da tela de histórico" } });
    await startRound();

    expect(mocks.createSession).toHaveBeenCalledWith({
      input_text: "exportar o CSV da tela de histórico",
      input_mode: "voice",
      project_id: null,
      use_speckit: false,
    });
    expect(mocks.streamSse).toHaveBeenCalledWith(
      "/aurora/studio/sessions/s1/events",
      expect.objectContaining({ lastEventId: 0 })
    );
  });

  it("não envia descrição vazia", () => {
    renderHost();
    expect(screen.getByRole("button", { name: "Iniciar rodada" })).toBeDisabled();
  });

  it("Spec Kit vem desmarcado, vai marcado só sob pedido e some em projeto Corp", async () => {
    mocks.listProjects.mockResolvedValue([
      { id: "p1", name: "Aurora", project_group: "pessoal" },
      { id: "p2", name: "Produto", project_group: "corp" },
    ]);
    renderHost({ seed: { ...SEED, text: "algo" } });
    const speckit = await screen.findByRole("checkbox", { name: /Usar Spec Kit/ });
    expect(speckit).not.toBeChecked();

    await screen.findByRole("option", { name: "Aurora" });
    fireEvent.change(screen.getByLabelText("Projeto (opcional)"), { target: { value: "p1" } });
    fireEvent.click(speckit);
    mocks.createSession.mockResolvedValue({ session_id: "s1", round_id: "r1" });
    fireEvent.click(screen.getByRole("button", { name: "Iniciar rodada" }));
    await waitFor(() =>
      expect(mocks.createSession).toHaveBeenCalledWith(
        expect.objectContaining({ project_id: "p1", use_speckit: true })
      )
    );
  });

  it("oculta o Spec Kit no projeto Corp e envia use_speckit falso", async () => {
    mocks.listProjects.mockResolvedValue([
      { id: "p2", name: "Produto", project_group: "corp" },
    ]);
    renderHost({ seed: { ...SEED, text: "algo" } });
    await screen.findByRole("option", { name: "Produto" });
    fireEvent.change(screen.getByLabelText("Projeto (opcional)"), { target: { value: "p2" } });

    expect(screen.queryByRole("checkbox", { name: /Usar Spec Kit/ })).toBeNull();
    expect(screen.getByText(/esteira do plugin Corp/)).toBeInTheDocument();
    mocks.createSession.mockResolvedValue({ session_id: "s1", round_id: "r1" });
    fireEvent.click(screen.getByRole("button", { name: "Iniciar rodada" }));
    await waitFor(() =>
      expect(mocks.createSession).toHaveBeenCalledWith(
        expect.objectContaining({ project_id: "p2", use_speckit: false })
      )
    );
  });
});

describe("Estúdio de Prompt — progresso (SSE)", () => {
  it("mostra cada revisor com estado e tempo, e a Aurora consolidando, numa região aria-live", async () => {
    renderHost({ seed: { ...SEED, text: "exportar CSV" } });
    await startRound();

    emit("reviewer_started", { round_id: "r1", role: "analista" }, 2);
    emit("reviewer_started", { round_id: "r1", role: "arquiteto" }, 3);
    expect(screen.getByText("analista de requisitos revisando...")).toBeInTheDocument();
    expect(screen.getByText("arquiteto revisando...")).toBeInTheDocument();

    emit(
      "reviewer_finished",
      { round_id: "r1", role: "arquiteto", ok: true, duration_ms: 28000 },
      4
    );
    expect(screen.getByText("arquiteto concluído em 28 s")).toBeInTheDocument();
    emit("consolidation_started", { round_id: "r1" }, 5);
    expect(screen.getByText("Aurora consolidando...")).toBeInTheDocument();

    const live = screen.getByText("Aurora consolidando...").closest("[aria-live]");
    expect(live).toHaveAttribute("aria-live", "polite");
  });

  it("mostra o texto parcial do Opus crescendo e o troca pelo final quando a rodada conclui (v3)", async () => {
    mocks.getRound.mockResolvedValue(roundDetail());
    renderHost({ seed: { ...SEED, text: "exportar CSV" } });
    await startRound();
    emit("consolidation_started", { round_id: "r1" }, 2);
    expect(screen.queryByLabelText("Texto parcial do prompt")).toBeNull();

    emit("partial_text", { round_id: "r1", seq: 1, text: "Objetivo: expor" }, 2);
    const box = screen.getByLabelText("Texto parcial do prompt");
    expect(box).toHaveTextContent("Objetivo: expor");
    expect(box.closest("[aria-live]")).toBeNull(); // não anuncia a cada trecho
    emit("partial_text", { round_id: "r1", seq: 2, text: "Objetivo: exportar o CSV" }, 2);
    expect(screen.getByLabelText("Texto parcial do prompt")).toHaveTextContent(
      "Objetivo: exportar o CSV"
    );
    emit("partial_text", { round_id: "r1", seq: 1, text: "velho" }, 2);
    expect(screen.getByLabelText("Texto parcial do prompt")).toHaveTextContent(
      "Objetivo: exportar o CSV"
    );

    emit("round_completed", { round_id: "r1", prompt_hash: "hash-1", duration_ms: 48000 }, 3);
    await waitFor(() => expect(screen.queryByLabelText("Texto parcial do prompt")).toBeNull());
    expect(
      await screen.findByDisplayValue(/Critérios de aceite: 403 sem permissão/)
    ).toBeInTheDocument();
    expect(screen.queryByText("Objetivo: exportar o CSV")).toBeNull();
  });

  it("falha da rodada apaga o parcial e mostra o erro como antes (v3)", async () => {
    renderHost({ seed: { ...SEED, text: "exportar CSV" } });
    await startRound();
    emit("consolidation_started", { round_id: "r1" }, 2);
    emit("partial_text", { round_id: "r1", seq: 1, text: "texto que some" }, 2);
    expect(screen.getByLabelText("Texto parcial do prompt")).toBeInTheDocument();
    emit("round_failed", { round_id: "r1", kind: "timeout" }, 3);
    expect(await screen.findByText(/passou de 4 minutos/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Texto parcial do prompt")).toBeNull();
  });

  it("cancela a rodada em andamento", async () => {
    mocks.cancelRound.mockResolvedValue({});
    renderHost({ seed: { ...SEED, text: "exportar CSV" } });
    await startRound();

    fireEvent.click(screen.getByRole("button", { name: "Cancelar rodada" }));
    await screen.findByText(/Rodada cancelada/);
    expect(mocks.cancelRound).toHaveBeenCalledWith("s1", "r1");
  });

  it("fechar e reabrir o painel durante a rodada mantém o estado", async () => {
    const onClose = vi.fn();
    const { setOpen } = renderHost({ seed: { ...SEED, text: "exportar CSV" }, onClose });
    await startRound();
    emit("reviewer_started", { round_id: "r1", role: "qa" }, 2);

    setOpen(false);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    emit("reviewer_finished", { round_id: "r1", role: "qa", ok: true, duration_ms: 12000 }, 3);
    setOpen(true);

    expect(await screen.findByText("QA concluído em 12 s")).toBeInTheDocument();
    expect(mocks.streamSse).toHaveBeenCalledTimes(1);
  });

  it("recupera a sessão guardada reabrindo o SSE do início (replay)", async () => {
    window.sessionStorage.setItem("aurora.studio.session", "s9");
    mocks.getRound.mockResolvedValue(roundDetail());
    renderHost();
    await screen.findByText("Recuperando a sessão...");
    expect(mocks.streamSse).toHaveBeenCalledWith(
      "/aurora/studio/sessions/s9/events",
      expect.objectContaining({ lastEventId: 0 })
    );

    emit("round_started", { round_id: "r1", round_no: 1 }, 1);
    emit("round_completed", { round_id: "r1", prompt_hash: "hash-1", duration_ms: 1000 }, 2);
    expect(await screen.findByLabelText("Prompt editável")).toHaveValue(roundDetail().prompt_text);
  });
});

describe("Estúdio de Prompt — resultado, edição, ajuste e aprovação", () => {
  async function reachResult() {
    mocks.getRound.mockResolvedValue(roundDetail());
    renderHost({ seed: { ...SEED, text: "exportar CSV" } });
    await startRound();
    completeRound("r1", 1, 2);
    return screen.findByLabelText("Prompt editável");
  }

  it("exibe o prompt editável e os apontamentos em lacunas, riscos e perguntas com origem e regra", async () => {
    const prompt = await reachResult();
    expect(prompt).toHaveValue(roundDetail().prompt_text);
    expect(mocks.getRound).toHaveBeenCalledWith("s1", "r1");

    expect(screen.getByRole("region", { name: "Lacunas" })).toBeInTheDocument();
    const gaps = screen.getByRole("region", { name: "Lacunas" });
    expect(within(gaps).getByText("Falta definir o separador.")).toBeInTheDocument();
    expect(within(gaps).getByText("analista de requisitos")).toBeInTheDocument();
    expect(within(gaps).getByText("Karpathy: objetivos verificáveis")).toBeInTheDocument();
    expect(
      within(screen.getByRole("region", { name: "Riscos" })).getByText(/travar a tela/)
    ).toBeInTheDocument();
    expect(
      within(screen.getByRole("region", { name: "Perguntas abertas" })).getByText(/UTF-8 com BOM/)
    ).toBeInTheDocument();
  });

  it("limita o prompt a 7000 caracteres: acima disso não aprova", async () => {
    const prompt = await reachResult();
    fireEvent.change(prompt, { target: { value: "x".repeat(7001) } });
    expect(screen.getByText("7001 / 7000")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Aprovar prompt" })).toBeDisabled();
  });

  it("aprova o texto como editado e mostra o hash; nada é executado", async () => {
    mocks.approve.mockResolvedValue({ prompt_hash: "abcdef1234567890" });
    const prompt = await reachResult();
    fireEvent.change(prompt, { target: { value: "Prompt final editado à mão." } });
    fireEvent.click(screen.getByRole("button", { name: "Aprovar prompt" }));

    await screen.findByText(/Prompt aprovado \(abcdef123456\)/);
    expect(mocks.approve).toHaveBeenCalledWith("s1", {
      round_id: "r1",
      prompt_text: "Prompt final editado à mão.",
    });
    expect(screen.getByText(/Nada foi executado/)).toBeInTheDocument();
    expect(mocks.createRound).not.toHaveBeenCalled();
    expect(await screen.findByRole("heading", { name: "Lançar execução" })).toBeInTheDocument();
    expect(mocks.launchOptions).toHaveBeenCalledWith("s1");
  });

  it("projeto Corp escolhido depois da aprovação: adapta (só o Opus) e exige aprovar o texto adaptado", async () => {
    const corp = {
      id: "corp",
      name: "Produto Corp",
      group: "corp",
      restricted: true,
      default_ide: "vscode",
      orca_available: false,
      orca_reason: "projeto restrito (R3)",
    };
    mocks.launchOptions.mockResolvedValue({
      ...(await mocks.launchOptions()),
      projects: [corp],
      default_ide: null,
      ides: { orca: { available: false }, vscode: { available: true } },
    });
    mocks.approve.mockResolvedValue({ prompt_hash: "abcdef1234567890" });
    mocks.createRound.mockResolvedValue({ round_id: "r2" });
    const prompt = await reachResult();
    fireEvent.change(prompt, { target: { value: "Prompt final." } });
    fireEvent.click(screen.getByRole("button", { name: "Aprovar prompt" }));
    await screen.findByRole("heading", { name: "Lançar execução" });

    fireEvent.change(await screen.findByLabelText("Projeto"), { target: { value: "corp" } });
    fireEvent.click(screen.getByRole("button", { name: "Adaptar ao formato Corp" }));

    await waitFor(() =>
      expect(mocks.createRound).toHaveBeenCalledWith("s1", {
        prompt_text: "Prompt final.",
        kind: "corp_adapt",
        project_id: "corp",
      })
    );
    await screen.findByText("Rodada 2");
    mocks.getRound.mockResolvedValue(
      roundDetail({ round_no: 2, prompt_text: "Contexto adaptado ao Corp." })
    );
    emit("round_started", { round_id: "r2", round_no: 2 }, 4);
    completeRound("r2", 2, 5);
    expect(await screen.findByDisplayValue("Contexto adaptado ao Corp.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Aprovar prompt" })).toBeEnabled();
    expect(screen.queryByRole("heading", { name: "Lançar execução" })).toBeNull();
    expect(mocks.approve).toHaveBeenCalledTimes(1);
  });

  it("segredo detectado mostra as posições (sem o valor) e seleciona o trecho no editor", async () => {
    mocks.approve.mockRejectedValue(
      new AuroraApiError("Troque por um placeholder.", 422, "secret_detected", {
        code: "secret_detected",
        positions: [{ start: 3, end: 8 }],
      })
    );
    const prompt = await reachResult();
    fireEvent.change(prompt, { target: { value: "  Use token=ABCDEF123456 aqui." } });
    fireEvent.click(screen.getByRole("button", { name: "Aprovar prompt" }));

    const flagged = await screen.findByRole("alert", { name: "Trechos sinalizados como segredo" });
    expect(flagged).not.toHaveTextContent("ABCDEF123456");
    // posições do backend medem o texto sem os 2 espaços iniciais: 3..8 vira 5..10 no editor
    const select = within(flagged).getByRole("button", { name: "Selecionar caracteres 6 a 10" });
    fireEvent.click(select);
    const field = screen.getByLabelText("Prompt editável") as HTMLTextAreaElement;
    expect([field.selectionStart, field.selectionEnd]).toEqual([5, 10]);

    fireEvent.change(field, { target: { value: "Use TOKEN_PLACEHOLDER aqui." } });
    expect(screen.queryByRole("alert", { name: "Trechos sinalizados como segredo" })).toBeNull();
  });

  it("segredo detectado bloqueia a aprovação com a mensagem do backend (sem eco)", async () => {
    mocks.approve.mockRejectedValue(
      new AuroraApiError("Trecho nas posições 10 a 40.", 422, "secret_detected")
    );
    await reachResult();
    fireEvent.click(screen.getByRole("button", { name: "Aprovar prompt" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/segredo/);
    expect(alert).toHaveTextContent("posições 10 a 40");
    expect(screen.queryByText(/Prompt aprovado/)).toBeNull();
  });

  it("pedir ajuste abre a rodada 2 a partir do texto editado e mantém o histórico de versões", async () => {
    mocks.createRound.mockResolvedValue({ round_id: "r2" });
    const prompt = await reachResult();
    fireEvent.change(prompt, { target: { value: "Prompt editado." } });
    fireEvent.change(screen.getByLabelText("Instrução de ajuste ou resposta às perguntas"), {
      target: { value: "deixa mais curto" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Nova rodada" }));

    await screen.findByText("Rodada 2");
    expect(mocks.createRound).toHaveBeenCalledWith("s1", {
      instruction: "deixa mais curto",
      prompt_text: "Prompt editado.",
    });
    expect(screen.queryByLabelText("Prompt editável")).toBeNull();

    mocks.getRound.mockResolvedValue(
      roundDetail({ round_no: 2, prompt_text: "Prompt curto da rodada 2." })
    );
    emit("round_started", { round_id: "r2", round_no: 2 }, 4);
    completeRound("r2", 2, 5);
    expect(await screen.findByDisplayValue("Prompt curto da rodada 2.")).toBeInTheDocument();

    mocks.getRound.mockResolvedValue(roundDetail());
    fireEvent.click(screen.getByRole("button", { name: "Versão da rodada 1" }));
    await waitFor(() =>
      expect(screen.getByLabelText("Prompt editável")).toHaveValue("Prompt editado.")
    );
  });

  it("responder a uma pergunta aberta preenche o campo de ajuste", async () => {
    await reachResult();
    fireEvent.click(screen.getByRole("button", { name: /Responder: O CSV usa UTF-8 com BOM/ }));
    expect(screen.getByLabelText("Instrução de ajuste ou resposta às perguntas")).toHaveValue(
      "Pergunta: O CSV usa UTF-8 com BOM?\nResposta: "
    );
  });

  it("rodada simultânea (409) mostra a mensagem e não troca de tela", async () => {
    mocks.createRound.mockRejectedValue(new AuroraApiError("x", 409, "round_in_progress"));
    await reachResult();
    fireEvent.change(screen.getByLabelText("Instrução de ajuste ou resposta às perguntas"), {
      target: { value: "mais testes" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Nova rodada" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/rodada em andamento/);
    expect(screen.getByLabelText("Prompt editável")).toBeInTheDocument();
  });
});

describe("Estúdio de Prompt — falhas", () => {
  it("falha de cota na rodada 1 mostra o motivo e tenta de novo sem trocar de provedor", async () => {
    renderHost({ seed: { ...SEED, text: "exportar CSV" } });
    await startRound();
    emit("round_failed", { round_id: "r1", kind: "quota" }, 2);

    expect(await screen.findByRole("alert")).toHaveTextContent(/cota da assinatura/);
    mocks.createSession.mockResolvedValue({ session_id: "s2", round_id: "r3" });
    fireEvent.click(screen.getByRole("button", { name: "Tentar de novo" }));
    await waitFor(() => expect(mocks.createSession).toHaveBeenCalledTimes(2));
    expect(mocks.createSession).toHaveBeenLastCalledWith(
      expect.objectContaining({ input_text: "exportar CSV" })
    );
  });

  it("timeout numa rodada de ajuste mantém o prompt anterior e oferece tentar de novo", async () => {
    mocks.getRound.mockResolvedValue(roundDetail());
    mocks.createRound.mockResolvedValue({ round_id: "r2" });
    renderHost({ seed: { ...SEED, text: "exportar CSV" } });
    await startRound();
    completeRound("r1", 1, 2);
    await screen.findByLabelText("Prompt editável");

    fireEvent.change(screen.getByLabelText("Instrução de ajuste ou resposta às perguntas"), {
      target: { value: "mais testes" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Nova rodada" }));
    await screen.findByText("Rodada 2");
    emit("round_failed", { round_id: "r2", kind: "timeout" }, 4);

    expect(await screen.findByRole("alert")).toHaveTextContent(/passou de 4 minutos/);
    expect(await screen.findByLabelText("Prompt editável")).toHaveValue(roundDetail().prompt_text);

    fireEvent.click(screen.getByRole("button", { name: "Tentar de novo" }));
    await waitFor(() => expect(mocks.createRound).toHaveBeenCalledTimes(2));
    expect(mocks.createRound).toHaveBeenLastCalledWith("s1", {
      instruction: "mais testes",
      prompt_text: roundDetail().prompt_text,
    });
  });

  it("erro ao criar a sessão aparece como alerta", async () => {
    mocks.createSession.mockRejectedValue(new AuroraApiError("Sem permissão", 403));
    renderHost({ seed: { ...SEED, text: "exportar CSV" } });
    fireEvent.click(screen.getByRole("button", { name: "Iniciar rodada" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Sem permissão/);
  });

  it("indica revisor indisponível quando a consolidação seguiu sem ele", async () => {
    mocks.getRound.mockResolvedValue(
      roundDetail({
        reviewers: [
          { role: "qa", ok: false },
          { role: "arquiteto", ok: true },
        ],
      })
    );
    renderHost({ seed: { ...SEED, text: "exportar CSV" } });
    await startRound();
    completeRound("r1", 1, 2);
    expect(await screen.findByText(/Revisor indisponível nesta rodada: QA/)).toBeInTheDocument();
  });
});

describe("Estúdio de Prompt — acessibilidade do diálogo", () => {
  it("foca o painel ao abrir, prende o Tab e fecha com Esc", () => {
    const onClose = vi.fn();
    renderHost({ seed: { ...SEED, text: "algo" }, onClose });
    const dialog = screen.getByRole("dialog", { name: "Estúdio de Prompt" });
    expect(dialog).toContainElement(document.activeElement as HTMLElement);

    const close = screen.getByRole("button", { name: "Fechar estúdio de prompt" });
    const start = screen.getByRole("button", { name: "Iniciar rodada" });
    start.focus();
    fireEvent.keyDown(start, { key: "Tab" });
    expect(close).toHaveFocus();

    close.focus();
    fireEvent.keyDown(close, { key: "Tab", shiftKey: true });
    expect(start).toHaveFocus();

    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("as teclas do painel não chegam aos atalhos globais da tela", () => {
    const global = vi.fn();
    window.addEventListener("keydown", global);
    renderHost({ seed: { ...SEED, text: "algo" } });
    fireEvent.keyDown(screen.getByLabelText("Descreva a atividade"), { key: "h" });
    window.removeEventListener("keydown", global);
    expect(global).not.toHaveBeenCalled();
  });
});
