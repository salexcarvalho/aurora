import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuroraStatusDrawer, type AuroraStatusDrawerProps } from "./AuroraStatusDrawer";

vi.mock("../../lib/api", () => ({
  api: {
    health: vi.fn().mockResolvedValue({ status: "ok", db: "ok", llm: "ok" }),
    sttStatus: vi
      .fn()
      .mockResolvedValue({ available: true, engine: "faster-whisper", language: "pt" }),
    ttsStatus: vi.fn().mockResolvedValue({ enabled: true }),
  },
}));

function props(overrides: Partial<AuroraStatusDrawerProps> = {}): AuroraStatusDrawerProps {
  return {
    open: true,
    onClose: vi.fn(),
    voice: {
      recognitionEngine: "local",
      ttsProvider: "edge",
      ttsVoice: "pt_BR-faber",
      ttsLanguage: "pt-BR",
      ttsLatencyMs: 420,
      ttsFallbackReason: null,
    },
    clapStatus: "armed",
    clapEnabled: true,
    onToggleClap: vi.fn(),
    onReadScreen: vi.fn(),
    commands: 3,
    ...overrides,
  };
}

beforeEach(() => vi.clearAllMocks());

describe("AuroraStatusDrawer", () => {
  it("fica fechado por padrão", () => {
    render(<AuroraStatusDrawer {...props({ open: false })} />);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("mostra núcleo, STT faster-whisper, TTS, microfone e segurança", async () => {
    render(<AuroraStatusDrawer {...props()} />);
    const drawer = screen.getByRole("dialog", { name: "Status técnico" });
    const servicos = within(drawer).getByRole("group", { name: "Serviços" });
    await waitFor(() => expect(within(servicos).getByText("faster-whisper · pt")).toBeVisible());
    expect(within(servicos).getByText("Núcleo").nextSibling).toHaveTextContent("pronto");
    expect(within(servicos).getByText("TTS").nextSibling).toHaveTextContent("voz neural pronta");
    expect(within(servicos).getByText("Microfone")).toBeInTheDocument();
    expect(within(servicos).getByText("Segurança")).toBeInTheDocument();
    expect(within(servicos).getByText("Acesso por perfil")).toBeInTheDocument();
  });

  it("mostra a voz em uso, latência e palmas", () => {
    render(<AuroraStatusDrawer {...props()} />);
    const voz = screen.getByRole("group", { name: "Voz" });
    expect(within(voz).getByText("pt_BR-faber")).toBeInTheDocument();
    expect(within(voz).getByText("420 ms")).toBeInTheDocument();
    expect(within(voz).getByText("2 palmas armadas")).toBeInTheDocument();
  });

  it("destaca o fallback de TTS quando existe", () => {
    render(
      <AuroraStatusDrawer
        {...props({
          voice: { ...props().voice, ttsFallbackReason: "Voz neural indisponível" },
        })}
      />
    );
    expect(screen.getByText("Voz neural indisponível")).toBeInTheDocument();
  });

  it("sinaliza núcleo offline", async () => {
    const { api } = await import("../../lib/api");
    vi.mocked(api.health).mockRejectedValueOnce(new Error("fora"));
    render(<AuroraStatusDrawer {...props()} />);
    await waitFor(() => expect(screen.getByText("offline")).toBeInTheDocument());
  });

  it("controla a espera por palmas e a leitura de tela", () => {
    const p = props();
    render(<AuroraStatusDrawer {...p} />);
    fireEvent.click(screen.getByRole("button", { name: /Desativar espera por duas palmas/ }));
    fireEvent.click(screen.getByRole("button", { name: /Ler a tela atual/ }));
    expect(p.onToggleClap).toHaveBeenCalledOnce();
    expect(p.onReadScreen).toHaveBeenCalledOnce();
  });

  it("renderiza conteúdo extra (diagnóstico)", () => {
    render(
      <AuroraStatusDrawer {...props()}>
        <p>conteúdo extra</p>
      </AuroraStatusDrawer>
    );
    expect(screen.getByText("conteúdo extra")).toBeInTheDocument();
  });
});
