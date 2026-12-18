import { fireEvent, render as rtlRender, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { AuroraSquadsPage } from "./AuroraSquadsPage";
import { MOCK_EVENTS } from "./mockData";

const render = (ui: ReactElement) => rtlRender(<MemoryRouter>{ui}</MemoryRouter>);

describe("AuroraSquadsPage", () => {
  it("exibe a marca EXPERIMENTAL e os squads fictícios", () => {
    render(<AuroraSquadsPage />);
    expect(screen.getByText("EXPERIMENTAL")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Squad Alfa" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Squad Beta" })).toBeInTheDocument();
  });

  it("tem link para a página de execuções", () => {
    render(<AuroraSquadsPage />);
    expect(screen.getByRole("link", { name: "Ver execuções no Orca" })).toHaveAttribute(
      "href",
      "/execucoes"
    );
  });

  it("avança a simulação e reinicia", () => {
    render(<AuroraSquadsPage />);
    fireEvent.click(screen.getByRole("button", { name: "Avançar evento simulado" }));
    expect(
      screen.getByText(`Eventos restantes na simulação: ${MOCK_EVENTS.length - 1}`)
    ).toBeInTheDocument();
    expect(screen.getByText("Squad: analisando")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reiniciar simulação" }));
    expect(
      screen.getByText(`Eventos restantes na simulação: ${MOCK_EVENTS.length}`)
    ).toBeInTheDocument();
    expect(screen.queryByText("Squad: analisando")).not.toBeInTheDocument();
  });
});
