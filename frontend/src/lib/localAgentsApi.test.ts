import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  LocalAgentsApiError,
  LocalAgentsDisabledError,
  decideLocalPending,
  getLocalPending,
  listLocalAgents,
  resolveLocalAction,
} from "./localAgentsApi";

const authorizedFetch = vi.hoisted(() => vi.fn());

vi.mock("./api", () => ({ authorizedFetch }));

function respond(body: unknown, status = 200) {
  authorizedFetch.mockResolvedValue({
    ok: status < 400,
    status,
    json: () => Promise.resolve(body),
  });
}

function lastCall() {
  const [path, init] = authorizedFetch.mock.calls[authorizedFetch.mock.calls.length - 1] as [
    string,
    RequestInit | undefined,
  ];
  return {
    path,
    method: init?.method ?? "GET",
    body: init?.body ? JSON.parse(String(init.body)) : null,
  };
}

describe("localAgentsApi", () => {
  beforeEach(() => {
    authorizedFetch.mockReset();
    respond({});
  });

  it("resolve envia a fala por POST", async () => {
    respond({ enabled: true, handled: true, speech: "ok", result: null, pending: null });
    const out = await resolveLocalAction("abre o spotify");
    expect(lastCall()).toEqual({
      path: "/local-agents/resolve",
      method: "POST",
      body: { text: "abre o spotify" },
    });
    expect(out.handled).toBe(true);
  });

  it("decisão inclui a fala só quando informada", async () => {
    await decideLocalPending("p 1", true, "confirma push");
    expect(lastCall()).toEqual({
      path: "/local-agents/pending/p%201/decision",
      method: "POST",
      body: { approve: true, spoken: "confirma push" },
    });
    await decideLocalPending("p1", false);
    expect(lastCall().body).toEqual({ approve: false });
  });

  it("lê a pendência e lista os agentes por GET", async () => {
    respond({ pending: null });
    await getLocalPending();
    expect(lastCall()).toMatchObject({ path: "/local-agents/pending", method: "GET" });
    respond({ enabled: true, agents: [], errors: {} });
    await listLocalAgents();
    expect(lastCall()).toMatchObject({ path: "/local-agents", method: "GET" });
  });

  it("503 vira LocalAgentsDisabledError", async () => {
    respond({ detail: "desligado" }, 503);
    await expect(resolveLocalAction("abre o spotify")).rejects.toBeInstanceOf(
      LocalAgentsDisabledError
    );
  });

  it("outros erros HTTP viram LocalAgentsApiError com status", async () => {
    respond({ detail: "falhou" }, 500);
    const error = await resolveLocalAction("x").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(LocalAgentsApiError);
    expect((error as LocalAgentsApiError).status).toBe(500);
    expect((error as LocalAgentsApiError).message).toBe("falhou");
  });
});
