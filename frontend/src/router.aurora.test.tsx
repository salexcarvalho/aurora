import { render, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import {
  createMemoryRouter,
  MemoryRouter,
  Outlet,
  Route,
  RouterProvider,
  Routes,
} from "react-router-dom";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { RequireAuth } from "./components/RequireAuth";
import { ROUTES } from "./config/routes";
import { router } from "./router";

const auth = vi.hoisted(() => ({ user: null as { id: string } | null, loading: false }));

vi.mock("./lib/auth", () => ({ useAuth: () => auth }));
vi.mock("./components/AppLayout", () => ({ AppLayout: () => <Outlet /> }));
vi.mock("./pages/Login", () => ({ LoginPage: () => <div>Tela de login</div> }));
vi.mock("./pages/Dashboard", () => ({ Dashboard: () => <div>Cockpit atual</div> }));

function renderAt(path: string) {
  const memory = createMemoryRouter(router.routes, { initialEntries: [path] });
  render(<RouterProvider router={memory} />);
}

describe("rota experimental de squads", () => {
  beforeAll(async () => {
    // Pré-carrega o módulo lazy: a transformação fria sob carga estourava o timeout do teste.
    await import("./features/aurora-squads/AuroraSquadsPage");
  }, 60000);

  beforeEach(() => {
    auth.user = null;
    auth.loading = false;
  });

  it("usuário autenticado vê a página com a marca EXPERIMENTAL", async () => {
    auth.user = { id: "u1" };
    renderAt(ROUTES.experimentalSquads);
    expect(await screen.findByText("EXPERIMENTAL")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Squad Alfa" })).toBeInTheDocument();
  });

  it("a rota é filha da raiz protegida por RequireAuth", () => {
    const root = router.routes.find((route) => route.path === "/");
    const element = root?.element as ReactElement;
    expect(element.type).toBe(RequireAuth);
    const paths = (root?.children ?? []).map((route) => route.path);
    expect(paths).toContain(ROUTES.experimentalSquads.slice(1));
  });

  it("usuário não autenticado é redirecionado para o login pelo guard", async () => {
    render(
      <MemoryRouter initialEntries={[ROUTES.experimentalSquads]}>
        <Routes>
          <Route path="/login" element={<div>Tela de login</div>} />
          <Route
            path={ROUTES.experimentalSquads}
            element={
              <RequireAuth>
                <div>EXPERIMENTAL</div>
              </RequireAuth>
            }
          />
        </Routes>
      </MemoryRouter>
    );
    expect(await screen.findByText("Tela de login")).toBeInTheDocument();
    expect(screen.queryByText("EXPERIMENTAL")).not.toBeInTheDocument();
  });

  it("o cockpit atual segue intacto e não é substituído", async () => {
    auth.user = { id: "u1" };
    renderAt(ROUTES.cockpit);
    expect(await screen.findByText("Cockpit atual")).toBeInTheDocument();
    expect(screen.queryByText("EXPERIMENTAL")).not.toBeInTheDocument();
    expect(ROUTES.cockpit).toBe("/cockpit");
    expect(ROUTES.defaultAuthenticated).toBe("/cockpit/immersive");
  });
});
