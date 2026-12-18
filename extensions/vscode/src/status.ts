// Apresentação (texto da barra de status e mensagens de erro). Puro e testável.
import { AuthError } from "./auth";
import { BaseUrlError } from "./baseUrl";
import { HttpError } from "./http";
import { StudioApiError } from "./studioApi";

export type StatusModel =
  | { readonly kind: "signed_out" }
  | { readonly kind: "connecting" }
  | { readonly kind: "offline" }
  | { readonly kind: "connected"; readonly name: string };

export interface StatusView {
  readonly text: string;
  readonly tooltip: string;
  readonly command: string;
}

export const CMD_LOGIN = "aurora.login";
export const CMD_LOGOUT = "aurora.logout";
export const CMD_SHOW_LOG = "aurora.showLog";
export const CMD_RECONNECT = "aurora.internal.reconnect";

const MAX_NAME = 40;

/**
 * Remove todo "$" (sintaxe de ícone $(...)) e limita o tamanho; o nome vem do
 * backend. Remover só "$(" numa passada deixaria "$$((x)" virar "$(x)".
 */
export function safeDisplayName(name: string): string {
  const cleaned = name.replaceAll("$", "").replaceAll(/\s+/g, " ").trim();
  return cleaned.length > MAX_NAME ? `${cleaned.slice(0, MAX_NAME)}…` : cleaned || "usuário";
}

export function statusView(model: StatusModel): StatusView {
  switch (model.kind) {
    case "connected":
      return {
        text: `$(account) Aurora: ${safeDisplayName(model.name)}`,
        tooltip: "Aurora Estúdio: conectado. Clique para ver o log.",
        command: CMD_SHOW_LOG,
      };
    case "connecting":
      return { text: "$(sync~spin) Aurora: conectando", tooltip: "Aurora Estúdio: conectando", command: CMD_SHOW_LOG };
    case "offline":
      return {
        text: "$(debug-disconnect) Aurora: sem conexão",
        tooltip: "Aurora Estúdio: backend inacessível. Clique para tentar de novo.",
        command: CMD_RECONNECT,
      };
    case "signed_out":
      return {
        text: "$(sign-in) Aurora: entrar",
        tooltip: "Aurora Estúdio: sem sessão. Clique para entrar.",
        command: CMD_LOGIN,
      };
  }
}

const AUTH_MESSAGES: Readonly<Record<AuthError["code"], string>> = {
  invalid_credentials: "E-mail ou senha inválidos.",
  signed_out: "Você não está conectado. Use Aurora: Entrar.",
  session_expired: "Sessão expirada. Use Aurora: Entrar.",
  origin_mismatch: "A sessão guardada é de outro endereço (aurora.baseUrl mudou). Use Aurora: Entrar.",
  bad_response: "Resposta inesperada do backend (versão incompatível?).",
  server_error: "O backend recusou o pedido. Veja o log da Aurora.",
};

const HTTP_MESSAGES: Readonly<Record<HttpError["code"], string>> = {
  path_not_allowed: "Chamada recusada: caminho fora da lista permitida.",
  redirect_blocked: "O backend respondeu com um redirecionamento, que foi bloqueado.",
  network: "Não foi possível alcançar o backend. Confira aurora.baseUrl e se o serviço está no ar.",
  timeout: "O backend demorou demais para responder.",
  bad_base_url: "aurora.baseUrl inválida: use https, ou http apenas em 127.0.0.1, localhost ou [::1].",
};

const GENERIC_STUDIO = "O backend recusou o pedido.";
const STUDIO_MESSAGES: Readonly<Record<string, string>> = {
  not_approved: "A sessão não tem prompt aprovado. Aprove no painel web.",
  approval_required: "O backend exigiu a confirmação humana. Tente de novo.",
  execution_disabled:
    "A execução está desligada no backend (AURORA_SESSION_EXECUTION_ENABLED). O prompt aprovado continua disponível.",
  project_restricted: "Projeto restrito (R3): a Aurora não cria worktree nele. Abra o projeto existente.",
  project_not_executable: "O projeto não tem caminho no catálogo da Aurora.",
  project_not_found: "Projeto não encontrado no catálogo.",
  launch_not_previewed: "Gere a prévia antes de entregar. Tente de novo.",
  launch_stale: "O prompt aprovado mudou desde a prévia. Tente de novo.",
  prompt_too_long: "A mensagem inicial passa de 7000 caracteres. Encurte o prompt aprovado no painel web.",
  ide_unavailable: "Esta prévia não é do VS Code. Tente de novo.",
  extension_worktree_unsupported: "A entrega pela extensão ainda não cria worktree nova. Use o painel web.",
  host_unavailable: "O host agent não respondeu. Confira se ele está ligado.",
  host_disabled: "O agente local do VS Code está desligado no backend.",
  host_failed: "O host agent falhou ao abrir o VS Code.",
  host_timeout: "O host agent demorou demais para responder.",
  policy_denied: "A política local recusou a ação.",
  incompatible_backend:
    "Backend em versão incompatível (sem entrega pela extensão). Atualize o backend; nada foi enviado.",
  unauthorized: "Sessão expirada. Use Aurora: Entrar.",
  forbidden: "Sem permissão para esta ação (squads.manage).",
  not_found: "Sessão não encontrada.",
  validation: "O backend recusou o pedido (versão incompatível?).",
  server: "O backend falhou. Veja o log da Aurora.",
  bad_response: "Resposta inesperada do backend (versão incompatível?).",
  bad_session_id: "Identificador de sessão inválido.",
};

/** Código curto do erro, seguro para log (nunca mensagem nem corpo). */
export function errorCode(error: unknown): string {
  if (error instanceof AuthError || error instanceof HttpError || error instanceof StudioApiError) {
    return error.code;
  }
  return "unknown";
}

/** Mensagem acionável em português; nunca inclui corpo de resposta, token ou URL. */
export function describeError(error: unknown): string {
  if (error instanceof StudioApiError) {
    return Object.hasOwn(STUDIO_MESSAGES, error.code)
      ? (STUDIO_MESSAGES[error.code] ?? GENERIC_STUDIO)
      : `O backend recusou o pedido (${error.code}).`;
  }
  if (error instanceof AuthError) {
    return AUTH_MESSAGES[error.code];
  }
  if (error instanceof HttpError) {
    return HTTP_MESSAGES[error.code];
  }
  if (error instanceof BaseUrlError) {
    return HTTP_MESSAGES.bad_base_url;
  }
  return "Erro inesperado. Veja o log da Aurora.";
}

export function isOfflineError(error: unknown): boolean {
  return error instanceof HttpError && (error.code === "network" || error.code === "timeout");
}
