import { describe, expect, it, vi } from "vitest";
import { createSseParser, type SseMessage } from "./sseClient";

function collect() {
  const messages: SseMessage[] = [];
  return { messages, push: createSseParser((message) => messages.push(message)) };
}

describe("createSseParser", () => {
  it("lê evento, id e data (CRLF do sse-starlette) e ignora pings", () => {
    const { messages, push } = collect();
    push(": ping - 2026\r\n\r\n");
    push('id: 7\r\nevent: studio.round_started\r\ndata: {"round_id":"r1"}\r\n\r\n');
    expect(messages).toEqual([
      { event: "studio.round_started", id: "7", data: '{"round_id":"r1"}' },
    ]);
  });

  it("junta data de várias linhas e usa 'message' sem event", () => {
    const { messages, push } = collect();
    push("data: a\ndata: b\n\n");
    expect(messages).toEqual([{ event: "message", id: null, data: "a\nb" }]);
  });

  it("aceita chunks partidos no meio da linha e no meio do CRLF", () => {
    const { messages, push } = collect();
    push("event: studio.round_com");
    push("pleted\r");
    push('\ndata: {"a":1}\r');
    push("\n\r");
    push("\n");
    expect(messages).toEqual([{ event: "studio.round_completed", id: null, data: '{"a":1}' }]);
  });

  it("não emite bloco sem data", () => {
    const onMessage = vi.fn();
    createSseParser(onMessage)("event: x\n\n");
    expect(onMessage).not.toHaveBeenCalled();
  });
});
