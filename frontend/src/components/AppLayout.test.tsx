import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AppLayout } from "./AppLayout";

vi.mock("../lib/auth", () => ({
  useAuth: () => ({
    user: { name: "Owner", email: "owner@example.com" },
    logout: vi.fn(),
  }),
}));

vi.mock("../lib/api", () => ({
  api: {
    health: vi.fn().mockResolvedValue({ status: "ok" }),
  },
}));

vi.mock("../lib/auroraApi", () => ({
  auroraApi: {
    getAlerts: vi
      .fn()
      .mockResolvedValue({ items: [], total: 0, unread_count: 3, limit: 50, offset: 0 }),
    markAlertsSeen: vi.fn(),
  },
}));

function renderLayout(initialEntry = "/cockpit") {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route
              path="cockpit"
              element={
                <div>
                  <span>Dashboard route</span>
                  <input aria-label="Comando" />
                </div>
              }
            />
            <Route path="cockpit/immersive" element={<div>FACE route</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("AppLayout — ativação da FACE", () => {
  it("alterna com F, fecha com Esc e ignora atalhos enquanto o usuário digita", async () => {
    renderLayout();
    expect(screen.getByText("Dashboard route")).toBeInTheDocument();

    fireEvent.keyDown(screen.getByRole("textbox", { name: "Comando" }), { key: "f" });
    expect(screen.getByText("Dashboard route")).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "f" });
    expect(await screen.findByText("FACE route")).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "Escape" });
    expect(await screen.findByText("Dashboard route")).toBeInTheDocument();
  });

  it("abre a FACE por query string", async () => {
    renderLayout("/cockpit?face=1");
    await waitFor(() => expect(screen.getByText("FACE route")).toBeInTheDocument());
  });
});

describe("AppLayout — sino de alertas", () => {
  it("mostra o sino com o contador de não lidos no cabeçalho", async () => {
    renderLayout();
    expect(await screen.findByRole("button", { name: "Alertas, 3 não lidos" })).toBeInTheDocument();
  });
});

describe("AppLayout — menu principal", () => {
  const REMOVED_LABELS = [
    "E-mails",
    "Notícias",
    "Morning Digest",
    "Briefing",
    "Squads",
    "Analista Instagram",
    "Prompt Builder",
  ];

  it("lista só as telas mantidas, sem as removidas na limpeza L1", () => {
    renderLayout();
    const nav = screen.getByRole("navigation", { name: "Navegação principal" });
    const links = within(nav).getAllByRole("link");

    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/cockpit",
      "/cockpit/immersive",
      "/agents",
      "/projects",
      "/tasks",
      "/sessoes",
      "/memories",
      "/calendar",
      "/clima",
      "/radar-ia",
      "/processos",
      "/performance",
      "/reports",
      "/settings",
    ]);
    for (const label of REMOVED_LABELS) {
      expect(within(nav).queryByRole("link", { name: label })).not.toBeInTheDocument();
    }
  });

  it("usa os rótulos novos da Aurora no menu", () => {
    renderLayout();
    const nav = screen.getByRole("navigation", { name: "Navegação principal" });
    for (const label of ["Falar com a Aurora", "Aurora", "Clima", "Execuções", "Custos & uso"]) {
      expect(within(nav).getByRole("link", { name: label })).toBeInTheDocument();
    }
    for (const antigo of ["Modo imersivo", "Capacidades", "Processos", "Performance"]) {
      expect(within(nav).queryByRole("link", { name: antigo })).not.toBeInTheDocument();
    }
  });

  it("não mostra mais o atalho de e-mails no topo", () => {
    renderLayout();
    expect(document.querySelector('a[href="/emails"]')).toBeNull();
  });
});
