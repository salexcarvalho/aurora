import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { LocalPending } from "../lib/localAgentsApi";
import { LocalActionApproval } from "./LocalActionApproval";

const NOW = Date.parse("2026-11-15T12:00:00Z");

function pendingIn(seconds: number, patch: Partial<LocalPending> = {}): LocalPending {
  return {
    id: "p1",
    agent: "chrome",
    verb: "page.click",
    preview: "Clicar no botão 'Aprovar' na aba 'Portal X'",
    speech: "Confirma?",
    expires_at: new Date(NOW + seconds * 1000).toISOString(),
    requires_phrase: null,
    ...patch,
  };
}

describe("LocalActionApproval", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
  });
  afterEach(() => vi.useRealTimers());

  it("é um alertdialog acessível com preview e botões rotulados", () => {
    render(<LocalActionApproval pending={pendingIn(60)} onApprove={vi.fn()} onDeny={vi.fn()} />);
    const dialog = screen.getByRole("alertdialog", { name: "Aprovação necessária" });
    expect(dialog).toHaveAccessibleDescription(/Clicar no botão 'Aprovar'/);
    expect(screen.getByRole("button", { name: "Aprovar" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Negar" })).toBeEnabled();
    expect(screen.getByRole("status")).toHaveTextContent("Expira em 60 s");
  });

  it("botões chamam os callbacks", () => {
    const onApprove = vi.fn();
    const onDeny = vi.fn();
    render(<LocalActionApproval pending={pendingIn(60)} onApprove={onApprove} onDeny={onDeny} />);
    fireEvent.click(screen.getByRole("button", { name: "Aprovar" }));
    fireEvent.click(screen.getByRole("button", { name: "Negar" }));
    expect(onApprove).toHaveBeenCalledTimes(1);
    expect(onDeny).toHaveBeenCalledTimes(1);
  });

  it("mostra a dica da frase exigida", () => {
    render(
      <LocalActionApproval
        pending={pendingIn(60, { requires_phrase: "confirma push" })}
        onApprove={vi.fn()}
        onDeny={vi.fn()}
      />
    );
    expect(screen.getByText(/Diga: "confirma push"/)).toBeInTheDocument();
  });

  it("sem frase exigida não mostra a dica", () => {
    render(<LocalActionApproval pending={pendingIn(60)} onApprove={vi.fn()} onDeny={vi.fn()} />);
    expect(screen.queryByText(/Diga:/)).toBeNull();
  });

  it("contagem regressiva desce e, ao zerar, desabilita e avisa expiração", () => {
    const onExpire = vi.fn();
    render(
      <LocalActionApproval
        pending={pendingIn(3)}
        onApprove={vi.fn()}
        onDeny={vi.fn()}
        onExpire={onExpire}
      />
    );
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(screen.getByRole("status")).toHaveTextContent("Expira em 2 s");
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(screen.getByRole("status")).toHaveTextContent(/Expirou/);
    expect(screen.getByRole("button", { name: "Aprovar" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Negar" })).toBeDisabled();
    expect(onExpire).toHaveBeenCalledTimes(1);
  });

  it("busy desabilita os botões", () => {
    render(
      <LocalActionApproval pending={pendingIn(60)} onApprove={vi.fn()} onDeny={vi.fn()} busy />
    );
    expect(screen.getByRole("button", { name: "Aprovar" })).toBeDisabled();
  });
});
