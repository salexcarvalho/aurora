import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { LoginPage } from "./Login";

const auth = vi.hoisted(() => ({
  user: null as { name: string } | null,
  login: vi.fn(),
  bootstrap: vi.fn(),
}));

vi.mock("../lib/auth", () => ({ useAuth: () => auth }));

function renderLogin(entry: string | { pathname: string; state?: unknown } = "/login") {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/cockpit/immersive" element={<div>Destino padrão</div>} />
        <Route path="/tasks" element={<div>Destino original</div>} />
      </Routes>
    </MemoryRouter>
  );
}

function fillCredentials(email = "owner@example.com", password = "segredo-123") {
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: email } });
  fireEvent.change(screen.getByLabelText("Senha"), { target: { value: password } });
}

describe("LoginPage", () => {
  beforeEach(() => {
    auth.user = null;
    auth.login = vi.fn().mockResolvedValue(undefined);
    auth.bootstrap = vi.fn().mockResolvedValue(undefined);
  });

  it("renderiza marca, painel e campos com rótulos associados", () => {
    renderLogin();

    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Acesso seguro" })).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveAttribute("type", "email");
    expect(screen.getByLabelText("Senha")).toHaveAttribute("type", "password");
    expect(screen.getByRole("button", { name: "Entrar" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Criar primeiro Owner" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Bootstrap token")).not.toBeInTheDocument();
  });

  it("envia email e senha para login", async () => {
    renderLogin();
    fillCredentials();
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));

    await waitFor(() =>
      expect(auth.login).toHaveBeenCalledWith("owner@example.com", "segredo-123")
    );
    expect(auth.bootstrap).not.toHaveBeenCalled();
  });

  it("mostra estado de carregamento e bloqueia reenvio durante a autenticação", async () => {
    let resolveLogin: () => void = () => undefined;
    auth.login = vi.fn(() => new Promise<void>((resolve) => (resolveLogin = resolve)));
    renderLogin();
    fillCredentials();
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));

    const busy = await screen.findByRole("button", { name: "Autenticando..." });
    expect(busy).toBeDisabled();

    resolveLogin();
    await waitFor(() => expect(screen.getByRole("button", { name: "Entrar" })).toBeEnabled());
  });

  it("exibe a mensagem de erro em região de alerta", async () => {
    auth.login = vi.fn().mockRejectedValue(new Error("Credenciais inválidas"));
    renderLogin();
    fillCredentials();
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Credenciais inválidas");
  });

  it("usa mensagem padrão quando o erro não é uma Error", async () => {
    auth.login = vi.fn().mockRejectedValue("falha");
    renderLogin();
    fillCredentials();
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Não foi possível autenticar.");
  });

  it("alterna para o primeiro Owner, exige 8 caracteres e envia o bootstrap", async () => {
    renderLogin();
    fireEvent.click(screen.getByRole("button", { name: "Criar primeiro Owner" }));

    expect(
      screen.getByRole("heading", { level: 2, name: "Criar primeiro Owner" })
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Senha")).toHaveAttribute("minlength", "8");
    expect(screen.getByLabelText("Nome")).toHaveValue("Owner");

    fillCredentials();
    fireEvent.change(screen.getByLabelText("Bootstrap token"), { target: { value: "tok" } });
    fireEvent.click(screen.getByRole("button", { name: "Criar Owner" }));

    await waitFor(() =>
      expect(auth.bootstrap).toHaveBeenCalledWith(
        "owner@example.com",
        "segredo-123",
        "Owner",
        "tok"
      )
    );
    expect(auth.login).not.toHaveBeenCalled();
  });

  it("limpa o erro ao voltar para o login", async () => {
    auth.bootstrap = vi.fn().mockRejectedValue(new Error("Token inválido"));
    renderLogin();
    fireEvent.click(screen.getByRole("button", { name: "Criar primeiro Owner" }));
    fillCredentials();
    fireEvent.click(screen.getByRole("button", { name: "Criar Owner" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Voltar ao login" }));

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Entrar" })).toBeInTheDocument();
  });

  it("redireciona usuário autenticado para o destino padrão", () => {
    auth.user = { name: "Owner" };
    renderLogin();

    expect(screen.getByText("Destino padrão")).toBeInTheDocument();
  });

  it("redireciona para a rota de origem quando existir", () => {
    auth.user = { name: "Owner" };
    renderLogin({ pathname: "/login", state: { from: { pathname: "/tasks" } } });

    expect(screen.getByText("Destino original")).toBeInTheDocument();
  });
});
