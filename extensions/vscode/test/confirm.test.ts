import { describe, expect, it } from "vitest";
import { buildConfirmation, CONFIRM_LABEL } from "../src/confirm";
import type { LaunchPreview } from "../src/studioApi";

const base: LaunchPreview = {
  launchHash: "h".repeat(32),
  projectName: "Bússola",
  promptHash: "0123456789abcdef0123456789abcdef",
  promptLen: 1234,
  command: null,
  prohibitions: ["Nada é enviado: você revisa e aperta Enter.", "Sem push, PR, merge, deploy ou exclusão."],
  warnings: [],
  executionEnabled: true,
};

describe("buildConfirmation (D-05)", () => {
  it("mostra projeto, destino, tamanho, hash curto e proibições", () => {
    const model = buildConfirmation(base);
    expect(model.confirmLabel).toBe(CONFIRM_LABEL);
    expect(model.message).toContain("Claude Code desta janela");
    for (const part of ["Projeto: Bússola", "Destino:", "1234 caracteres", "hash 0123456789ab", "Proibições:", "- Sem push"]) {
      expect(model.detail).toContain(part);
    }
    expect(model.detail).not.toContain("0123456789abcdef0123");
    expect(model.detail).toContain("Nada é enviado");
  });

  it("projeto Corp mostra o comando da esteira; avisos aparecem", () => {
    const model = buildConfirmation({ ...base, command: "/corp-work-item 2048", warnings: ["Prompt sem modo Corp."] });
    expect(model.detail).toContain("Comando inicial: /corp-work-item 2048");
    expect(model.detail).toContain("Avisos:\n- Prompt sem modo Corp.");
  });

  it("limpa quebras e limita linhas longas vindas do backend", () => {
    const model = buildConfirmation({ ...base, warnings: [`a\n\n${"x".repeat(500)}`] });
    expect(model.detail).toContain(`- a ${"x".repeat(298)}…`);
    expect(model.detail).not.toContain("x".repeat(400));
  });
});
