import { describe, expect, it } from "vitest";
import { FIRST_CHUNK_CHARS, MAX_CHUNK_CHARS, splitSpeechChunks } from "./speechChunks";

describe("splitSpeechChunks", () => {
  it("devolve vazio para texto em branco e uma frase como um único trecho", () => {
    expect(splitSpeechChunks("   ")).toEqual([]);
    expect(splitSpeechChunks("Bom dia, Usuário.")).toEqual(["Bom dia, Usuário."]);
  });

  it("quebra em . ! ? ; mantendo a pontuação e a ordem", () => {
    const text =
      "Você tem três tarefas hoje. Quer que eu comece pela primeira? Perfeito! Vou iniciar agora; aguarde um instante.";
    expect(splitSpeechChunks(text)).toEqual([
      "Você tem três tarefas hoje.",
      "Quer que eu comece pela primeira?",
      "Perfeito! Vou iniciar agora; aguarde um instante.",
    ]);
  });

  it("não quebra decimais nem abreviações coladas e junta frases muito curtas", () => {
    expect(splitSpeechChunks("O valor é 3.5 milhões hoje.")).toEqual([
      "O valor é 3.5 milhões hoje.",
    ]);
    expect(splitSpeechChunks("Ok. Vamos começar a análise do projeto agora.")).toEqual([
      "Ok. Vamos começar a análise do projeto agora.",
    ]);
  });

  it("quebra frases longas perto de 120 caracteres, em espaço ou vírgula", () => {
    const long = Array.from({ length: 60 }, (_, i) => `palavra${i}`).join(" ") + ".";
    const chunks = splitSpeechChunks(long);
    expect(chunks.length).toBeGreaterThan(1);
    for (const chunk of chunks) expect(chunk.length).toBeLessThanOrEqual(MAX_CHUNK_CHARS);
    expect(chunks.join(" ")).toBe(long);
  });

  it("corta no limite quando não há espaço", () => {
    const chunks = splitSpeechChunks("a".repeat(400));
    expect(chunks.map((c) => c.length)).toEqual([60, 60, 120, 120, 40]);
  });

  it("fatia em trechos pequenos o bastante para o Kokoro em CPU sintetizar rápido", () => {
    expect(FIRST_CHUNK_CHARS).toBeLessThanOrEqual(60);
    expect(MAX_CHUNK_CHARS).toBeLessThanOrEqual(120);
  });

  it("não trava em texto longo com muitos espaços ou pontuação repetida", () => {
    const hostile = `${" ".repeat(50_000)}a${"!".repeat(50_000)}`;
    const started = performance.now();
    splitSpeechChunks(hostile);
    expect(performance.now() - started).toBeLessThan(1000);
  });

  it("mantém o 1º trecho curto para o primeiro áudio sair rápido", () => {
    const text =
      "Você tem três reuniões hoje, a primeira começa às nove com o time de produto e a segunda logo depois do almoço com o cliente. Quer que eu resuma?";
    const chunks = splitSpeechChunks(text);
    expect(chunks[0].length).toBeLessThanOrEqual(FIRST_CHUNK_CHARS);
    expect(chunks.join(" ")).toBe(text);
    for (const chunk of chunks) expect(chunk.length).toBeLessThanOrEqual(MAX_CHUNK_CHARS);
  });
});
