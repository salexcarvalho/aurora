import { describe, it, expect } from "vitest";
import { agentTheme } from "./agentColors";

describe("agentTheme", () => {
  it("retorna o tema da cor conhecida", () => {
    expect(agentTheme("red-gold").gradient).toContain("red-600");
  });
  it("cai no fallback para cor desconhecida", () => {
    expect(agentTheme("inexistente").gradient).toContain("slate");
  });
});
