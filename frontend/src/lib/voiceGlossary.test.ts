import { afterEach, describe, expect, it } from "vitest";
import { normalizeVoiceInput, saveCustomVoiceGlossary } from "./voiceGlossary";

afterEach(() => saveCustomVoiceGlossary([]));

describe("glossário central de voz", () => {
  it("preserva a transcrição original e separa normalização e entidades", () => {
    const result = normalizeVoiceInput("Hervis, abra o Obra aí no Cloud Code");
    expect(result.original).toBe("Hervis, abra o Obra aí no Cloud Code");
    expect(result.normalized).toContain("aurora");
    expect(result.normalized).toContain("obra.i");
    expect(result.normalized).toContain("cloud code");
    expect(result.entities.map((entity) => entity.canonical)).toEqual(
      expect.arrayContaining(["aurora", "obra.i", "cloud code"])
    );
  });

  it("aceita aliases editáveis sem alterar o padrão versionado", () => {
    saveCustomVoiceGlossary([{ canonical: "Projeto Atlas", variants: ["projeto atrás"] }]);
    const result = normalizeVoiceInput("abra o projeto atrás");
    expect(result.normalized).toContain("projeto atlas");
    expect(result.entities[0]?.canonical).toBe("Projeto Atlas");
  });

  it("corrige flexão inicial e desambigua Claude Code de Cloud Code em enumeração", () => {
    const result = normalizeVoiceInput("Aurora, Abro Codex, Cloud Code e Cloud Code.");

    expect(result.original).toBe("Aurora, Abro Codex, Cloud Code e Cloud Code.");
    expect(result.normalized).toBe("aurora abra codex claude code e cloud code.");
    expect(result.entities.map((entity) => entity.canonical)).toEqual(
      expect.arrayContaining(["aurora", "codex", "claude code", "cloud code"])
    );
  });

  it("corrige variante fonética de abrir antes do Visual Studio Code", () => {
    const result = normalizeVoiceInput("Aurora, Abeiro Visual Studio Code no Ubuntu.");

    expect(result.original).toBe("Aurora, Abeiro Visual Studio Code no Ubuntu.");
    expect(result.normalized).toContain("aurora abra visual studio code no ubuntu");
  });
});
