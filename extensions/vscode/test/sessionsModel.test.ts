import { describe, expect, it } from "vitest";
import { detailLines, formatWhen, isDeliverable, safeLabel, sessionState, sessionTitle } from "../src/sessionsModel";
import { parseDetail, parseSummary } from "../src/studioApi";
import { detailBody, summary } from "./studioFixtures";

describe("sessionState", () => {
  it("rascunho, em andamento, falhou, aprovada e lançada", () => {
    const sm = (over: Record<string, unknown>) => parseSummary(summary(over));
    expect(sessionState(sm({ approved: false, last_round_status: "completed" }))).toBe("rascunho");
    expect(sessionState(sm({ approved: false, last_round_status: "running" }))).toBe("em andamento");
    expect(sessionState(sm({ approved: false, last_round_status: "failed" }))).toBe("falhou");
    expect(sessionState(sm({}))).toBe("aprovada");
    const launched = parseDetail(detailBody({ launch: { ide: "vscode", project_id: "p", confirmed_at: "2026-11-16T12:00:00Z" } }));
    expect(sessionState(sm({}), launched)).toBe("lançada");
  });

  it("só sessão aprovada é entregável", () => {
    expect(isDeliverable(parseSummary(summary({ approved: false })))).toBe(false);
    expect(isDeliverable(parseSummary(summary()))).toBe(true);
  });
});

describe("rótulos", () => {
  it("remove o prefixo do título e a sintaxe de ícone", () => {
    expect(sessionTitle({ title: "Estúdio: exportar $(sync) csv" })).toBe("exportar (sync) csv");
    expect(sessionTitle({ title: "   " })).toBe("Sessão sem título");
    expect(safeLabel("x".repeat(200), "-")).toHaveLength(81);
    expect(safeLabel("$$", "vazio")).toBe("vazio");
  });

  it("formatWhen devolve dd/mm hh:mm e tolera data inválida", () => {
    expect(formatWhen("2026-11-16T10:05:00")).toBe("16/11 10:05");
    expect(formatWhen("lixo")).toBe("data desconhecida");
  });

  it("detailLines resume sem texto de prompt", () => {
    const detail = parseDetail(detailBody({ launch: { ide: "vscode", project_id: "p", confirmed_at: "2026-11-16T12:00:00" } }));
    const lines = detailLines(detail);
    expect(lines[0]).toBe("Rodadas: 1");
    expect(lines).toContain("Prompt aprovado na rodada 1");
    expect(lines.some((line) => line.startsWith("Lançado (vscode) em 16/11 12:00"))).toBe(true);
    expect(lines.join("\n")).not.toContain("SENTINELA");
  });
});
