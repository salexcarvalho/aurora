import { render, screen } from "@testing-library/react";
import { MemoryRouter, useLocation, useRoutes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { removedRoutes } from "./removedRoutes";
import { ROUTES } from "./routes";

function Harness() {
  const location = useLocation();
  const element = useRoutes([
    ...removedRoutes,
    { path: ROUTES.cockpit, element: <div>Cockpit route</div> },
  ]);
  return (
    <>
      <output data-testid="pathname">{location.pathname}</output>
      {element}
    </>
  );
}

describe("rotas removidas", () => {
  it.each([
    "/briefing",
    "/emails",
    "/news",
    "/digest",
    "/squads",
    "/squads/runs/abc-123",
    "/instagram-analyst",
    "/prompt-builder",
  ])("redireciona %s para o Cockpit", (path) => {
    render(
      <MemoryRouter initialEntries={[path]}>
        <Harness />
      </MemoryRouter>
    );
    expect(screen.getByText("Cockpit route")).toBeInTheDocument();
    expect(screen.getByTestId("pathname")).toHaveTextContent(ROUTES.cockpit);
  });
});
