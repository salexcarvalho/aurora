import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BRAND } from "../../config/brand";
import { api } from "../../lib/api";
import { BootOverlay } from "./BootOverlay";

// A verificação de serviços não faz parte deste contrato: sem rede real o teste
// fica determinístico e não depende de storage/fetch do ambiente.
vi.mock("../../lib/api", () => ({
  api: {
    health: vi.fn().mockResolvedValue({ status: "ok", db: "ok", llm: "ok" }),
    sttStatus: vi.fn().mockResolvedValue({ available: false, engine: "", language: "pt-BR" }),
    ttsStatus: vi.fn().mockResolvedValue({ enabled: false }),
  },
}));

const ROTULO_ATIVAR = `Ativar ${BRAND.orchestratorName}`;
const PASSOS_DE_BOOT = 4;

async function concluirBoot() {
  for (let passo = 0; passo < PASSOS_DE_BOOT; passo += 1) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
    });
  }
}

function pressionarEspaco(alvo: Element | Window = window) {
  return fireEvent.keyDown(alvo, { code: "Space", key: " " });
}

describe("BootOverlay", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("só libera o núcleo depois de concluir a inicialização", async () => {
    const onActivate = vi.fn();
    render(<BootOverlay onActivate={onActivate} />);

    const botao = screen.getByRole("button", { name: ROTULO_ATIVAR });
    expect(botao).toBeDisabled();
    expect(screen.getByTestId("aurora-orb")).toHaveAttribute("data-orb-state", "thinking");
    fireEvent.click(botao);
    pressionarEspaco();
    expect(onActivate).not.toHaveBeenCalled();

    await concluirBoot();

    expect(botao).toBeEnabled();
    expect(screen.getByTestId("aurora-orb")).toHaveAttribute("data-orb-state", "idle");
  });

  it("ativa ao clicar na esfera, com rótulo acessível em português", async () => {
    const onActivate = vi.fn();
    render(<BootOverlay onActivate={onActivate} />);
    await concluirBoot();

    const botao = screen.getByRole("button", { name: ROTULO_ATIVAR });
    expect(botao).toHaveAttribute("aria-label", ROTULO_ATIVAR);
    expect(botao).toContainElement(screen.getByTestId("aurora-orb"));

    fireEvent.click(botao);
    fireEvent.click(botao);
    expect(onActivate).toHaveBeenCalledOnce();
  });

  it("ativa uma única vez com a tecla Espaço", async () => {
    const onActivate = vi.fn();
    render(<BootOverlay onActivate={onActivate} />);
    await concluirBoot();

    pressionarEspaco();
    pressionarEspaco();
    expect(onActivate).toHaveBeenCalledOnce();
  });

  it("ignora Espaço quando o foco está em campo de texto", async () => {
    const onActivate = vi.fn();
    render(
      <>
        <input aria-label="campo" />
        <textarea aria-label="area" />
        <div contentEditable suppressContentEditableWarning data-testid="editavel" />
        <BootOverlay onActivate={onActivate} />
      </>
    );
    await concluirBoot();

    pressionarEspaco(screen.getByLabelText("campo"));
    pressionarEspaco(screen.getByLabelText("area"));
    // jsdom não implementa isContentEditable; reproduz o contrato do navegador.
    const editavel = screen.getByTestId("editavel");
    Object.defineProperty(editavel, "isContentEditable", { value: true });
    pressionarEspaco(editavel);
    expect(onActivate).not.toHaveBeenCalled();

    pressionarEspaco();
    expect(onActivate).toHaveBeenCalledOnce();
  });

  it("mostra o progresso de sincronização e depois o convite para tocar na esfera", async () => {
    render(<BootOverlay onActivate={vi.fn()} />);
    expect(screen.getByText(/Sincronizando · 0%/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Inicialização" })).toHaveAttribute(
      "aria-valuenow",
      "0"
    );

    await concluirBoot();

    expect(screen.getByText(/Toque na esfera ou espaço/i)).toBeInTheDocument();
    expect(screen.queryByText(/Sincronizando/)).toBeNull();
  });

  it("mostra só wordmark e estado: sem lista de etapas, componentes nem cards", async () => {
    render(<BootOverlay onActivate={vi.fn()} />);
    await concluirBoot();

    expect(screen.getByText(BRAND.orchestratorName.toUpperCase())).toBeInTheDocument();
    for (const removido of [
      /Componentes/i,
      /Inicializando núcleo/i,
      /Validando registro/i,
      /Roteamento/i,
      /Fala/i,
      /Microfone/i,
      /Execuções/i,
      /neural command nexus/i,
      /voice intelligence online/i,
    ]) {
      expect(screen.queryByText(removido)).toBeNull();
    }
  });

  it("avisa em âmbar, acima da pill, quando o núcleo está offline", async () => {
    vi.mocked(api.health).mockRejectedValueOnce(new Error("offline"));
    render(<BootOverlay onActivate={vi.fn()} />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.getByRole("alert")).toHaveTextContent(/Núcleo offline/);
  });
});
