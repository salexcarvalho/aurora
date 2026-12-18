import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { VoiceOrb } from "./VoiceOrb";

describe("VoiceOrb — identidade do agente respondente", () => {
  it("usa o gradiente do agente ativo quando informado", () => {
    const { container } = render(
      <VoiceOrb
        state="speaking"
        active
        onToggle={() => undefined}
        speakerName="Atlas"
        accentGradient="from-blue-600 to-red-600"
      />
    );
    // o núcleo usa a paleta AURORA; o agente aparece no halo ambiente
    expect(screen.getByTestId("voice-orb-accent")).toHaveClass("from-blue-600");
    expect(container.querySelector(".from-blue-600")).not.toBeNull();
    // cor padrão de "speaking" não deve aparecer quando há agente ativo
    expect(container.querySelector(".from-emerald-400")).toBeNull();
  });

  it("mostra o nome do agente que está respondendo", () => {
    render(
      <VoiceOrb
        state="speaking"
        active
        onToggle={() => undefined}
        speakerName="Atlas"
        accentGradient="from-blue-600 to-red-600"
      />
    );
    expect(screen.getByText("Atlas")).toBeInTheDocument();
    expect(screen.getByText("Atlas respondendo…")).toBeInTheDocument();
    expect(screen.queryByText(/Aurora respondendo/i)).toBeNull();
  });

  it("sem agente informado, mantém o padrão Aurora", () => {
    render(<VoiceOrb state="speaking" active onToggle={() => undefined} />);
    expect(screen.getByText("Aurora respondendo…")).toBeInTheDocument();
    expect(screen.getByTestId("aurora-orb")).toHaveAttribute("data-orb-state", "speaking");
  });

  it("não exibe ícone central e mantém o estado acessível", () => {
    render(<VoiceOrb state="thinking" active onToggle={() => undefined} />);
    const button = screen.getByRole("button", { name: "Pausar voz" });
    expect(button.querySelector("svg")).toBeNull();
    expect(button).toHaveAccessibleDescription("Aurora processando…");
    expect(screen.getByTestId("aurora-orb")).toHaveAttribute(
      "aria-label",
      "Núcleo de voz AURORA — Pensando"
    );
  });

  it("usa frequências reais do microfone durante a escuta", () => {
    render(
      <VoiceOrb
        state="listening"
        active
        onToggle={() => undefined}
        audioLevels={[0.12, 0.3, 0.7, 1, 0.42, 0.2, 0.1, 0.3, 0.8, 0.5, 0.2, 0.1, 0.4, 0.6]}
      />
    );
    expect(screen.getByTestId("aurora-orb")).toHaveAttribute("data-audio-source", "external");
  });

  it("fora da escuta ignora o microfone e simula o sinal (fala do TTS)", () => {
    render(
      <VoiceOrb
        state="speaking"
        active
        onToggle={() => undefined}
        audioLevels={[0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9]}
      />
    );
    expect(screen.getByTestId("aurora-orb")).toHaveAttribute("data-audio-source", "simulated");
  });
});
