import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { getVoiceControls, reloadVoiceControls } from "../../lib/voiceControls";
import { AuroraPill, type AuroraPillProps } from "./AuroraPill";

function setup(overrides: Partial<AuroraPillProps> = {}) {
  const props: AuroraPillProps = {
    onSend: vi.fn(),
    onMic: vi.fn(),
    onCheckin: vi.fn(),
    onOpenHistory: vi.fn(),
    onOpenStatus: vi.fn(),
    ...overrides,
  };
  render(<AuroraPill {...props} />);
  return props;
}

describe("AuroraPill", () => {
  it("expõe o campo, microfone, check-in, histórico e status com rótulos acessíveis", () => {
    setup();
    expect(screen.getByRole("toolbar", { name: /Controles da Aurora/ })).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Escreva para a Aurora…")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Mensagem para a Aurora" })).toBeInTheDocument();
    for (const name of [
      "Falar por voz",
      "Check-in com a Aurora",
      "Abrir histórico da conversa",
      "Status técnico",
    ]) {
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    }
  });

  it("o botão do Estúdio de Prompt só aparece quando há permissão (prop) e abre o painel", () => {
    setup();
    expect(screen.queryByRole("button", { name: "Abrir estúdio de prompt" })).toBeNull();
  });

  it("com onOpenStudio, o botão aparece, reflete o estado e dispara a abertura", () => {
    const onOpenStudio = vi.fn();
    setup({ onOpenStudio, studioOpen: true });
    const botao = screen.getByRole("button", { name: "Abrir estúdio de prompt" });
    expect(botao).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(botao);
    expect(onOpenStudio).toHaveBeenCalledOnce();
  });

  it("envia o texto, limpa o campo e ignora texto em branco", () => {
    const props = setup();
    const campo = screen.getByRole("textbox");

    fireEvent.change(campo, { target: { value: "   " } });
    fireEvent.submit(campo.closest("form")!);
    expect(props.onSend).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Enviar mensagem" })).toBeNull();

    fireEvent.change(campo, { target: { value: "  o que tenho hoje?  " } });
    fireEvent.click(screen.getByRole("button", { name: "Enviar mensagem" }));
    expect(props.onSend).toHaveBeenCalledExactlyOnceWith("o que tenho hoje?");
    expect(campo).toHaveValue("");

    fireEvent.change(campo, { target: { value: "e amanhã?" } });
    fireEvent.submit(campo.closest("form")!);
    expect(props.onSend).toHaveBeenLastCalledWith("e amanhã?");
  });

  it("não envia nem faz check-in enquanto aguarda resposta", () => {
    const props = setup({ busy: true });
    const campo = screen.getByRole("textbox");
    fireEvent.change(campo, { target: { value: "oi" } });
    fireEvent.submit(campo.closest("form")!);
    expect(props.onSend).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Check-in com a Aurora" })).toBeDisabled();
  });

  it("aciona o microfone, o check-in, o histórico e o status", () => {
    const props = setup();
    fireEvent.click(screen.getByRole("button", { name: "Falar por voz" }));
    fireEvent.click(screen.getByRole("button", { name: "Check-in com a Aurora" }));
    fireEvent.click(screen.getByRole("button", { name: "Abrir histórico da conversa" }));
    fireEvent.click(screen.getByRole("button", { name: "Status técnico" }));
    expect(props.onMic).toHaveBeenCalledOnce();
    expect(props.onCheckin).toHaveBeenCalledOnce();
    expect(props.onOpenHistory).toHaveBeenCalledOnce();
    expect(props.onOpenStatus).toHaveBeenCalledOnce();
  });

  it("reflete a escuta no microfone (aria-pressed) e respeita o desabilitado", () => {
    setup({ micListening: true, micDisabled: true });
    const mic = screen.getByRole("button", { name: "Falar por voz" });
    expect(mic).toHaveAttribute("aria-pressed", "true");
    expect(mic).toBeDisabled();
  });

  it("sem onMic, não mostra o botão de voz", () => {
    setup({ onMic: undefined });
    expect(screen.queryByRole("button", { name: "Falar por voz" })).toBeNull();
  });

  it("prefill coloca o texto na caixa e foca; novo nonce reaplica", () => {
    const props: AuroraPillProps = {
      onSend: vi.fn(),
      onCheckin: vi.fn(),
      onOpenHistory: vi.fn(),
      onOpenStatus: vi.fn(),
    };
    const { rerender } = render(
      <AuroraPill {...props} prefill={{ text: "Ajustar plano #12: ", nonce: 1 }} />
    );
    const campo = screen.getByRole("textbox", { name: "Mensagem para a Aurora" });
    expect(campo).toHaveValue("Ajustar plano #12: ");
    expect(campo).toHaveFocus();
    fireEvent.change(campo, { target: { value: "outra coisa" } });
    rerender(<AuroraPill {...props} prefill={{ text: "Ajustar plano #12: ", nonce: 2 }} />);
    expect(campo).toHaveValue("Ajustar plano #12: ");
  });
});

describe("AuroraPill — microfone e silêncio", () => {
  beforeEach(() => {
    window.localStorage.clear();
    reloadVoiceControls();
  });

  it("mostra estado inequívoco e aria-pressed corretos nos dois botões", () => {
    setup();
    const mic = screen.getByRole("button", { name: "Microfone" });
    const voz = screen.getByRole("button", { name: "Voz da Aurora" });
    expect(mic).toHaveAttribute("aria-pressed", "false");
    expect(mic).toHaveTextContent("Microfone ligado");
    expect(voz).toHaveAttribute("aria-pressed", "false");
    expect(voz).toHaveTextContent("Voz ligada");

    fireEvent.click(mic);
    fireEvent.click(voz);

    expect(mic).toHaveAttribute("aria-pressed", "true");
    expect(mic).toHaveTextContent("Microfone mudo");
    expect(voz).toHaveAttribute("aria-pressed", "true");
    expect(voz).toHaveTextContent("Silêncio");
    expect(getVoiceControls()).toEqual({ micMuted: true, voiceSilenced: true });
    expect(screen.getByRole("button", { name: "Falar por voz" })).toBeDisabled();
  });

  it("atalhos M e S alternam os controles, exceto digitando no campo", () => {
    setup();
    fireEvent.keyDown(window, { key: "m" });
    fireEvent.keyDown(window, { key: "s" });
    expect(getVoiceControls()).toEqual({ micMuted: true, voiceSilenced: true });

    fireEvent.keyDown(screen.getByRole("textbox"), { key: "m" });
    expect(getVoiceControls().micMuted).toBe(true);

    fireEvent.keyDown(window, { key: "m" });
    expect(getVoiceControls().micMuted).toBe(false);
  });
});
