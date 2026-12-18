import { render, screen } from "@testing-library/react";
import { createMemoryRouter, Outlet, RouterProvider } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { REMOVED_PATHS } from "./config/removedRoutes";
import { ROUTES } from "./config/routes";
import { router } from "./router";

vi.mock("./components/RequireAuth", () => ({
  RequireAuth: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
vi.mock("./components/AppLayout", () => ({ AppLayout: () => <Outlet /> }));
vi.mock("./pages/WeatherPage", () => ({ WeatherPage: () => <div>Clima page</div> }));

function childPaths() {
  const root = router.routes.find((route) => route.path === "/");
  return (root?.children ?? []).map((route) => route.path);
}

function renderAt(path: string) {
  const memory = createMemoryRouter(router.routes, { initialEntries: [path] });
  render(<RouterProvider router={memory} />);
}

describe("router", () => {
  it("registra /clima e as rotas aposentadas como filhas da raiz autenticada", () => {
    const paths = childPaths();
    expect(paths).toContain(ROUTES.weather.slice(1));
    expect(paths).toContain("calendar");
    for (const removed of REMOVED_PATHS) expect(paths).toContain(removed);
  });

  it("renderiza a página de clima em /clima", async () => {
    renderAt(ROUTES.weather);
    expect(await screen.findByText("Clima page")).toBeInTheDocument();
  });
});
