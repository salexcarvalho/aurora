import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AuroraHistoryDrawer } from "./AuroraHistoryDrawer";
import type { HudEntry } from "./hudFeed";

const ENTRIES: HudEntry[] = [
  { id: "1", role: "user", text: "o que tenho hoje?", channel: "voz" },
  {
    id: "2",
    role: "aurora",
    text: "Duas reuniões.",
    toolCalls: [{ name: "agenda.hoje", ok: true, args_resumo: "agenda" }],
    planId: "p-9",
  },
  { id: "3", role: "aurora", text: "Bom dia!", checkin: true },
];

describe("AuroraHistoryDrawer", () => {
  it("fica fechado por padrão: nada é renderizado", () => {
    render(<AuroraHistoryDrawer open={false} onClose={vi.fn()} entries={ENTRIES} />);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("aberto, lista a conversa completa com chips e plano", () => {
    render(<AuroraHistoryDrawer open onClose={vi.fn()} entries={ENTRIES} />);
    const drawer = screen.getByRole("dialog", { name: "Histórico" });
    const lista = within(drawer).getByRole("list", { name: "Mensagens" });
    expect(within(lista).getByText("o que tenho hoje?")).toBeInTheDocument();
    expect(within(lista).getByText("Duas reuniões.")).toBeInTheDocument();
    expect(within(lista).getByText("Bom dia!")).toBeInTheDocument();
    expect(within(lista).getByText(/check-in/)).toBeInTheDocument();
    expect(within(lista).getByText(/· voz/)).toBeInTheDocument();
    expect(within(lista).getByRole("list", { name: "Ferramentas usadas" })).toBeInTheDocument();
    expect(within(lista).getByText(/#p-9/)).toBeInTheDocument();
  });

  it("sem mensagens, mostra o estado vazio", () => {
    render(<AuroraHistoryDrawer open onClose={vi.fn()} entries={[]} />);
    expect(screen.getByText(/Nada por aqui ainda/)).toBeInTheDocument();
  });

  it("mostra que a Aurora está pensando", () => {
    render(<AuroraHistoryDrawer open onClose={vi.fn()} entries={[]} pending />);
    expect(screen.getByText(/Aurora pensando…/)).toBeInTheDocument();
  });

  it("fecha pelo botão e pela tecla Esc", () => {
    const onClose = vi.fn();
    render(<AuroraHistoryDrawer open onClose={onClose} entries={ENTRIES} />);
    fireEvent.click(screen.getByRole("button", { name: /Fechar histórico/ }));
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("leva o foco para o botão de fechar ao abrir", () => {
    render(<AuroraHistoryDrawer open onClose={vi.fn()} entries={ENTRIES} />);
    expect(screen.getByRole("button", { name: /Fechar histórico/ })).toHaveFocus();
  });
});
