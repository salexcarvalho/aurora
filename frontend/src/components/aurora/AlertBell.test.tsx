import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ALERTS_QUERY_KEY } from "../../lib/useAurora";
import { alertFixture, alertsPageFixture } from "../../test/auroraFixture";
import { AlertBell } from "./AlertBell";

const getAlerts = vi.fn();
const markAlertsSeen = vi.fn();
const playAlertSound = vi.fn();

vi.mock("../../lib/auroraApi", () => ({
  auroraApi: {
    getAlerts: () => getAlerts(),
    markAlertsSeen: (until: string) => markAlertsSeen(until),
  },
}));

vi.mock("../../lib/alertSound", () => ({
  playAlertSound: (level: string) => playAlertSound(level),
  primeAlertSound: () => () => undefined,
}));

let client: QueryClient;

function renderBell() {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AlertBell />
    </QueryClientProvider>
  );
}

/** Espera o primeiro carregamento (linha de base) terminar. */
async function loaded() {
  await waitFor(() => expect(client.getQueryState(ALERTS_QUERY_KEY)?.status).toBe("success"));
}

/** Simula o próximo polling de 30 s. */
async function poll() {
  await act(async () => {
    await client.refetchQueries({ queryKey: ALERTS_QUERY_KEY });
    // O React Query entrega a atualização aos observers num setTimeout(0).
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

function setLocalTime(hour: number, minute = 0) {
  vi.setSystemTime(new Date(2026, 10, 13, hour, minute));
}

describe("AlertBell — contador", () => {
  beforeEach(() => {
    getAlerts.mockReset();
    markAlertsSeen.mockReset();
    playAlertSound.mockReset();
  });

  it("mostra o badge com unread_count e rotula o botão", async () => {
    getAlerts.mockResolvedValue(
      alertsPageFixture([alertFixture({ id: "a" })], { unread_count: 7 })
    );
    renderBell();
    expect(await screen.findByTestId("alert-badge")).toHaveTextContent("7");
    expect(screen.getByRole("button", { name: "Alertas, 7 não lidos" })).toHaveAttribute(
      "aria-expanded",
      "false"
    );
  });

  it("esconde o badge em 0 e usa 99+ acima de 99", async () => {
    getAlerts.mockResolvedValueOnce(alertsPageFixture([], { unread_count: 0 }));
    renderBell();
    await screen.findByRole("button", { name: "Alertas, 0 não lidos" });
    expect(screen.queryByTestId("alert-badge")).not.toBeInTheDocument();

    getAlerts.mockResolvedValueOnce(alertsPageFixture([], { unread_count: 240 }));
    await poll();
    expect(await screen.findByTestId("alert-badge")).toHaveTextContent("99+");
  });
});

describe("AlertBell — som e toast", () => {
  beforeEach(() => {
    getAlerts.mockReset();
    playAlertSound.mockReset();
    vi.useFakeTimers({ toFake: ["Date"] });
    setLocalTime(12);
  });
  afterEach(() => vi.useRealTimers());

  it("o primeiro carregamento só estabelece a linha de base", async () => {
    getAlerts.mockResolvedValue(
      alertsPageFixture([alertFixture({ id: "u1", level: "urgente", title: "Já existia" })])
    );
    renderBell();
    await screen.findByTestId("alert-badge");
    expect(playAlertSound).not.toHaveBeenCalled();
    expect(within(screen.getByRole("status")).queryByText(/Já existia/)).not.toBeInTheDocument();
  });

  it("toca e mostra toast só para importante/urgente novo desde o último polling", async () => {
    const base = alertFixture({ id: "base", level: "info", title: "Base" });
    getAlerts.mockResolvedValueOnce(alertsPageFixture([base]));
    renderBell();
    await screen.findByTestId("alert-badge");

    const info = alertFixture({ id: "i1", level: "info", title: "Só informativo" });
    getAlerts.mockResolvedValueOnce(alertsPageFixture([info, base]));
    await poll();
    expect(playAlertSound).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toBeEmptyDOMElement();

    const important = alertFixture({ id: "m1", level: "importante", title: "API lenta" });
    getAlerts.mockResolvedValueOnce(alertsPageFixture([important, info, base]));
    await poll();
    expect(playAlertSound).toHaveBeenCalledTimes(1);
    expect(playAlertSound).toHaveBeenLastCalledWith("importante");
    expect(within(screen.getByRole("status")).getByText(/API lenta/)).toBeInTheDocument();

    // mesmo conjunto no polling seguinte: não repete
    getAlerts.mockResolvedValueOnce(alertsPageFixture([important, info, base]));
    await poll();
    expect(playAlertSound).toHaveBeenCalledTimes(1);

    const urgent = alertFixture({ id: "u2", level: "urgente", title: "Serviço fora do ar" });
    getAlerts.mockResolvedValueOnce(alertsPageFixture([urgent, important, info, base]));
    await poll();
    expect(playAlertSound).toHaveBeenCalledTimes(2);
    expect(playAlertSound).toHaveBeenLastCalledWith("urgente");
    expect(within(screen.getByRole("status")).getByText(/Serviço fora do ar/)).toBeInTheDocument();
  });

  it.each([
    [22, 0],
    [23, 0],
    [3, 0],
    [6, 59],
  ])(
    "em horário silencioso (%i:%i) importante não toca nem faz toast, urgente sim",
    async (h, m) => {
      getAlerts.mockResolvedValueOnce(alertsPageFixture([]));
      renderBell();
      await screen.findByRole("button", { name: /Alertas/ });
      setLocalTime(h, m);

      const important = alertFixture({ id: "m1", level: "importante", title: "Aviso noturno" });
      getAlerts.mockResolvedValueOnce(alertsPageFixture([important]));
      await poll();
      expect(playAlertSound).not.toHaveBeenCalled();
      expect(
        within(screen.getByRole("status")).queryByText(/Aviso noturno/)
      ).not.toBeInTheDocument();

      const urgent = alertFixture({ id: "u1", level: "urgente", title: "Queda total" });
      getAlerts.mockResolvedValueOnce(alertsPageFixture([urgent, important]));
      await poll();
      expect(playAlertSound).toHaveBeenCalledWith("urgente");
      expect(within(screen.getByRole("status")).getByText(/Queda total/)).toBeInTheDocument();
    }
  );

  it("às 07:00 importante já volta a tocar", async () => {
    getAlerts.mockResolvedValueOnce(alertsPageFixture([]));
    renderBell();
    await loaded();
    setLocalTime(7, 0);
    getAlerts.mockResolvedValueOnce(
      alertsPageFixture([alertFixture({ id: "m1", level: "importante" })])
    );
    await poll();
    expect(playAlertSound).toHaveBeenCalledWith("importante");
  });
});

describe("AlertBell — painel", () => {
  const items = [
    alertFixture({
      id: "n",
      at: "2026-11-13T12:00:00-03:00",
      level: "urgente",
      title: "Fora do ar",
    }),
    alertFixture({
      id: "o",
      at: "2026-11-13T08:00:00-03:00",
      level: "info",
      title: "Resumo",
      body: "x".repeat(300),
      seen: true,
    }),
  ];

  beforeEach(() => {
    getAlerts.mockReset();
    markAlertsSeen.mockReset();
    getAlerts.mockResolvedValue(alertsPageFixture(items));
    markAlertsSeen.mockResolvedValue({ seen_until: items[0].at, unread_count: 0 });
  });

  it("abre, lista com destaque de não lidos e trunca o corpo", async () => {
    renderBell();
    const button = await screen.findByRole("button", { name: "Alertas, 1 não lido" });
    fireEvent.click(button);

    expect(button).toHaveAttribute("aria-expanded", "true");
    const rows = within(screen.getByRole("list", { name: "Lista de alertas" })).getAllByRole(
      "listitem"
    );
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveAttribute("data-unread", "true");
    expect(rows[0]).toHaveAttribute("data-level", "urgente");
    expect(rows[1]).toHaveAttribute("data-unread", "false");
    expect(rows[1].textContent).toContain("…");
    expect(rows[1].textContent).not.toContain("x".repeat(200));
  });

  it("'Marcar tudo como visto' envia o at do alerta mais recente e recarrega", async () => {
    renderBell();
    fireEvent.click(await screen.findByRole("button", { name: /Alertas, 1 não lido/ }));
    getAlerts.mockResolvedValue(alertsPageFixture(items.map((i) => ({ ...i, seen: true }))));

    fireEvent.click(screen.getByRole("button", { name: "Marcar tudo como visto" }));
    await waitFor(() => expect(markAlertsSeen).toHaveBeenCalledWith(items[0].at));
    await waitFor(() => expect(screen.queryByTestId("alert-badge")).not.toBeInTheDocument());
  });

  it("fecha com Esc e com clique fora", async () => {
    renderBell();
    const button = await screen.findByRole("button", { name: /Alertas/ });

    fireEvent.click(button);
    expect(screen.getByRole("region", { name: "Alertas da Aurora" })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("region", { name: "Alertas da Aurora" })).not.toBeInTheDocument();
    expect(button).toHaveFocus();

    fireEvent.click(button);
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("region", { name: "Alertas da Aurora" })).not.toBeInTheDocument();
  });
});
