// Testa o consumo do SSE do briefing: sequência de agentes, modo da rodada,
// conclusão e erro.
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useBriefingStream } from "./useBriefingStream";

vi.mock("./api", () => ({
  authorizedFetch: (_path: string, init?: RequestInit) => fetch("/api/mock", init),
  api: {
    runBriefing: vi.fn(() => Promise.resolve({ briefing_id: "b1", status: "running" })),
    getBriefing: vi.fn(),
  },
}));

import { api } from "./api";

function sseResponse(chunks: string[]) {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  return { ok: true, status: 200, body };
}

afterEach(() => {
  window.sessionStorage.clear();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("useBriefingStream", () => {
  it("rodada de feedback: agentes em sequência, sem consolidação, modo exposto", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          sseResponse([
            'event: agent\ndata: {"agent_id":"atlas","order":1,"status":"OK","summary":"Sem tarefas.","suggested_actions":[]}\n\n',
            'event: agent\ndata: {"agent_id":"acervo","order":2,"status":"OK","summary":"Uma tarefa em andamento.","suggested_actions":[]}\n\n',
            'event: done\ndata: {"report_id":"r1"}\n\n',
          ])
        )
    );

    const { result } = renderHook(() => useBriefingStream());
    await act(async () => {
      await result.current.start("Aurora, dê um feedback", undefined, "feedback");
    });

    await waitFor(() => expect(result.current.state).toBe("completed"));
    expect(api.runBriefing).toHaveBeenCalledWith(
      "Aurora, dê um feedback",
      undefined,
      "feedback",
      []
    );
    expect(result.current.mode).toBe("feedback");
    // ordem preservada e cada agente uma única vez
    expect(result.current.messages.map((m) => m.agent_id)).toEqual(["atlas", "acervo"]);
    expect(result.current.consolidation).toBeNull();
    expect(result.current.reportId).toBe("r1");
  });

  it("protocolo completo continua com consolidação (regressão)", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          sseResponse([
            'event: agent\ndata: {"agent_id":"acervo","order":2,"status":"OK","summary":"OK.","suggested_actions":[]}\n\n',
            'event: consolidation\ndata: {"consolidation":"1. Prioridade"}\n\n',
            'event: done\ndata: {"report_id":"r2"}\n\n',
          ])
        )
    );

    const { result } = renderHook(() => useBriefingStream());
    await act(async () => {
      await result.current.start("bom dia");
    });

    await waitFor(() => expect(result.current.state).toBe("completed"));
    expect(result.current.mode).toBe("full");
    expect(result.current.consolidation).toBe("1. Prioridade");
  });

  it("reconecta com o último event id e não duplica agente", async () => {
    vi.mocked(api.getBriefing).mockResolvedValueOnce({
      id: "b1",
      status: "running",
      mode: "full",
      checkpoint: "agent:acervo",
      attempt_count: 1,
      last_event_sequence: 1,
      error_type: null,
      user_command: "bom dia",
      consolidation: null,
      report_id: null,
      messages: [
        {
          agent_id: "acervo",
          order: 2,
          status: "OK",
          summary: "Checkpoint salvo.",
          suggested_actions: [],
          duration_ms: 10,
          error_type: null,
        },
      ],
    });
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        sseResponse([
          'id: 1\nevent: agent\ndata: {"agent_id":"acervo","order":2,"status":"OK","summary":"Checkpoint salvo.","suggested_actions":[],"duration_ms":10,"error_type":null}\n\n',
        ])
      )
      .mockResolvedValueOnce(sseResponse(['id: 2\nevent: done\ndata: {"report_id":"r2"}\n\n']));
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => useBriefingStream());
    await act(async () => {
      await result.current.start("bom dia");
    });

    expect(result.current.state).toBe("completed");
    expect(result.current.messages).toHaveLength(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[1][1]?.headers).toEqual({ "Last-Event-ID": "1" });
  });

  it("erro de stream marca estado de erro sem travar", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 500, body: null }));

    const { result } = renderHook(() => useBriefingStream());
    await act(async () => {
      await result.current.start("Aurora, dê um feedback", undefined, "feedback");
    });

    await waitFor(() => expect(result.current.state).toBe("error"));
  });

  it("evento de erro do backend encerra a rodada com estado de erro", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(sseResponse(['event: error\ndata: {"message":"falhou"}\n\n']))
    );

    const { result } = renderHook(() => useBriefingStream());
    await act(async () => {
      await result.current.start("Aurora, dê um feedback", undefined, "feedback");
    });

    await waitFor(() => expect(result.current.state).toBe("error"));
  });
});
