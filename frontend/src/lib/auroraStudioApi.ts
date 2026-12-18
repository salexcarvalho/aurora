import { AuroraApiError, postJson, request } from "./auroraApi";
import type {
  StudioApproved,
  StudioLaunchOptions,
  StudioLaunchOrca,
  StudioLaunchPreview,
  StudioLaunchPreviewRequest,
  StudioLaunchVscode,
  StudioSecretSpan,
  StudioApproveRequest,
  StudioRoundCreate,
  StudioRoundCreated,
  StudioRoundDetail,
  StudioSessionCreate,
  StudioSessionCreated,
} from "../types/estudio";

const STUDIO_PATH = "/aurora/studio";
const sessionPath = (sessionId: string) =>
  `${STUDIO_PATH}/sessions/${encodeURIComponent(sessionId)}`;
const roundPath = (sessionId: string, roundId: string) =>
  `${sessionPath(sessionId)}/rounds/${encodeURIComponent(roundId)}`;

export const auroraStudioApi = {
  createSession: (body: StudioSessionCreate) =>
    postJson<StudioSessionCreated>(`${STUDIO_PATH}/sessions`, body),
  getRound: (sessionId: string, roundId: string) =>
    request<StudioRoundDetail>(roundPath(sessionId, roundId)),
  createRound: (sessionId: string, body: StudioRoundCreate) =>
    postJson<StudioRoundCreated>(`${sessionPath(sessionId)}/rounds`, body),
  cancelRound: (sessionId: string, roundId: string) =>
    postJson<unknown>(`${roundPath(sessionId, roundId)}/cancel`, {}),
  approve: (sessionId: string, body: StudioApproveRequest) =>
    postJson<StudioApproved>(`${sessionPath(sessionId)}/approve`, body),
  launchOptions: (sessionId: string) =>
    request<StudioLaunchOptions>(`${sessionPath(sessionId)}/launch-options`),
  launchPreview: (sessionId: string, body: StudioLaunchPreviewRequest) =>
    postJson<StudioLaunchPreview>(`${sessionPath(sessionId)}/launch/preview`, body),
  /** Cria a tarefa e despacha o pacote; NÃO executa (a execução usa os contratos de `/sessions/tasks`). */
  launchOrca: (sessionId: string, launchHash: string) =>
    postJson<StudioLaunchOrca>(`${sessionPath(sessionId)}/launch/orca`, {
      launch_hash: launchHash,
    }),
  /** Abre o projeto no VS Code e pré-preenche o prompt no Claude Code (R2); `confirmed` é o gesto humano. */
  launchVscode: (sessionId: string, launchHash: string) =>
    postJson<StudioLaunchVscode>(`${sessionPath(sessionId)}/launch/vscode`, {
      launch_hash: launchHash,
      confirmed: true,
    }),
  /** Caminho do SSE de progresso (consumido por `streamSse`). */
  eventsPath: (sessionId: string) => `${sessionPath(sessionId)}/events`,
};

const ERROR_MESSAGES: Record<string, string> = {
  round_in_progress: "Já há uma rodada em andamento. Cancele-a ou aguarde o fim.",
  round_limit: "Limite de 8 rodadas por sessão atingido. Aprove o prompt atual.",
  prompt_too_long:
    "O prompt (com o comando inicial, se houver) passa de 7000 caracteres. Encurte o texto.",
  no_acceptance_criteria:
    "O prompt precisa de ao menos um critério de aceite (liste-os sob 'Critérios de aceite').",
  not_approved: "Aprove o prompt antes de escolher o lançamento.",
  project_restricted:
    "Projeto restrito (R3): a Aurora não lança execução nem cria worktree neste projeto.",
  project_not_executable:
    "O projeto não tem path, branch base ou repositório (Orca) para este lançamento.",
  project_not_found: "Projeto não encontrado no catálogo.",
  ide_unavailable: "Esta IDE não pode lançar este projeto.",
  new_worktree_unavailable:
    "Worktree nova indisponível para este projeto; abra o projeto existente.",
  policy_denied:
    "A política recusou esta ação no host agent. Projeto restrito nunca recebe worktree nova.",
  new_worktree_required: "No Orca o lançamento sempre usa uma worktree nova.",
  execution_disabled:
    "A execução está desligada neste ambiente. O prompt aprovado continua disponível para copiar.",
  launch_stale: "O prompt aprovado mudou desde a prévia. Gere a prévia de novo.",
  launch_not_previewed: "Gere a prévia do lançamento antes de confirmar.",
  already_executed: "Esta tarefa já tem uma execução ativa ou concluída.",
  approval_required: "A execução exige a aprovação humana de uso único.",
  session_closed: "A sessão está encerrada.",
  project_required: "Escolha o projeto Corp para adaptar o prompt.",
  project_not_corp: "A adaptação só vale para projetos Corp.",
  no_prompt_to_adapt: "Não há prompt para adaptar. Conclua uma rodada antes.",
  already_corp: "O prompt já foi escrito no modo Corp.",
  session_expired: "A descrição desta sessão foi removida pela retenção. Comece uma nova sessão.",
};

/** Trechos `{start, end}` do `secret_detected` (só posições), deslocados por `offset` (espaços cortados). */
export function secretSpans(error: unknown, offset = 0): StudioSecretSpan[] {
  if (!(error instanceof AuroraApiError) || error.code !== "secret_detected") return [];
  const positions = (error.detail as { positions?: unknown } | null)?.positions;
  if (!Array.isArray(positions)) return [];
  return positions.flatMap((item): StudioSecretSpan[] => {
    const { start, end } = (item ?? {}) as { start?: unknown; end?: unknown };
    return typeof start === "number" && typeof end === "number" && end > start
      ? [{ start: start + offset, end: end + offset }]
      : [];
  });
}

/** Texto curto e acionável para um erro da API do Estúdio (sem eco de conteúdo). */
export function studioErrorMessage(error: unknown): string {
  if (error instanceof AuroraApiError) {
    if (error.code === "secret_detected") {
      return `O prompt parece conter um segredo e não pode ser aprovado. ${error.message}`.trim();
    }
    if (error.code && ERROR_MESSAGES[error.code]) return ERROR_MESSAGES[error.code];
    if (error.status === 403) return "Sem permissão para usar o Estúdio de Prompt.";
    if (error.status === 404) return "Sessão do Estúdio não encontrada.";
    return error.message;
  }
  return error instanceof Error ? error.message : "Não foi possível concluir a operação.";
}
