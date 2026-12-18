import { describe, expect, it, vi } from "vitest";
import {
  ECHO_GRACE_MS,
  decideApproval,
  fetchOpenPending,
  hasLocalAgentToolCall,
  msUntilExpiry,
  planPendingTurn,
  triesLocalFirst,
  tryResolveLocal,
} from "./localAgentFlow";
import {
  LocalAgentsApiError,
  LocalAgentsDisabledError,
  type LocalPending,
  type LocalResolveResponse,
} from "./localAgentsApi";

const PENDING: LocalPending = {
  id: "p1",
  agent: "chrome",
  verb: "page.click",
  preview: "Clicar no botão Aprovar",
  speech: "Vou clicar em Aprovar. Posso executar?",
  expires_at: "2026-11-15T12:00:60Z",
  requires_phrase: null,
};

function resolved(patch: Partial<LocalResolveResponse>): LocalResolveResponse {
  return {
    enabled: true,
    handled: true,
    speech: "Abri o Spotify.",
    result: null,
    pending: null,
    ...patch,
  };
}

describe("tryResolveLocal", () => {
  it("handled devolve fala e pendência", async () => {
    const out = await tryResolveLocal("x", async () => resolved({ pending: PENDING }));
    expect(out).toEqual({ status: "handled", speech: "Abri o Spotify.", pending: PENDING });
  });

  it("handled=false cai no comportamento antigo sem marcar desligado", async () => {
    const out = await tryResolveLocal("x", async () => resolved({ handled: false }));
    expect(out).toEqual({ status: "fallback", disabled: false });
  });

  it("503 marca desligado", async () => {
    const out = await tryResolveLocal("x", () => Promise.reject(new LocalAgentsDisabledError()));
    expect(out).toEqual({ status: "fallback", disabled: true });
  });

  it("erro qualquer cai no fallback sem marcar desligado", async () => {
    const out = await tryResolveLocal("x", () => Promise.reject(new Error("rede")));
    expect(out).toEqual({ status: "fallback", disabled: false });
  });

  it("enabled=false marca desligado", async () => {
    const out = await tryResolveLocal("x", async () => resolved({ enabled: false }));
    expect(out).toEqual({ status: "fallback", disabled: true });
  });
});

describe("triesLocalFirst", () => {
  it("só localAgent, openApp e readScreen tentam o backend primeiro", () => {
    expect(["localAgent", "openApp", "readScreen"].every(triesLocalFirst)).toBe(true);
    expect(["openUrl", "none", "briefing", "tasks", "browser"].some(triesLocalFirst)).toBe(false);
  });
});

describe("decideApproval", () => {
  it("state pending mantém o cartão (frase específica exigida)", async () => {
    const decider = vi.fn().mockResolvedValue({
      state: "pending",
      speech: "Diga: confirma push.",
      result: null,
      pending: { ...PENDING, requires_phrase: "confirma push" },
    });
    const out = await decideApproval(PENDING, true, "confirma", decider);
    expect(decider).toHaveBeenCalledWith("p1", true, "confirma");
    expect(out.pending?.requires_phrase).toBe("confirma push");
    expect(out.speech).toBe("Diga: confirma push.");
  });

  it.each(["executed", "denied", "expired"] as const)(
    "state %s limpa a pendência",
    async (state) => {
      const decider = vi
        .fn()
        .mockResolvedValue({ state, speech: "ok", result: null, pending: null });
      const out = await decideApproval(PENDING, false, undefined, decider);
      expect(out.pending).toBeNull();
      expect(out.state).toBe(state);
    }
  );

  it("404/410 encerra a pendência", async () => {
    const decider = vi.fn().mockRejectedValue(new LocalAgentsApiError("x", 410));
    const out = await decideApproval(PENDING, true, undefined, decider);
    expect(out.pending).toBeNull();
  });

  it("erro de rede mantém a pendência e orienta usar os botões", async () => {
    const decider = vi.fn().mockRejectedValue(new Error("rede"));
    const out = await decideApproval(PENDING, true, "sim", decider);
    expect(out.pending).toEqual(PENDING);
    expect(out.state).toBe("error");
    expect(out.speech).toMatch(/botões/);
  });

  it("sem fala do backend usa texto honesto por estado", async () => {
    const decider = vi.fn().mockResolvedValue({
      state: "denied",
      speech: "",
      result: null,
      pending: null,
    });
    const out = await decideApproval(PENDING, false, undefined, decider);
    expect(out.speech).toMatch(/Nada foi executado/);
  });
});

describe("planPendingTurn", () => {
  const ctx = { lastSpoken: PENDING.speech };

  it("confirma/sim aprovam; cancela/não negam", () => {
    expect(planPendingTurn("confirma", ctx)).toEqual({ kind: "decide", approve: true });
    expect(planPendingTurn("sim", ctx)).toEqual({ kind: "decide", approve: true });
    expect(planPendingTurn("cancela", ctx)).toEqual({ kind: "decide", approve: false });
    expect(planPendingTurn("não", ctx)).toEqual({ kind: "decide", approve: false });
  });

  it("outra fala cancela a pendência e segue o fluxo normal", () => {
    expect(planPendingTurn("abre o spotify", ctx)).toEqual({ kind: "cancel" });
    expect(planPendingTurn("pode abrir o chrome", ctx)).toEqual({ kind: "cancel" });
  });

  it("eco do TTS é ignorado (não aprova nem cancela)", () => {
    expect(planPendingTurn(PENDING.speech, ctx)).toEqual({ kind: "ignore" });
    expect(planPendingTurn("Vou clicar em Aprovar. Posso executar?", ctx)).toEqual({
      kind: "ignore",
    });
  });

  it("qualquer trecho da fala da Aurora é eco, mesmo de uma palavra", () => {
    for (const trecho of ["aprovar", "Posso executar?", "clicar em Aprovar", "executar"]) {
      expect(planPendingTurn(trecho, ctx)).toEqual({ kind: "ignore" });
    }
  });

  it("transcrição dentro da janela de graça após o TTS é ignorada; depois dela, vale", () => {
    const ended = 1_000_000;
    const inside = { ...ctx, speechEndedAt: ended, now: ended + ECHO_GRACE_MS - 1 };
    const after = { ...ctx, speechEndedAt: ended, now: ended + ECHO_GRACE_MS };
    expect(planPendingTurn("confirma", inside)).toEqual({ kind: "ignore" });
    expect(planPendingTurn("abre o spotify", inside)).toEqual({ kind: "ignore" });
    expect(planPendingTurn("confirma", after)).toEqual({ kind: "decide", approve: true });
  });

  it("durante o TTS a janela de aprovação está fechada", () => {
    expect(planPendingTurn("confirma", { ...ctx, speaking: true })).toEqual({ kind: "ignore" });
  });
});

describe("utilidades", () => {
  it("msUntilExpiry", () => {
    const base = Date.parse("2026-11-15T12:00:00Z");
    const pending = { ...PENDING, expires_at: "2026-11-15T12:01:00Z" };
    expect(msUntilExpiry(pending, base)).toBe(60_000);
    expect(msUntilExpiry(pending, base + 120_000)).toBe(0);
    expect(msUntilExpiry({ ...PENDING, expires_at: "lixo" }, base)).toBeNull();
  });

  it("hasLocalAgentToolCall", () => {
    expect(hasLocalAgentToolCall([{ name: "agenda" }, { name: "agente_local" }])).toBe(true);
    expect(hasLocalAgentToolCall([{ name: "agenda" }])).toBe(false);
    expect(hasLocalAgentToolCall(undefined)).toBe(false);
  });

  it("fetchOpenPending nunca lança", async () => {
    expect(await fetchOpenPending(async () => ({ pending: PENDING }))).toEqual(PENDING);
    expect(await fetchOpenPending(() => Promise.reject(new Error("x")))).toBeNull();
  });
});
