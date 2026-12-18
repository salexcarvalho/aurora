import { describe, expect, it } from "vitest";
import { inferProject, isCorp, normalizeName, orderedProjects } from "../src/projects";
import type { LaunchOptions, LaunchProject } from "../src/studioApi";

const p = (id: string, name: string, group: string | null = "pessoal"): LaunchProject => ({ id, name, group, restricted: false });

describe("normalizeName", () => {
  it("ignora caixa, acento e pontuação", () => {
    expect(normalizeName("Bússola API-2")).toBe("bussolaapi2");
    expect(normalizeName("---")).toBe("");
  });
});

describe("inferProject", () => {
  const catalog = [p("bussola", "Bússola"), p("portal-api", "Portal API", "corp"), p("outro", "Outro")];

  it("casa a pasta aberta com id ou nome do catálogo", () => {
    expect(inferProject(["Bussola"], catalog)?.id).toBe("bussola");
    expect(inferProject(["portal_api"], catalog)?.id).toBe("portal-api");
    expect(inferProject(["x", "OUTRO"], catalog)?.id).toBe("outro");
  });

  it("sem casamento ou ambíguo: não adivinha", () => {
    expect(inferProject(["desconhecida"], catalog)).toBeUndefined();
    expect(inferProject([], catalog)).toBeUndefined();
    expect(inferProject(["bussola", "outro"], catalog)).toBeUndefined();
    expect(inferProject(["a"], [p("a", "A"), p("A", "Dois")])).toBeUndefined();
  });
});

describe("orderedProjects e isCorp", () => {
  it("projeto da sessão, sugeridos e catálogo, sem repetir", () => {
    const [a, b, c] = [p("a", "A"), p("b", "B"), p("c", "C")];
    const options = { currentProject: b, suggested: [c, b], projects: [a, b, c] } as unknown as LaunchOptions;
    expect(orderedProjects(options).map((item) => item.id)).toEqual(["b", "c", "a"]);
  });

  it("reconhece o grupo corp sem diferenciar caixa", () => {
    expect(isCorp(p("m", "M", "Corp"))).toBe(true);
    expect(isCorp(p("m", "M", null))).toBe(false);
  });
});
