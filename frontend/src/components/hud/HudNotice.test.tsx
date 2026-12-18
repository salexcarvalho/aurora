import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { HudNotice } from "./HudNotice";
import { pickHudNotice, type HudNoticeSources } from "./hudNotice";

const BASE: HudNoticeSources = {
  speakerName: "Aurora",
  recognitionError: null,
  micUnavailable: false,
  chatError: null,
  onDismissChatError: vi.fn(),
  briefingError: null,
  onRetryBriefing: vi.fn(),
  ttsError: null,
  clapError: null,
  backendDown: false,
  running: false,
  onCancel: vi.fn(),
};

describe("HudNotice", () => {
  it("não renderiza nada sem aviso", () => {
    const { container } = render(<HudNotice notice={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("erro crítico vira linha âmbar com role=alert", () => {
    render(<HudNotice notice={{ text: "Microfone indisponível." }} />);
    const linha = screen.getByRole("alert");
    expect(linha).toHaveTextContent("Microfone indisponível.");
    expect(linha.className).toMatch(/amber/);
  });

  it("aviso neutro usa role=status e oferece a ação", () => {
    const onClick = vi.fn();
    render(
      <HudNotice
        notice={{ text: "Processando…", tone: "info", action: { label: "Cancelar", onClick } }}
      />
    );
    expect(screen.getByRole("status")).toHaveTextContent("Processando…");
    fireEvent.click(screen.getByRole("button", { name: "Cancelar" }));
    expect(onClick).toHaveBeenCalledOnce();
  });
});

describe("pickHudNotice", () => {
  it("sem problemas, não há aviso", () => {
    expect(pickHudNotice(BASE)).toBeNull();
  });

  it("microfone indisponível", () => {
    expect(pickHudNotice({ ...BASE, micUnavailable: true })?.text).toMatch(
      /Microfone indisponível/
    );
  });

  it("backend fora do ar", () => {
    expect(pickHudNotice({ ...BASE, backendDown: true })?.text).toMatch(/Backend fora do ar/);
  });

  it("erro de chat cita o orquestrador e permite dispensar", () => {
    const aviso = pickHudNotice({ ...BASE, chatError: "timeout" });
    expect(aviso?.text).toBe("Não consegui falar com a Aurora: timeout");
    aviso?.action?.onClick();
    expect(BASE.onDismissChatError).toHaveBeenCalledOnce();
  });

  it("erro do briefing oferece tentar novamente", () => {
    const aviso = pickHudNotice({ ...BASE, briefingError: "stream caiu" });
    expect(aviso?.action?.label).toBe("Tentar novamente");
  });

  it("erros têm prioridade sobre o aviso de cancelar", () => {
    const aviso = pickHudNotice({ ...BASE, running: true, ttsError: "Voz neural falhou" });
    expect(aviso?.text).toBe("Voz neural falhou");
  });

  it("em andamento, oferece cancelar (aviso neutro)", () => {
    const aviso = pickHudNotice({ ...BASE, running: true });
    expect(aviso?.tone).toBe("info");
    expect(aviso?.action?.label).toBe("Cancelar solicitação");
  });
});
