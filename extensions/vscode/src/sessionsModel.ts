// Modelo de apresentação da view de sessões (US-2). Puro e testável: sem dependência do VS Code.
// A lista mostra título e estado; nunca o texto do prompt. Rótulos vêm do backend e são limpos antes de ir à UI.
import type { SessionDetail, SessionSummary } from "./studioApi";

export type SessionState = "rascunho" | "em andamento" | "falhou" | "aprovada" | "lançada";

export const MAX_SESSIONS = 50;
const MAX_LABEL = 80;
const TITLE_PREFIX = "Estúdio:";

/** Sem "$" (sintaxe de ícone), sem quebras e com tamanho limitado. */
export function safeLabel(text: string, fallback: string, max = MAX_LABEL): string {
  const cleaned = text.replaceAll("$", "").replaceAll(/\s+/g, " ").trim();
  if (cleaned === "") {
    return fallback;
  }
  return cleaned.length > max ? `${cleaned.slice(0, max)}…` : cleaned;
}

export function sessionTitle(summary: Pick<SessionSummary, "title">): string {
  const title = summary.title.startsWith(TITLE_PREFIX) ? summary.title.slice(TITLE_PREFIX.length) : summary.title;
  return safeLabel(title, "Sessão sem título");
}

export function sessionState(summary: SessionSummary, detail?: SessionDetail): SessionState {
  if (detail?.launch) {
    return "lançada";
  }
  if (summary.approved) {
    return "aprovada";
  }
  if (summary.lastRoundStatus === "running") {
    return "em andamento";
  }
  return summary.lastRoundStatus === "failed" ? "falhou" : "rascunho";
}

/** Só sessão com prompt aprovado pode ser entregue. */
export function isDeliverable(summary: SessionSummary): boolean {
  return summary.approved;
}

const pad = (value: number): string => String(value).padStart(2, "0");

/** "dd/mm hh:mm" no fuso local; data inválida vira "data desconhecida". */
export function formatWhen(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "data desconhecida";
  }
  return `${pad(date.getDate())}/${pad(date.getMonth() + 1)} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** Linhas do resumo ao expandir a sessão (sem o texto do prompt). */
export function detailLines(detail: SessionDetail): string[] {
  const lines = [`Rodadas: ${detail.rounds}`];
  if (detail.approvedRound !== null) {
    lines.push(`Prompt aprovado na rodada ${detail.approvedRound}`);
  }
  if (detail.projectId) {
    lines.push(`Projeto: ${safeLabel(detail.projectId, "—")}`);
  }
  if (detail.launch) {
    lines.push(`Lançado (${safeLabel(detail.launch.ide, "—")}) em ${formatWhen(detail.launch.confirmedAt)}`);
  }
  lines.push(`Atualizada em ${formatWhen(detail.updatedAt)}`);
  return lines;
}
