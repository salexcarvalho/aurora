import { describe, expect, it } from "vitest";
import { SafeLogger } from "../src/log";

function capture(): { lines: string[]; log: SafeLogger } {
  const lines: string[] = [];
  const log = new SafeLogger({ appendLine: (line) => lines.push(line) }, () => new Date("2026-11-16T10:00:00Z"));
  return { lines, log };
}

describe("SafeLogger", () => {
  it("registra evento e campos escalares seguros", () => {
    const { lines, log } = capture();
    log.info("auth.login.ok", { status: 200, durationMs: 12.7, offline: false, remote: "wsl", vscode: "1.146.0" });
    expect(lines).toEqual([
      "2026-11-16T10:00:00.000Z auth.login.ok status=200 durationMs=12 offline=false remote=wsl vscode=1.146.0",
    ]);
  });

  it("omite strings que não sejam identificadores curtos (token, texto livre, URL)", () => {
    const { lines, log } = capture();
    const jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.assinatura";
    log.info("x", { a: jwt, b: "texto com espaços e acentuação", c: "http://127.0.0.1:8091/api", d: "a".repeat(40) });
    expect(lines[0]).toBe("2026-11-16T10:00:00.000Z x a=[omitido] b=[omitido] c=[omitido] d=[omitido]");
    expect(lines[0]).not.toContain("eyJ");
  });

  it("troca código de evento inválido e ignora chaves inválidas e undefined", () => {
    const { lines, log } = capture();
    log.info("evento com texto livre", { "chave ruim": 1, ok: undefined, n: Number.NaN });
    expect(lines[0]).toBe("2026-11-16T10:00:00.000Z [omitido] n=[omitido]");
  });
});
