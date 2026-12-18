import { describe, expect, it } from "vitest";
import { AuthError } from "../src/auth";
import { BaseUrlError } from "../src/baseUrl";
import { HttpError } from "../src/http";
import { CMD_LOGIN, CMD_RECONNECT, CMD_SHOW_LOG, describeError, isOfflineError, safeDisplayName, statusView } from "../src/status";

describe("statusView", () => {
  it("conectado mostra o nome; sem sessão convida a entrar; offline permite tentar de novo", () => {
    expect(statusView({ kind: "connected", name: "Usuário" })).toMatchObject({
      text: "$(account) Aurora: Usuário",
      command: CMD_SHOW_LOG,
    });
    expect(statusView({ kind: "signed_out" }).command).toBe(CMD_LOGIN);
    expect(statusView({ kind: "offline" }).command).toBe(CMD_RECONNECT);
    expect(statusView({ kind: "connecting" }).text).toContain("conectando");
  });
});

describe("safeDisplayName", () => {
  it("remove sintaxe de ícone, normaliza espaços e limita o tamanho", () => {
    expect(safeDisplayName("A $(sync~spin) B")).toBe("A (sync~spin) B");
    expect(safeDisplayName("  Ana   Maria ")).toBe("Ana Maria");
    expect(safeDisplayName("x".repeat(60))).toHaveLength(41);
    expect(safeDisplayName("   ")).toBe("usuário");
  });

  it.each(["$$((error)", "$$$(((x)", "$$(", "$(  $(a)"])("não deixa sobrar sintaxe de ícone após a limpeza: %s", (raw) => {
    expect(safeDisplayName(raw)).not.toContain("$");
  });

  it("$$((error) não vira $(error)", () => {
    expect(safeDisplayName("$$((error)")).toBe("((error)");
  });
});

describe("describeError", () => {
  it("devolve mensagens acionáveis sem vazar detalhe interno", () => {
    expect(describeError(new AuthError("invalid_credentials"))).toContain("inválidos");
    expect(describeError(new HttpError("network"))).toContain("aurora.baseUrl");
    expect(describeError(new BaseUrlError("segredo"))).not.toContain("segredo");
    expect(describeError(new Error("token=abc123"))).not.toContain("abc123");
  });

  it("isOfflineError só vale para rede e timeout", () => {
    expect(isOfflineError(new HttpError("network"))).toBe(true);
    expect(isOfflineError(new HttpError("timeout"))).toBe(true);
    expect(isOfflineError(new HttpError("bad_base_url"))).toBe(false);
    expect(isOfflineError(new AuthError("signed_out"))).toBe(false);
  });
});
