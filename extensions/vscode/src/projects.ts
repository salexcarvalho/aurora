// Escolha do projeto do catálogo: sugestão pelo nome da pasta do workspace e lista ordenada para o QuickPick.
import type { LaunchOptions, LaunchProject } from "./studioApi";

const CORP_GROUP = "corp";

/** Minúsculas, sem acento e só [a-z0-9]: "Bússola API" e "bussola-api" ficam iguais. */
export function normalizeName(name: string): string {
  return name
    .normalize("NFD")
    .replaceAll(/\p{Diacritic}/gu, "")
    .toLowerCase()
    .replaceAll(/[^a-z0-9]/g, "");
}

export function isCorp(project: LaunchProject): boolean {
  return (project.group ?? "").toLowerCase() === CORP_GROUP;
}

/** Só devolve se exatamente um projeto casar (id ou nome) com alguma pasta aberta; ambíguo vira pergunta. */
export function inferProject(
  folderNames: readonly string[],
  projects: readonly LaunchProject[],
): LaunchProject | undefined {
  const wanted = new Set(folderNames.map(normalizeName).filter((name) => name !== ""));
  const matches = projects.filter(
    (project) => wanted.has(normalizeName(project.id)) || wanted.has(normalizeName(project.name)),
  );
  return matches.length === 1 ? matches[0] : undefined;
}

/** Ordem do QuickPick: projeto da sessão, sugeridos pela descrição, depois o resto; sem repetir. */
export function orderedProjects(options: LaunchOptions): LaunchProject[] {
  const seen = new Set<string>();
  const result: LaunchProject[] = [];
  const candidates = [...(options.currentProject ? [options.currentProject] : []), ...options.suggested, ...options.projects];
  for (const project of candidates) {
    if (!seen.has(project.id)) {
      seen.add(project.id);
      result.push(project);
    }
  }
  return result;
}
