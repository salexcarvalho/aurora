import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AuroraNow, AuroraNowItem } from "../../types/aurora";
import { AgoraCard, truncateBody } from "./AgoraCard";

const getNow = vi.fn();

vi.mock("../../lib/auroraApi", () => ({
  auroraApi: { getNow: () => getNow() },
}));

function item(overrides: Partial<AuroraNowItem> = {}): AuroraNowItem {
  return {
    id: "a",
    source: "uptime",
    kind: "incident",
    severity: "info",
    title: "Item",
    body: null,
    at: "2026-11-14T09:30:00",
    action_url: null,
    ...overrides,
  };
}

function nowFixture(overrides: Partial<AuroraNow> = {}): AuroraNow {
  return {
    generated_at: "2026-11-14T09:31:00",
    quiet_hours: false,
    items: [],
    ...overrides,
  };
}

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <AgoraCard />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("AgoraCard", () => {
  beforeEach(() => {
    getNow.mockReset();
  });

  it("lista os itens na ordem recebida, com severidade, hora, fonte e links", async () => {
    getNow.mockResolvedValue(
      nowFixture({
        items: [
          item({
            id: "1",
            severity: "critical",
            title: "API fora do ar",
            body: "Sem resposta há 5 min",
            source: "uptime",
            at: "2026-11-14T09:30:00",
            action_url: "/tasks",
          }),
          item({
            id: "2",
            severity: "warning",
            title: "Reunião em 10 min",
            source: "agenda",
            at: "2026-11-14T10:00:00",
            action_url: "https://example.com/sala",
          }),
          item({ id: "3", severity: "info", title: "Chuva à tarde", source: "clima" }),
        ],
      })
    );
    renderCard();

    const list = await screen.findByRole("list", { name: "Itens pedindo atenção agora" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows.map((row) => within(row).getByText(/API fora|Reunião|Chuva/).textContent)).toEqual([
      "API fora do ar",
      "Reunião em 10 min",
      "Chuva à tarde",
    ]);
    expect(within(rows[0]).getByRole("img", { name: "Severidade: Crítico" })).toHaveClass(
      "bg-rose-400"
    );
    expect(within(rows[1]).getByRole("img", { name: "Severidade: Atenção" })).toHaveClass(
      "bg-amber-400"
    );
    expect(within(rows[2]).getByRole("img", { name: "Severidade: Info" })).toHaveClass(
      "bg-sky-400"
    );
    expect(rows[0]).toHaveTextContent("Sem resposta há 5 min");
    expect(rows[0]).toHaveTextContent("09:30");
    expect(rows[0]).toHaveTextContent("uptime");
    expect(within(rows[0]).getByRole("link", { name: "Abrir: API fora do ar" })).toHaveAttribute(
      "href",
      "/tasks"
    );
    const external = within(rows[1]).getByRole("link", { name: "Abrir: Reunião em 10 min" });
    expect(external).toHaveAttribute("href", "https://example.com/sala");
    expect(external).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(rows[2]).queryByRole("link")).not.toBeInTheDocument();
    expect(screen.queryByText("Silêncio 22h–7h")).not.toBeInTheDocument();
  });

  it("não cria link para URL de esquema não http(s)", async () => {
    getNow.mockResolvedValue(
      nowFixture({ items: [item({ title: "Perigo", action_url: "ftp://example.com/x" })] })
    );
    renderCard();

    await screen.findByText("Perigo");
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("trunca o body longo", async () => {
    getNow.mockResolvedValue(nowFixture({ items: [item({ body: "x".repeat(300) })] }));
    renderCard();

    const row = (await screen.findAllByRole("listitem"))[0];
    expect(row.textContent).toContain(`${"x".repeat(140)}…`);
    expect(row.textContent).not.toContain("x".repeat(141));
    expect(truncateBody("curto")).toBe("curto");
  });

  it("mostra o estado vazio", async () => {
    getNow.mockResolvedValue(nowFixture());
    renderCard();

    expect(await screen.findByText("Nada pedindo sua decisão agora.")).toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });

  it("mostra o selo de silêncio quando quiet_hours", async () => {
    getNow.mockResolvedValue(nowFixture({ quiet_hours: true }));
    renderCard();

    expect(await screen.findByText("Silêncio 22h–7h")).toBeInTheDocument();
  });

  it("mostra erro discreto sem quebrar o cockpit", async () => {
    getNow.mockRejectedValue(new Error("Permissão negada"));
    renderCard();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível carregar o Agora."
    );
    expect(screen.getByText("Agora")).toBeInTheDocument();
  });

  it("mostra o carregamento enquanto a requisição está pendente", () => {
    getNow.mockReturnValue(new Promise(() => undefined));
    renderCard();
    expect(screen.getByLabelText("Carregando agora")).toBeInTheDocument();
  });
});
