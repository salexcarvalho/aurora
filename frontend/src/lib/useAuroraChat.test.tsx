import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./auroraApi", () => ({
  auroraApi: { chat: vi.fn(), checkin: vi.fn(), getChatUpdates: vi.fn() },
}));

import { auroraApi } from "./auroraApi";
import { AURORA_CHAT_TIMEOUT_MS, AURORA_TIMEOUT_MESSAGE, useAuroraChat } from "./useAuroraChat";

const chat = auroraApi.chat as unknown as ReturnType<typeof vi.fn>;
const getChatUpdates = auroraApi.getChatUpdates as unknown as ReturnType<typeof vi.fn>;

const PLAN = {
  id: "12",
  titulo: "Plano",
  projeto: "p",
  status: "pending_approval",
  restricted: false,
  passos: ["a", "b", "c"],
  expires_at: null,
  expired: false,
};

function wrapper({ children }: Readonly<{ children: ReactNode }>) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const update = (id: number, runState: string, prUrl: string | null = null) => ({
  id,
  text: `Execução #3 ${runState}`,
  run_id: 3,
  run_state: runState,
  pr_url: prUrl,
  created_at: "2026-11-14T12:00:00Z",
});

async function startSession() {
  chat.mockResolvedValueOnce({
    session_id: "s1",
    reply: "Plano pronto.",
    tool_calls: [],
    plan_id: "12",
    plan: PLAN,
    cost: { usd: null, input_tokens: 0, output_tokens: 0, source: "api" },
  });
  const hook = renderHook(() => useAuroraChat(), { wrapper });
  await act(async () => {
    await hook.result.current.send("faça login");
  });
  return hook;
}

describe("useAuroraChat: plano e acompanhamento da execução", () => {
  beforeEach(() => {
    chat.mockReset();
    getChatUpdates.mockReset();
  });

  it("guarda o plano da resposta na mensagem da Aurora", async () => {
    const { result } = await startSession();
    const aurora = result.current.messages.find((m) => m.role === "aurora");
    expect(aurora?.plan).toEqual(PLAN);
    expect(getChatUpdates).not.toHaveBeenCalled();
  });

  it("não acompanha quando a decisão não despachou execução", async () => {
    const { result } = await startSession();
    act(() => result.current.trackPlanResult({ id: "12", status: "approved" }));
    await new Promise((r) => setTimeout(r, 30));
    expect(getChatUpdates).not.toHaveBeenCalled();
  });

  it("com run despachado, busca updates e anexa mensagem de sistema com o PR", async () => {
    getChatUpdates.mockResolvedValue({
      messages: [update(99, "done", "https://github.com/x/y/pull/1")],
    });
    const { result } = await startSession();
    act(() =>
      result.current.trackPlanResult({
        id: "12",
        status: "approved",
        run_id: "3",
        run_state: "dispatched",
      })
    );

    await waitFor(() => expect(result.current.messages.some((m) => m.system)).toBe(true));
    const sistema = result.current.messages.find((m) => m.system)!;
    expect(sistema).toMatchObject({
      id: "update-99",
      role: "aurora",
      url: "https://github.com/x/y/pull/1",
    });
    expect(getChatUpdates).toHaveBeenCalledWith("s1", 0);
  });

  it("não duplica a mesma atualização", async () => {
    getChatUpdates.mockResolvedValue({ messages: [update(5, "running")] });
    const { result } = await startSession();
    act(() =>
      result.current.trackPlanResult({
        id: "12",
        status: "approved",
        run_id: "3",
        run_state: "running",
      })
    );
    await waitFor(() => expect(result.current.messages.filter((m) => m.system)).toHaveLength(1));
    await act(async () => {
      await new Promise((r) => setTimeout(r, 30));
    });
    expect(result.current.messages.filter((m) => m.system)).toHaveLength(1);
  });

  it("para o polling quando a execução termina (done/error)", async () => {
    getChatUpdates.mockResolvedValue({ messages: [update(7, "error")] });
    const { result } = await startSession();
    act(() =>
      result.current.trackPlanResult({
        id: "12",
        status: "approved",
        run_id: "3",
        run_state: "running",
      })
    );
    await waitFor(() => expect(result.current.messages.some((m) => m.system)).toBe(true));
    const calls = getChatUpdates.mock.calls.length;
    await new Promise((r) => setTimeout(r, 50));
    expect(getChatUpdates.mock.calls.length).toBe(calls);
  });
});

describe("useAuroraChat: timeout", () => {
  beforeEach(() => {
    chat.mockReset();
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("aborta após o timeout, fala a mensagem curta e libera o estado pending", async () => {
    let signalSeen: AbortSignal | undefined;
    chat.mockImplementation(
      (_body: unknown, signal: AbortSignal) =>
        new Promise((_resolve, reject) => {
          signalSeen = signal;
          signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
        })
    );
    const onSpeak = vi.fn();
    const { result } = renderHook(() => useAuroraChat({ onSpeak }), { wrapper });

    act(() => {
      void result.current.send("demora muito", "voz");
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10);
    });
    expect(result.current.pending).toBe(true);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(AURORA_CHAT_TIMEOUT_MS);
    });

    expect(signalSeen?.aborted).toBe(true);
    expect(result.current.pending).toBe(false);
    expect(result.current.error).toBeNull();
    const last = result.current.messages[result.current.messages.length - 1];
    expect(last).toMatchObject({ role: "aurora", text: AURORA_TIMEOUT_MESSAGE });
    expect(onSpeak).toHaveBeenCalledWith(AURORA_TIMEOUT_MESSAGE, "voz");
  });

  it("resposta dentro do prazo não aborta nem mostra a mensagem de timeout", async () => {
    chat.mockResolvedValueOnce({
      session_id: "s1",
      reply: "ok",
      tool_calls: [],
      plan_id: null,
      plan: null,
    });
    const { result } = renderHook(() => useAuroraChat(), { wrapper });
    await act(async () => {
      await result.current.send("oi");
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(AURORA_CHAT_TIMEOUT_MS + 1000);
    });
    expect(result.current.messages.map((m) => m.text)).toEqual(["oi", "ok"]);
  });
});
