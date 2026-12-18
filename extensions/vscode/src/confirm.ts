// Conteúdo do modal de confirmação (D-05: o clique humano equivale a confirmed=true). Puro e testável.
// Só entra o que a prévia traz (projeto, tamanho, hash, comando Corp, avisos e proibições); nunca o prompt.
import type { LaunchPreview } from "./studioApi";

export const CONFIRM_LABEL = "Entregar";

export interface ConfirmModel {
  readonly message: string;
  readonly detail: string;
  readonly confirmLabel: string;
}

const MAX_LINE = 300;
const HASH_CHARS = 12;

function clip(text: string, max = MAX_LINE): string {
  const flat = text.replaceAll(/\s+/g, " ").trim();
  return flat.length > max ? `${flat.slice(0, max)}…` : flat;
}

function section(title: string, items: readonly string[]): string[] {
  return items.length > 0 ? ["", `${title}:`, ...items.map((item) => `- ${clip(item)}`)] : [];
}

export function buildConfirmation(preview: LaunchPreview): ConfirmModel {
  const lines = [
    `Projeto: ${clip(preview.projectName, 80)}`,
    "Destino: o campo do Claude Code desta janela do VS Code",
    `Tamanho: ${preview.promptLen} caracteres (hash ${clip(preview.promptHash, HASH_CHARS)})`,
    ...(preview.command === null ? [] : [`Comando inicial: ${clip(preview.command, 80)}`]),
    ...section("Avisos", preview.warnings),
    ...section("Proibições", preview.prohibitions),
    "",
    "Nada é enviado: você revisa o texto no Claude Code e aperta Enter.",
  ];
  return {
    message: "Entregar o prompt aprovado no Claude Code desta janela?",
    detail: lines.join("\n"),
    confirmLabel: CONFIRM_LABEL,
  };
}
