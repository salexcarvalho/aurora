import { describe, expect, it } from "vitest";
import type { AuroraSessionDetail } from "../../types/aurora";
import type { StudioLaunchOptions, StudioLaunchProject } from "../../types/estudio";
import {
  EMPTY_CHOICE,
  ideBlockReason,
  isCorp,
  launchBlockReason,
  parseUsId,
  resolveSelection,
  runIsActive,
  runOfTask,
  runStateLabel,
  spanLabel,
  usIdBlockReason,
  vscodeTargetLabel,
} from "./launchModel";

const PERSONAL: StudioLaunchProject = {
  id: "p",
  name: "Pessoal",
  group: "pessoal",
  restricted: false,
  default_ide: "orca",
  orca_available: true,
  orca_reason: null,
};
const CORP: StudioLaunchProject = {
  ...PERSONAL,
  id: "m",
  name: "Corp",
  group: "Corp",
  restricted: true,
  default_ide: "vscode",
  orca_available: false,
  orca_reason: "projeto restrito (R3)",
};

function options(overrides: Partial<StudioLaunchOptions> = {}): StudioLaunchOptions {
  return {
    project: null,
    suggested_projects: [],
    projects: [PERSONAL, CORP],
    default_ide: null,
    ides: { orca: { available: true }, vscode: { available: false, reason: "depois" } },
    requires_us_id: false,
    us_candidates: [],
    execution_enabled: true,
    use_speckit: true,
    approved_corp: false,
    prompt_hash: "h",
    ...overrides,
  };
}

describe("resolveSelection", () => {
  it("usa o projeto da sessão, depois o primeiro sugerido, e a IDE padrão do projeto", () => {
    expect(resolveSelection(options({ project: CORP }), EMPTY_CHOICE)).toMatchObject({
      projectId: "m",
      ide: "vscode",
    });
    expect(
      resolveSelection(options({ suggested_projects: [PERSONAL] }), EMPTY_CHOICE)
    ).toMatchObject({
      projectId: "p",
      ide: "orca",
    });
    expect(resolveSelection(options(), EMPTY_CHOICE)).toMatchObject({
      projectId: "",
      project: null,
      ide: null,
    });
  });

  it("a escolha do usuário vence o padrão; Spec Kit nunca vale em projeto Corp", () => {
    const picked = resolveSelection(options(), { ...EMPTY_CHOICE, projectId: "p" });
    expect(picked.speckit).toBe(true);
    expect(
      resolveSelection(options(), { ...EMPTY_CHOICE, projectId: "p", speckit: false }).speckit
    ).toBe(false);
    expect(
      resolveSelection(options(), { ...EMPTY_CHOICE, projectId: "m", speckit: true }).speckit
    ).toBe(false);
  });
});

describe("bloqueios de lançamento", () => {
  it("Orca recusado em projeto restrito; VS Code indisponível nesta fase", () => {
    expect(ideBlockReason(options(), CORP, "orca")).toBe("projeto restrito (R3)");
    expect(ideBlockReason(options(), PERSONAL, "orca")).toBeNull();
    expect(ideBlockReason(options(), PERSONAL, "vscode")).toBe("depois");
    expect(isCorp(CORP)).toBe(true);
    expect(isCorp(null)).toBe(false);
  });

  it("pede projeto e IDE antes de liberar a prévia", () => {
    const selection = (projectId: string) =>
      resolveSelection(options(), { ...EMPTY_CHOICE, projectId });
    expect(launchBlockReason(options(), selection(""))).toBe("Escolha o projeto.");
    expect(launchBlockReason(options(), selection("p"))).toBeNull();
    expect(launchBlockReason(options(), selection("m"))).toBe("depois");
    const orcaOnCorp = {
      ...resolveSelection(options(), EMPTY_CHOICE),
      projectId: "m",
      project: CORP,
      ide: "orca" as const,
    };
    expect(launchBlockReason(options(), orcaOnCorp)).toBe("projeto restrito (R3)");
    const noIde = { ...resolveSelection(options(), EMPTY_CHOICE), project: PERSONAL, ide: null };
    expect(launchBlockReason(options(), noIde)).toBe("Escolha a IDE.");
  });
});

describe("VS Code e esteira Corp", () => {
  const vscodeOptions = options({
    ides: { orca: { available: true }, vscode: { available: true } },
  });

  it("valida o ID da US: só dígitos, de 1 a 99999999", () => {
    expect(parseUsId("2048")).toBe(2048);
    expect(parseUsId(" 7 ")).toBe(7);
    for (const bad of ["", "0", "abc", "12a", "-3", "1.5", "123456789", "１２"]) {
      expect(parseUsId(bad)).toBeNull();
    }
  });

  it("Corp liga o workspace por padrão e só ali lê o ID; fora dele o ID é ignorado", () => {
    const corp = resolveSelection(vscodeOptions, {
      ...EMPTY_CHOICE,
      projectId: "m",
      usText: "2048",
    });
    expect(corp).toMatchObject({ ide: "vscode", workspace: true, usId: 2048 });
    const personal = resolveSelection(vscodeOptions, {
      ...EMPTY_CHOICE,
      projectId: "p",
      ide: "vscode",
      usText: "2048",
    });
    expect(personal).toMatchObject({ workspace: false, usId: null });
    expect(
      resolveSelection(vscodeOptions, { ...EMPTY_CHOICE, projectId: "m", workspace: false })
        .workspace
    ).toBe(false);
  });

  it("Corp no VS Code exige ID válido ou 'informar depois'; outros casos não exigem", () => {
    const pick = (patch: Partial<typeof EMPTY_CHOICE>) =>
      resolveSelection(vscodeOptions, { ...EMPTY_CHOICE, projectId: "m", ...patch });
    expect(launchBlockReason(vscodeOptions, pick({}))).toMatch(/Informe o ID da US/);
    expect(launchBlockReason(vscodeOptions, pick({ usText: "abc" }))).toMatch(/ID da US inválido/);
    expect(launchBlockReason(vscodeOptions, pick({ usText: "2048" }))).toBeNull();
    expect(launchBlockReason(vscodeOptions, pick({ usLater: true }))).toBeNull();
    const personal = resolveSelection(vscodeOptions, {
      ...EMPTY_CHOICE,
      projectId: "p",
      ide: "vscode",
    });
    expect(usIdBlockReason(personal)).toBeNull();
    expect(
      usIdBlockReason(
        resolveSelection(vscodeOptions, { ...EMPTY_CHOICE, projectId: "m", ide: "orca" })
      )
    ).toBeNull();
  });

  it("descreve onde o VS Code abriu", () => {
    expect(vscodeTargetLabel("workspace", "x.code-workspace")).toBe("workspace x.code-workspace");
    expect(vscodeTargetLabel("folder", null)).toBe("a pasta do projeto");
    expect(vscodeTargetLabel("workspace", null)).toBe("a pasta do projeto");
  });
});

describe("acompanhamento do run", () => {
  const detail = {
    runs: [
      { id: "1", session_task_id: "t1", state: "error" },
      { id: "2", session_task_id: "t1", state: "running" },
      { id: "3", session_task_id: "t2", state: "done" },
    ],
  } as unknown as AuroraSessionDetail;

  it("pega o run mais recente da tarefa e sabe se ainda está ativo", () => {
    const run = runOfTask(detail, "t1");
    expect(run?.id).toBe("2");
    expect(runIsActive(run)).toBe(true);
    expect(runIsActive(runOfTask(detail, "t2"))).toBe(false);
    expect(runOfTask(detail, "nenhuma")).toBeNull();
    expect(runOfTask(undefined, "t1")).toBeNull();
    expect(runIsActive(null)).toBe(false);
  });

  it("rotula estados e posições sem eco de conteúdo", () => {
    expect(runStateLabel("done")).toBe("concluído");
    expect(runStateLabel("novo")).toBe("novo");
    expect(spanLabel({ start: 10, end: 40 })).toBe("caracteres 11 a 40");
  });
});
