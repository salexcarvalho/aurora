import { describe, expect, it } from "vitest";
import { routesPanelToAurora, routesVoiceToAurora } from "./auroraRouting";
import { isProjectsQuery } from "./projectsIntent";
import { classifyVoiceCommand, normalizeVoiceInput } from "./voiceIntents";
import type { Agent } from "../types";

const agents = [
  { id: "bussola", name: "Bússola", role: "Estratégia", color: "slate", enabled: true, order: 1 },
  { id: "atlas", name: "Projetos", role: "Projetos e entregas", color: "blue", enabled: true, order: 2 },
] satisfies Agent[];

const LIST_PHRASES = [
  "Quais projetos eu tenho?",
  "quais projetos eu tenho",
  "Que projetos eu tenho no disco?",
  "quantos projetos eu tenho",
  "quais são os meus projetos",
  "lista meus projetos",
  "Liste os meus projetos",
  "mostra meus projetos",
  "mostre aí os meus projetos",
];

const UPDATE_PHRASES = [
  "atualiza meus projetos",
  "Atualize meus projetos",
  "atualizar os projetos",
  "atualiza a lista de projetos",
  "sincroniza meus projetos",
  "varre meus projetos",
  "escaneia os projetos",
];

const ORCA_PHRASES = [
  "projetos rodando no Orca",
  "quais projetos estão rodando agora?",
  "quais projetos eu tenho rodando no Orca",
  "quais sessões estão ativas",
  "quais worktrees estão ativas?",
  "Eu quero saber como que estão os meus projetos rodando aí no Orca.",
];

const NOT_PROJECTS_LIST = [
  "Projetos, como está o prazo?",
  "projetos",
  "abre o projeto ScoutManager",
  "como está o projeto Aurora",
  "o que eu tenho para hoje",
  "atualiza minha agenda",
  "lista minhas tarefas",
];

const detect = (phrase: string) => isProjectsQuery(normalizeVoiceInput(phrase).normalized);

describe("isProjectsQuery", () => {
  it.each(LIST_PHRASES)("lista: %s", (phrase) => {
    expect(detect(phrase)).toBe(true);
  });

  it.each(UPDATE_PHRASES)("atualização: %s", (phrase) => {
    expect(detect(phrase)).toBe(true);
  });

  it.each(ORCA_PHRASES)("a intenção do Orca vence: %s", (phrase) => {
    expect(detect(phrase)).toBe(false);
  });

  it.each(NOT_PROJECTS_LIST)("não casa: %s", (phrase) => {
    expect(detect(phrase)).toBe(false);
  });

  it("ignora acento e caixa", () => {
    expect(isProjectsQuery("quais sao os meus projetos")).toBe(true);
    expect(detect("QUAIS PROJETOS EU TENHO")).toBe(true);
  });

  it("não sofre backtracking com entrada longa sem projetos", () => {
    const started = Date.now();
    expect(isProjectsQuery(`atualiza ${"a ".repeat(5000)}`)).toBe(false);
    expect(isProjectsQuery(`quais projetos ${"b ".repeat(5000)}`)).toBe(false);
    expect(Date.now() - started).toBeLessThan(500);
  });
});

describe("projetos vão para a Aurora antes do casamento de agente (AC24)", () => {
  it.each([...LIST_PHRASES, ...UPDATE_PHRASES])("%s", (phrase) => {
    const intent = classifyVoiceCommand(phrase, agents);
    expect(intent.kind).toBe("none");
    expect(routesVoiceToAurora(intent)).toBe(true);
    expect(routesPanelToAurora(intent)).toBe(true);
  });

  it("vence o agente em foco (follow-up por voz continua na Aurora)", () => {
    const intent = classifyVoiceCommand("quais projetos eu tenho", agents, "atlas");
    expect(routesVoiceToAurora(intent)).toBe(true);
  });

  it.each(ORCA_PHRASES)("Orca continua indo à Aurora (consulta real): %s", (phrase) => {
    const intent = classifyVoiceCommand(phrase, agents);
    expect(routesVoiceToAurora(intent)).toBe(true);
  });

  it("não sequestra a chamada ao especialista Projetos", () => {
    expect(classifyVoiceCommand("Projetos, como está o prazo?", agents)).toMatchObject({
      kind: "briefing",
      targetAgentId: "atlas",
    });
  });
});
