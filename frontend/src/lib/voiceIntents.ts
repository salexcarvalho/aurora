import type { Agent } from "../types";
import { BRAND } from "../config/brand";
import { AURORA_ID } from "./agentSession";
import { ROUTES } from "../config/routes";
import { isOrcaQuery } from "./orcaIntent";
import { isProjectsQuery } from "./projectsIntent";
import { normalizeVoiceInput, normalizeVoiceText } from "./voiceGlossary";

export { normalizeVoiceInput, normalizeVoiceText } from "./voiceGlossary";

export type BriefingFlavor = "status" | "chat";

export type ApprovalDecision = "approve" | "deny";
export type ApprovalReply = ApprovalDecision | "other";

export interface ClassifyOptions {
  /** Há uma pendência de aprovação aberta: "confirma/cancela" têm precedência. */
  pendingApproval?: boolean;
  /** Última fala da Aurora: transcrição idêntica é eco do TTS, nunca aprovação. */
  lastSpoken?: string;
  /** Ignora `localAgent` (fallback quando o backend não tratou a fala). */
  skipLocalAgent?: boolean;
}

export type BrowserIntentAction =
  | "new_window"
  | "new_tab"
  | "close_tab"
  | "navigate"
  | "type"
  | "click"
  | "search"
  | "back"
  | "reload";

export type PersonalIntentAction =
  | "calendar_today"
  | "calendar_week"
  | "next_event"
  | "emails"
  | "important_emails"
  | "news"
  | "digest"
  | "refresh_emails"
  | "refresh_news";

export type VoiceIntent =
  | { kind: "briefing"; command: string; targetAgentId?: string; flavor?: BriefingFlavor }
  | {
      kind: "browser";
      command: string;
      action: BrowserIntentAction;
      text?: string;
      target?: string;
      url?: string;
    }
  | { kind: "tasks"; command: string }
  | { kind: "createTask"; command: string; targetAgentId?: string; title: string }
  | { kind: "completeTask"; command: string; taskQuery: string }
  | { kind: "updateTask"; command: string; taskQuery: string; priority: "high" | "medium" | "low" }
  | { kind: "openView"; command: string; path: string; label: string }
  | { kind: "openUrl"; command: string; url: string }
  | { kind: "openApp"; command: string; appId: string; appLabel: string }
  | { kind: "openProject"; command: string; projectQuery?: string }
  | { kind: "summarizeProject"; command: string; projectQuery?: string }
  | {
      kind: "runCodeAgent";
      command: string;
      agent: "claude" | "codex";
      projectQuery?: string;
      prompt: string;
    }
  /** "atualize/sincroniza a agenda": roda a sincronização real (Hermes), não só recarrega o card. */
  | { kind: "syncAgenda"; command: string }
  | {
      kind: "refreshCard";
      command: string;
      card: "tasks" | "briefing" | "calendar" | "emails" | "news";
    }
  | {
      kind: "addTool";
      command: string;
      name: string;
      toolKind: "url" | "application";
      target: string;
    }
  | { kind: "openTool"; command: string; toolQuery: string }
  | { kind: "readScreen"; command: string }
  /** Fala de app que a UI não trata: vai ao backend (`/api/local-agents/resolve`). */
  | { kind: "localAgent"; command: string }
  /** Resposta de aprovação (precede qualquer outra intent enquanto há pendência). */
  | { kind: "approvalReply"; command: string; decision: ApprovalDecision }
  | { kind: "switchAgent"; command: string; targetAgentId: string }
  | { kind: "feedbackRound"; command: string }
  | { kind: "personal"; command: string; action: PersonalIntentAction; topic?: string }
  /** "Aurora, bom dia/boa tarde/boa noite": refresh do briefing + cartão + fala. */
  | { kind: "morningBriefing"; command: string }
  /** "estúdio de prompt" / "me ajuda a escrever um prompt": abre o painel do Estúdio (texto). */
  | { kind: "studioPrompt"; command: string; description?: string }
  | {
      kind: "clarify";
      command: string;
      capability: string;
      targetAgentId?: string;
      question: string;
    }
  | { kind: "none"; command: string };

const WAKE_WORDS = [BRAND.wakeWord.toLowerCase()];

const BRIEFING_TERMS = [
  "acao",
  "acoes",
  "atividade",
  "atividades",
  "agenda",
  "briefing",
  "hoje",
  "o que temos",
  "prioridade",
  "prioridades",
  "protocolo",
  "resumo",
];

const TASK_TERMS = [
  "lista minhas tarefas",
  "listar tarefas",
  "minhas tarefas",
  "mostrar tarefas",
  "mostre tarefas",
  "tarefas",
  "pendencias",
  "pendencia",
  "todo list",
];

const ACTION_TERMS = [
  "aciona",
  "acionar",
  "ativa",
  "ativar",
  "chama",
  "chamar",
  "consulta",
  "consultar",
  "diga",
  "fale",
  "mostra",
  "mostrar",
  "mostre",
  "responda",
  "responder",
  "traga",
  "trazer",
];

const CREATE_TASK_TERMS = [
  "adiciona tarefa",
  "adicionar tarefa",
  "cria tarefa",
  "criar tarefa",
  "nova tarefa",
  "coloca tarefa",
  "colocar tarefa",
];

const COMPLETE_TASK_PATTERN =
  /\b(?:conclua|concluir|finalize|finalizar|complete|completar)\s+(?:a\s+)?tarefa\s+(.+)$/i;
const UPDATE_TASK_PATTERN =
  /\b(?:atualize|atualizar|altere|alterar)\s+(?:a\s+)?tarefa\s+(.+?)\s+(?:para|como)\s+(?:prioridade\s+)?(alta|media|m[eé]dia|baixa)$/i;
const ADD_URL_TOOL_PATTERN =
  /\b(?:adicione|adicionar|cadastre|cadastrar)\s+(?:a\s+)?ferramenta\s+(.+?)\s+(?:url|site)\s+((?:https?:\/\/)?[^\s]+)$/i;
const ADD_APP_TOOL_PATTERN =
  /\b(?:adicione|adicionar|cadastre|cadastrar)\s+(?:a\s+)?ferramenta\s+(.+?)\s+(?:aplicativo|app)\s+(.+)$/i;
const OPEN_TOOL_PATTERN = /\b(?:abra|abrir|inicie|iniciar)\s+(?:a\s+)?ferramenta\s+(.+)$/i;
const PROJECT_SUMMARY_PATTERN =
  /\b(?:resuma|resumir|resumo|status|estado)\s+(?:do\s+|o\s+)?projeto\s+(.+)$/i;
const SYNC_AGENDA_PATTERN =
  /\b(?:atualize|atualiza|atualizar|sincronize|sincroniza|sincronizar)\s+(?:a\s+|minha\s+)?agenda(?:\s+por\s+favor)?[.!?]*\s*$/i;
const REFRESH_CARD_PATTERN =
  /\b(?:atualize|atualizar|recarregue|recarregar)\s+(?:o\s+card\s+|a\s+|os\s+|as\s+)?(tarefas|briefing|agenda|e ?mails?|noticias)$/i;

const OPEN_URL_TERMS = [
  "abre",
  "abra",
  "abrir",
  "abrir site",
  "abre site",
  "navega para",
  "navegar para",
  "acessa",
  "acessar",
  "acesse",
  "entra em",
  "entrar em",
  "vai para",
  "va para",
];

// Destinos falados sem TLD ("o google") → URL canônica, normalizada num único ponto.
const KNOWN_SITES: Record<string, string> = {
  google: "https://www.google.com",
  youtube: "https://www.youtube.com",
  gmail: "https://mail.google.com",
  github: "https://github.com",
  ponto: "https://www.ponto.com.br",
  "ponto com": "https://www.ponto.com.br",
};

// Pedido de status/tarefas — único gatilho para consultar o estado de tarefas.
const STATUS_TERMS = ["feedback", "status", "andamento", "acompanhamento"];

// Ações na sessão de automação do navegador (janelas, abas, digitação…).
const NEW_WINDOW_TERMS = ["nova janela"];
const NEW_TAB_TERMS = ["nova aba", "nova guia"];
const CLOSE_TAB_TERMS = ["fecha a aba", "fechar a aba", "fechar aba", "fecha essa aba"];
const BACK_TERMS = ["pagina anterior", "volta uma pagina", "voltar uma pagina"];
const RELOAD_TERMS = [
  "atualiza a pagina",
  "atualizar a pagina",
  "recarrega a pagina",
  "recarregar a pagina",
];

// Extração do texto ORIGINAL (não normalizado) — digitação preserva acentos.
const SEARCH_PATTERN =
  /\b(?:pesquise|pesquisa|pesquisar|busque|buscar|busca|procure|procurar|procura)\b(?:\s+(?:por|sobre))?\s+(.+)$/i;
const TYPE_PATTERN = /\b(?:digite|digita|escreva|escreve)\b\s+(.+)$/i;
const CLICK_PATTERN = /\b(?:clique|clica|clicar)\b(?:\s+(?:em|no|na))?\s+(.+)$/i;

function cleanCapture(raw: string) {
  return raw
    .trim()
    .replace(/[.!?]+$/, "")
    .trim();
}

const BROWSER_TERM_ACTIONS: Array<{ action: BrowserIntentAction; terms: string[] }> = [
  { action: "new_window", terms: NEW_WINDOW_TERMS },
  { action: "new_tab", terms: NEW_TAB_TERMS },
  { action: "close_tab", terms: CLOSE_TAB_TERMS },
  { action: "back", terms: BACK_TERMS },
  { action: "reload", terms: RELOAD_TERMS },
];

const BROWSER_CAPTURE_ACTIONS: Array<{
  action: BrowserIntentAction;
  pattern: RegExp;
  field: "text" | "target";
}> = [
  { action: "search", pattern: SEARCH_PATTERN, field: "text" },
  { action: "type", pattern: TYPE_PATTERN, field: "text" },
  { action: "click", pattern: CLICK_PATTERN, field: "target" },
];

/** Comandos de automação dentro do navegador — sequência na MESMA sessão. */
function classifyBrowserAction(command: string, normalized: string): VoiceIntent | null {
  const byTerm = BROWSER_TERM_ACTIONS.find((entry) => includesAny(normalized, entry.terms));
  if (byTerm) return { kind: "browser", command, action: byTerm.action };
  for (const entry of BROWSER_CAPTURE_ACTIONS) {
    const match = entry.pattern.exec(command);
    if (match) {
      return {
        kind: "browser",
        command,
        action: entry.action,
        [entry.field]: cleanCapture(match[1]),
      };
    }
  }
  return null;
}

// Aplicativos locais suportados. Claude Code possui intent própria porque exige
// um projeto do catálogo autorizado.
const APP_TARGETS: Array<{ appId: string; label: string; terms: string[] }> = [
  { appId: "vscode", label: "VS Code", terms: ["vs code", "vscode", "visual studio code"] },
  {
    appId: "browser",
    label: "Navegador",
    terms: ["navegador", "browser", "google chrome", "chrome"],
  },
];

// Verbos de "iniciar" um app; "abre/abrir" já são cobertos por OPEN_URL_TERMS.
const APP_LAUNCH_PATTERN =
  /\b(?:inicia|inicie|iniciar|liga|ligue|ligar|lanca|lance|lancar|executa|execute|executar)\b/;

const DAILY_COUNCIL_TERMS = [
  "conselho diario",
  "daily council",
  "daily briefing",
  "execute o conselho",
  "inicie meu briefing",
  "minhas prioridades de hoje",
];

// Rodada coletiva de feedback — só vale quando o Aurora é chamado explicitamente.
const FEEDBACK_ROUND_TERMS = [
  "feedback",
  "iniciar agentes",
  "iniciar os agentes",
  "inicie os agentes",
  "inicia os agentes",
  "iniciar todos os agentes",
  "status geral",
  "status dos agentes",
  "relatorio dos agentes",
  "rodada de status",
];

const READ_SCREEN_TERMS = [
  "ler a tela",
  "leia a tela",
  "le a tela",
  "ler minha tela",
  "leia minha tela",
  "ler tela",
  "analisa a tela",
  "analise a tela",
  "analisar a tela",
  "descreve a tela",
  "descreva a tela",
  "interpreta a tela",
  "interpretar a tela",
  "o que esta na tela",
  "o que tem na tela",
  "o que aparece na tela",
];

const APP_VIEWS: Array<{ path: string; label: string; terms: string[] }> = [
  {
    path: ROUTES.cockpit,
    label: "Cockpit",
    // Telas aposentadas na L1 (briefing, e-mails, notícias, digest) caem no Cockpit.
    terms: [
      "cockpit",
      "dashboard",
      "painel",
      "tela de briefing",
      "briefing",
      "tela de emails",
      "pagina de emails",
      "caixa de entrada",
      "tela de noticias",
      "pagina de noticias",
      "radar de noticias",
      "tela do digest",
      "pagina do digest",
    ],
  },
  { path: "/tasks", label: "Tarefas", terms: ["tela de tarefas", "pagina de tarefas", "tarefas"] },
  { path: "/agents", label: "Agentes", terms: ["tela de agentes", "agentes"] },
  { path: "/reports", label: "Relatórios", terms: ["relatorios", "relatório", "historico"] },
  {
    path: "/settings",
    label: "Configurações",
    terms: ["configuracoes", "configuração", "settings"],
  },
  { path: ROUTES.calendar, label: "Agenda", terms: ["tela de agenda", "pagina de agenda"] },
  {
    path: ROUTES.weather,
    label: "Clima",
    terms: ["tela de clima", "pagina de clima", "previsao do tempo", "clima"],
  },
];

const AGENT_NAME_ALIASES: Record<string, string[]> = {
  aurora: ["aurora"],
  bussola: ["bussola"],
  atlas: ["atlas"],
  pilar: ["pilar"],
  crivo: ["crivo"],
  farol: ["farol"],
  eco: ["eco"],
  cume: ["cume"],
  alicerce: ["alicerce"],
  sentinela: ["sentinela"],
  vigia: ["vigia"],
  acervo: ["acervo"],
  lume: ["lume"],
  sonda: ["sonda"],
  orbita: ["orbita"],
  engrenagem: ["engrenagem"],
};

const AGENT_ALIASES: Record<string, string[]> = {
  ...AGENT_NAME_ALIASES,
  aurora: [BRAND.wakeWord.toLowerCase()],
};

function includesAny(text: string, terms: string[]) {
  return terms.some((term) => text.includes(normalizeVoiceText(term)));
}

function usefulNameAliases(agent: Agent) {
  const normalizedName = normalizeVoiceText(agent.name);
  const aliases = [normalizedName];
  const parts = normalizedName.split(" ").filter(Boolean);
  const first = parts[0];

  if (first && first.length > 3 && first !== "homem") {
    aliases.push(first);
  }

  return aliases;
}

function matchAgent(text: string, agents: Agent[] = []) {
  const candidates: Array<{ id: string; alias: string }> = [];
  for (const agent of agents) {
    for (const alias of [...usefulNameAliases(agent), ...(AGENT_ALIASES[agent.id] ?? [])]) {
      const normalized = normalizeVoiceText(alias);
      if (normalized) candidates.push({ id: agent.id, alias: normalized });
    }
  }
  for (const [id, fallbackAliases] of Object.entries(AGENT_ALIASES)) {
    for (const alias of fallbackAliases) {
      const normalized = normalizeVoiceText(alias);
      if (normalized) candidates.push({ id, alias: normalized });
    }
  }

  // Nomes curtos ("Eco", "Lume") não podem casar dentro de outras palavras ("recomenda", "volume"),
  // e o nome da orquestradora (palavra de ativação) só vale quando nenhum especialista foi citado.
  const hasWord = (alias: string) =>
    new RegExp(String.raw`(?<![a-z0-9])${alias.replace(/[^a-z0-9 ]/g, "\\$&")}(?![a-z0-9])`).test(
      text
    );
  const matches = candidates
    .filter((candidate) => hasWord(candidate.alias))
    .sort(
      (a, b) =>
        Number(a.id === AURORA_ID) - Number(b.id === AURORA_ID) || b.alias.length - a.alias.length
    );

  if (matches.length) {
    return matches[0].id;
  }
  return undefined;
}

function extractTaskTitle(normalized: string, targetAgentId?: string) {
  let title = normalized;
  for (const term of CREATE_TASK_TERMS) {
    title = title.replace(normalizeVoiceText(term), " ");
  }
  title = title.replace(/\b(para|pro|pra|ao|o|a)\b/g, " ");
  if (targetAgentId) {
    for (const alias of AGENT_ALIASES[targetAgentId] ?? []) {
      title = title.replace(normalizeVoiceText(alias), " ");
    }
  }
  return title.replace(/\s+/g, " ").trim();
}

function extractUrl(normalized: string) {
  const cleaned = OPEN_URL_TERMS.reduce(
    (acc, term) => acc.replace(normalizeVoiceText(term), " "),
    normalized
  )
    .replace(/\s+/g, " ")
    .trim();
  const raw = /(?:https?:\/\/)?(?:www\.)?[\w-]+(?:\.[\w-]+)+(?:\/\S*)?/.exec(cleaned)?.[0];
  if (raw) {
    return raw.startsWith("http://") || raw.startsWith("https://") ? raw : `https://${raw}`;
  }
  // Sem domínio explícito: tenta sites conhecidos falados pelo nome ("o google").
  const site = Object.keys(KNOWN_SITES).find((name) =>
    new RegExp(String.raw`\b${name}\b`).test(cleaned)
  );
  return site ? KNOWN_SITES[site] : null;
}

/**
 * "roda o Claude Code no repositório X e faça Y" -> {projeto: X, prompt: Y}
 *
 * Diferente de `extractClaudeProject`, que serve para ABRIR a janela: aqui o
 * verbo é de execução e existe uma tarefa a passar adiante.
 *
 * O prompt pode vir vazio — nesse caso o chamador pergunta o que fazer, que é
 * melhor do que não reconhecer o comando.
 */
const RUN_AGENT_PATTERN =
  /\b(?:rode|roda|rodar|execute|executa|executar|manda|mande|mandar|peca|peça|pedir)\b\s+(?:o\s+|pro\s+|para\s+o\s+)?(claude(?:\s+code)?|cloud\s+code|codex)\b\s*(?:(?:no|na|em|dentro\s+do)\s+(?:projeto\s+|reposit[oó]rio\s+|repo\s+)?([^,:]+?))?\s*(?:[,:]|\s+(?:para|pra|e)\s+)\s*(.*)$/i;

function extractRunAgent(
  command: string
): { agent: "claude" | "codex"; projectQuery?: string; prompt: string } | null {
  const match = RUN_AGENT_PATTERN.exec(command);
  if (!match) return null;
  const agent = /codex/i.test(match[1]) ? "codex" : "claude";
  return {
    agent,
    projectQuery: match[2] ? cleanCapture(match[2]) || undefined : undefined,
    prompt: cleanCapture(match[3] ?? ""),
  };
}

function extractClaudeProject(command: string): string | undefined {
  const patterns = [
    /\b(?:abra|abrir|inicie|iniciar)\s+(?:o\s+)?projeto\s+(.+?)\s+(?:no|com)\s+(?:claude(?:\s+code)?|cloud\s+code)\b/i,
    /\b(?:abra|abrir|inicie|iniciar)\s+(?:o\s+)?(?:claude(?:\s+code)?|cloud\s+code)(?:\s+(?:no|na|para|com|dentro\s+do)\s+projeto)?\s+(.+)$/i,
  ];
  for (const pattern of patterns) {
    const match = pattern.exec(command);
    if (match?.[1])
      return (
        cleanCapture(match[1])
          .replace(/^projeto\s+/i, "")
          .trim() || undefined
      );
  }
  return undefined;
}

/** Intents utilitárias (tela, apps, navegação, criação de tarefa, URL). */
function classifyUtilityIntent(
  command: string,
  normalized: string,
  targetAgentId?: string
): VoiceIntent | null {
  if (includesAny(normalized, READ_SCREEN_TERMS)) {
    return { kind: "readScreen", command };
  }

  // Execução headless vem antes de "abrir": "rode o Claude Code" é tarefa, não
  // pedido de janela.
  const runAgent = extractRunAgent(command);
  if (runAgent) {
    return { kind: "runCodeAgent", command, ...runAgent };
  }

  if (
    /\b(?:abra|abrir|inicie|iniciar)\b/.test(normalized) &&
    /\b(?:claude(?: code)?|cloud code)\b/.test(normalized)
  ) {
    return { kind: "openProject", command, projectQuery: extractClaudeProject(command) };
  }

  if (includesAny(normalized, ["obra.i"]) && /\b(?:abra|abrir|inicie|iniciar)\b/.test(normalized)) {
    return { kind: "openTool", command, toolQuery: "Obra.i" };
  }

  const projectSummary = PROJECT_SUMMARY_PATTERN.exec(command);
  if (projectSummary?.[1]) {
    return { kind: "summarizeProject", command, projectQuery: cleanCapture(projectSummary[1]) };
  }

  const updateTask = UPDATE_TASK_PATTERN.exec(command);
  if (updateTask?.[1] && updateTask[2]) {
    return {
      kind: "updateTask",
      command,
      taskQuery: cleanCapture(updateTask[1]),
      priority: parsePriority(updateTask[2]),
    };
  }
  const completeTask = COMPLETE_TASK_PATTERN.exec(command);
  if (completeTask?.[1]) {
    return { kind: "completeTask", command, taskQuery: cleanCapture(completeTask[1]) };
  }

  const addUrlTool = ADD_URL_TOOL_PATTERN.exec(command);
  if (addUrlTool?.[1] && addUrlTool[2]) {
    return {
      kind: "addTool",
      command,
      name: cleanCapture(addUrlTool[1]),
      toolKind: "url",
      target: cleanCapture(addUrlTool[2]),
    };
  }
  const addAppTool = ADD_APP_TOOL_PATTERN.exec(command);
  if (addAppTool?.[1] && addAppTool[2]) {
    return {
      kind: "addTool",
      command,
      name: cleanCapture(addAppTool[1]),
      toolKind: "application",
      target: cleanCapture(addAppTool[2]),
    };
  }
  const openTool = OPEN_TOOL_PATTERN.exec(command);
  if (openTool?.[1]) {
    return { kind: "openTool", command, toolQuery: cleanCapture(openTool[1]) };
  }

  // Frase de agenda vem antes do refresh genérico: aqui sincroniza de verdade.
  if (SYNC_AGENDA_PATTERN.test(command)) return { kind: "syncAgenda", command };

  const refreshCard = REFRESH_CARD_PATTERN.exec(command);
  if (refreshCard?.[1]) {
    const cardName = normalizeVoiceText(refreshCard[1]);
    const card = cardName.includes("mail")
      ? "emails"
      : cardName.includes("noticia")
        ? "news"
        : cardName === "agenda"
          ? "calendar"
          : cardName === "briefing"
            ? "briefing"
            : "tasks";
    return { kind: "refreshCard", command, card };
  }

  const browserAction = classifyBrowserAction(command, normalized);
  if (browserAction) return browserAction;

  const hasOpenUrl = includesAny(normalized, OPEN_URL_TERMS);
  if (hasOpenUrl) {
    const app = APP_TARGETS.find((candidate) => includesAny(normalized, candidate.terms));
    // "abrir o navegador e acessar o google" → navegar direto ao destino pedido.
    if (app?.appId === "browser") {
      const destination = extractUrl(normalized);
      if (destination) return { kind: "openUrl", command, url: destination };
    }
    if (app) return { kind: "openApp", command, appId: app.appId, appLabel: app.label };
    const view = APP_VIEWS.find((candidate) => includesAny(normalized, candidate.terms));
    if (view) return { kind: "openView", command, path: view.path, label: view.label };
  }

  // "inicia/liga o navegador" é ação direta da Aurora, nunca delegação a especialista.
  if (APP_LAUNCH_PATTERN.test(normalized)) {
    const app = APP_TARGETS.find((candidate) => includesAny(normalized, candidate.terms));
    if (app) return { kind: "openApp", command, appId: app.appId, appLabel: app.label };
  }

  if (includesAny(normalized, CREATE_TASK_TERMS)) {
    const title = extractTaskTitle(normalized, targetAgentId);
    return { kind: "createTask", command, targetAgentId, title: title || "Nova tarefa" };
  }

  if (hasOpenUrl) {
    const url = extractUrl(normalized);
    if (url) return { kind: "openUrl", command, url };
  }

  return null;
}

/**
 * Referência a outra data (dia da semana, amanhã, dd/mm, mês...). A agenda
 * local só responde "hoje"; pedidos datados vão para a Aurora, que resolve a
 * data e injeta a agenda do dia certo.
 */
const OTHER_DATE_PATTERN =
  /\b(?:amanha|ontem|segunda|terca|quarta|quinta|sexta|sabado|domingo|semana que vem|proxima semana|dia \d{1,2}|\d{1,2}\/\d{1,2}|\d{1,2} de (?:janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro))\b/;

/** True quando o texto pede agenda de uma data que não é "hoje". */
export function mentionsOtherDate(normalized: string): boolean {
  return OTHER_DATE_PATTERN.test(normalized);
}

const GREETING_PATTERN = /^(?:(?:oi|ola|e ai) )?(bom dia|boa tarde|boa noite)(?: (.+))?$/;
const GREETING_FILLER = new Set([
  "aurora",
  "aurora",
  "tudo",
  "bem",
  "bom",
  "td",
  "como",
  "vai",
  "voce",
  "esta",
  "e",
  "ai",
  "ta",
  "por",
  "favor",
  "com",
]);

/** Saudação de período (com/sem nome da Aurora e "tudo bem"), sem pedido embutido. */
function isPeriodGreeting(normalized: string): boolean {
  // O normalizador preserva pontos ("aurora."); aqui só importam as palavras.
  const words = normalized.replace(/[.\s]+/g, " ").trim();
  const withoutWake = words.replace(/^aurora /, "");
  const match = GREETING_PATTERN.exec(withoutWake);
  if (!match) return false;
  const rest = match[2]?.split(" ") ?? [];
  return rest.every((word) => GREETING_FILLER.has(word) || WAKE_WORDS.includes(word));
}

function classifyPersonalIntent(command: string, normalized: string): VoiceIntent | null {
  if (/\b(atualiza|atualizar|sincroniza|sincronizar)\b.*\be\s*mails?\b/.test(normalized)) {
    return { kind: "personal", command, action: "refresh_emails" };
  }
  if (/\b(atualiza|atualizar)\b.*\bnoticias\b/.test(normalized)) {
    return { kind: "personal", command, action: "refresh_news" };
  }
  // O "bom dia" falado é o briefing da Aurora (morningBriefing); o digest
  // pessoal antigo segue acessível por estas frases.
  if (/\b(morning digest|digest do dia|digest pessoal|resumo pessoal)\b/.test(normalized)) {
    return { kind: "personal", command, action: "digest" };
  }
  if (/\b(proximo compromisso|proxima reuniao|qual e o proximo evento)\b/.test(normalized)) {
    return { kind: "personal", command, action: "next_event" };
  }
  const otherDate = mentionsOtherDate(normalized);
  if (!otherDate && /\b(agenda da semana|proximos dias|agenda semanal)\b/.test(normalized)) {
    return { kind: "personal", command, action: "calendar_week" };
  }
  if (
    !otherDate &&
    /\b(minha agenda|o que (eu )?tenho hoje|compromissos de hoje|agenda de hoje)\b/.test(normalized)
  ) {
    return { kind: "personal", command, action: "calendar_today" };
  }
  if (/\b(tem e ?mail importante|emails? importantes?|emails? de acao)\b/.test(normalized)) {
    return { kind: "personal", command, action: "important_emails" };
  }
  if (/\b(meus e ?mails?|minha caixa de entrada|quantos e ?mails?)\b/.test(normalized)) {
    return { kind: "personal", command, action: "emails" };
  }
  const topic = /\bnoticias\s+(?:de|sobre)\s+(.+)$/.exec(normalized)?.[1]?.trim();
  if (topic) return { kind: "personal", command, action: "news", topic };
  if (/\b(noticias|manchetes|radar)\b/.test(normalized)) {
    return { kind: "personal", command, action: "news" };
  }
  return null;
}

/** Chamada explícita ao Aurora → orquestrador volta a responder. */
// ---------------------------------------------------------------------------
// Aprovação por voz (RF-18/RF-21)
// ---------------------------------------------------------------------------

const APPROVE_PHRASES = new Set([
  "confirma",
  "confirmo",
  "confirmado",
  "sim",
  "sim pode",
  "pode",
  "pode sim",
  "pode fazer",
  "pode mandar",
  "pode executar",
  "manda ver",
]);

const DENY_PHRASES = new Set([
  "nao",
  "nao quero",
  "nega",
  "negar",
  "cancela",
  "cancele",
  "cancelar",
  "deixa",
  "deixa quieto",
  "deixa pra la",
  "esquece",
]);

// "confirma push" / "confirma derrubar": o backend valida a frase específica.
const SPECIFIC_CONFIRM_PATTERN = /^confirm(?:a|o|ar) [\p{L}\p{N}]+(?: [\p{L}\p{N}]+)?$/u;

function stripWakeWord(normalized: string): string {
  for (const wake of [...new Set([...WAKE_WORDS, "aurora"])]) {
    const prefix = `${normalizeVoiceText(wake)} `;
    if (normalized.startsWith(prefix)) return normalized.slice(prefix.length).trim();
  }
  return normalized;
}

function cleanApprovalText(text: string): string {
  return normalizeVoiceInput(text)
    .normalized.replace(/[.\s]+/g, " ")
    .trim();
}

/** `needle` aparece em `haystack` como sequência contígua de palavras (qualquer tamanho). */
function containsWordRun(haystack: string[], needle: string[]): boolean {
  if (needle.length === 0 || needle.length > haystack.length) return false;
  for (let start = 0; start + needle.length <= haystack.length; start += 1) {
    if (needle.every((word, offset) => haystack[start + offset] === word)) return true;
  }
  return false;
}

/**
 * Eco do TTS: a transcrição é a fala inteira da Aurora ou qualquer trecho contíguo
 * dela (início, meio ou fim), com qualquer número de palavras. A pergunta falada não
 * contém as palavras de aprovação ("sim", "confirma"...), então um "sim" real nunca
 * é confundido com eco.
 */
export function isSpokenEcho(heard: string, lastSpoken: string): boolean {
  const said = cleanApprovalText(heard);
  const spoken = cleanApprovalText(lastSpoken);
  if (!said || !spoken) return false;
  return containsWordRun(spoken.split(" "), said.split(" "));
}

/**
 * Classifica a fala como resposta de aprovação. Conservador: só frases curtas e
 * inequívocas aprovam/negam; qualquer outra coisa (inclusive eco do TTS) é
 * "other" — o que, havendo pendência, a cancela e segue o fluxo normal.
 */
export function classifyApprovalReply(text: string, lastSpoken?: string): ApprovalReply {
  const cleaned = cleanApprovalText(text);
  if (!cleaned) return "other";
  if (lastSpoken && isSpokenEcho(cleaned, lastSpoken)) return "other";
  const reply = stripWakeWord(cleaned);
  if (APPROVE_PHRASES.has(reply) || SPECIFIC_CONFIRM_PATTERN.test(reply)) return "approve";
  if (DENY_PHRASES.has(reply)) return "deny";
  return "other";
}

// ---------------------------------------------------------------------------
// Fala de app delegada ao backend (RF-09)
// ---------------------------------------------------------------------------

const LOCAL_AGENT_VERBS = new Set([
  "abre",
  "abra",
  "abrir",
  "fecha",
  "feche",
  "fechar",
  "inicia",
  "inicie",
  "iniciar",
  "entra",
  "entre",
  "entrar",
]);

const LOCAL_AGENT_TARGETS = [
  "spotify",
  "pasta",
  "bloco de notas",
  "notepad",
  "calculadora",
  "reuniao",
  "teams",
  "discord",
  "slack",
  "zoom",
  "whatsapp",
  "explorador de arquivos",
  "terminal",
];

/** Quantas palavras iniciais podem anteceder o verbo (wake word, "por favor"). */
const LOCAL_AGENT_VERB_WINDOW = 3;

function matchesLocalAgentCommand(normalized: string): boolean {
  const words = normalized.split(" ");
  const verbIndex = words
    .slice(0, LOCAL_AGENT_VERB_WINDOW)
    .findIndex((w) => LOCAL_AGENT_VERBS.has(w));
  if (verbIndex < 0) return false;
  const rest = ` ${words.slice(verbIndex + 1).join(" ")} `;
  return LOCAL_AGENT_TARGETS.some((target) => rest.includes(` ${target} `));
}

function classifyAuroraIntent(command: string, normalized: string): VoiceIntent {
  if (includesAny(normalized, FEEDBACK_ROUND_TERMS)) return { kind: "feedbackRound", command };
  if (includesAny(normalized, TASK_TERMS)) return { kind: "tasks", command };
  if (includesAny(normalized, BRIEFING_TERMS) || includesAny(normalized, ACTION_TERMS)) {
    return { kind: "briefing", command, targetAgentId: "aurora" };
  }
  // "Aurora" isolado apenas abre o canal. Com conteúdo adicional, conversa
  // diretamente com o orquestrador sem iniciar Conselho/briefing coletivo.
  const withoutWakeWord = WAKE_WORDS.reduce(
    (value, wakeWord) => value.replace(normalizeVoiceText(wakeWord), " "),
    normalized
  )
    .replace(/\s+/g, " ")
    .trim();
  if (!withoutWakeWord) return { kind: "switchAgent", command, targetAgentId: "aurora" };
  return { kind: "briefing", command, targetAgentId: "aurora", flavor: "chat" };
}

interface CapabilityIntent {
  capability: string;
  targetAgentId: string;
  terms: string[];
  contexts: string[];
  likelyTranscriptionErrors?: string[];
}

/** Registro único das capacidades faladas de alto nível no cliente. */
export const VOICE_CAPABILITY_REGISTRY: CapabilityIntent[] = [
  {
    capability: "create_social_carousel",
    targetAgentId: "eco",
    terms: [
      "carrossel",
      "sequencia de cards",
      "sequencia de posts",
      "sequencia de publicacoes",
      "post para instagram",
      "conteudo para instagram",
      "cards para instagram",
      "slides para instagram",
      "conteudo em cards",
      "publicacao em paginas",
      "post de varias imagens",
      "publicacao com varias imagens",
      "varias paginas",
      "oito paginas",
      "oito slides",
      "formato de slides",
      "passar para o lado",
      "instagram",
      "linkedin",
      "rede social",
      "redes sociais",
      "publicacao para amanha",
      "divulgar este projeto",
      "legenda",
      "engajamento",
    ],
    likelyTranscriptionErrors: ["carro ceu", "carrocel", "carrosel", "cara o ceu", "carrousel"],
    contexts: ["instagram", "linkedin", "marketing", "redes sociais", "conteudo"],
  },
  {
    capability: "software_architecture",
    targetAgentId: "pilar",
    terms: [
      "arquitetura de software",
      "arquitetura",
      "refatoracao",
      "codigo",
      "api",
      "backend",
      "frontend",
      "codex",
    ],
    contexts: ["desenvolvimento", "projeto", "software"],
  },
  {
    capability: "software_quality",
    targetAgentId: "crivo",
    terms: ["testes", "teste automatizado", "qualidade", "regressao", "cobertura"],
    contexts: ["software", "qa"],
  },
  {
    capability: "debug_software",
    targetAgentId: "sonda",
    terms: ["debug", "bug", "erro", "falha", "traceback", "latencia", "travando"],
    contexts: ["software", "execucao"],
  },
  {
    capability: "research",
    targetAgentId: "vigia",
    terms: ["pesquisar", "pesquisa", "tendencia", "concorrentes", "mercado"],
    contexts: ["pesquisa", "tendencias"],
  },
];

const GENERIC_COMMAND_PATTERN =
  /\b(?:analise|analisar|ajude|ajudar|como|corrija|corrigir|crie|criar|escreva|escrever|explique|explicar|gere|gerar|implemente|implementar|planeje|planejar|por que|qual|quero|revise|revisar)\b/;

function matchCapabilityIntent(command: string, normalized: string): VoiceIntent | null {
  const scored = VOICE_CAPABILITY_REGISTRY.map((capability) => ({
    ...capability,
    score: capability.terms.filter((term) => includesAny(normalized, [term])).length,
  }))
    .filter((capability) => capability.score > 0)
    .sort((a, b) => b.score - a.score || a.targetAgentId.localeCompare(b.targetAgentId));
  if (!scored.length) return null;
  const selected = scored[0];
  if (selected.capability === "create_social_carousel") {
    const hasPlatform = /\b(instagram|linkedin|facebook|tiktok|youtube)\b/.test(normalized);
    const hasTopic = /\b(?:sobre|assunto|tema)\s+\S+/.test(normalized);
    if (
      /\b(?:divulgar|promover)\b/.test(normalized) &&
      !/\b(?:carrossel|cards?|slides?|post)\b/.test(normalized)
    ) {
      return {
        kind: "clarify",
        command,
        capability: selected.capability,
        targetAgentId: selected.targetAgentId,
        question: "Você prefere uma campanha, um post único ou um carrossel?",
      };
    }
    if (!hasPlatform && !hasTopic) {
      return {
        kind: "clarify",
        command,
        capability: selected.capability,
        targetAgentId: selected.targetAgentId,
        question: "Para qual rede e sobre qual assunto?",
      };
    }
    if (!hasPlatform) {
      return {
        kind: "clarify",
        command,
        capability: selected.capability,
        targetAgentId: selected.targetAgentId,
        question: "Para qual rede você quer esse conteúdo?",
      };
    }
    if (!hasTopic) {
      return {
        kind: "clarify",
        command,
        capability: selected.capability,
        targetAgentId: selected.targetAgentId,
        question: "Qual é o assunto principal do conteúdo?",
      };
    }
  }
  return {
    kind: "briefing",
    command,
    targetAgentId: selected.targetAgentId,
    flavor: "chat",
  };
}

const STUDIO_NAME_TERMS = [
  "estudio de prompt",
  "estudio de prompts",
  "estudio do prompt",
  "estudio de promp",
];
const STUDIO_HELP_WORDS = ["ajuda", "ajude", "ajudar", "ajudo", "auxilia", "auxilie", "auxiliar"];
const STUDIO_WRITE_WORDS = [
  "escrever",
  "escreve",
  "criar",
  "montar",
  "fazer",
  "elaborar",
  "redigir",
  "melhorar",
  "preparar",
  "gerar",
];
const PROMPT_WORD_PATTERN = /\bprompts?\b/;
const STUDIO_DESCRIPTION_PATTERN = /\bprompts?\s+(?:para|pra|de|do|da|sobre|que)\s+(\S.*)$/i;

/** Intent determinística do Estúdio de Prompt: nome do painel ou pedido de ajuda com prompt. */
function classifyStudioIntent(command: string, normalized: string): VoiceIntent | null {
  const words = new Set(normalized.split(/\s+/));
  const asksHelp =
    PROMPT_WORD_PATTERN.test(normalized) &&
    STUDIO_HELP_WORDS.some((word) => words.has(word)) &&
    STUDIO_WRITE_WORDS.some((word) => words.has(word));
  if (!asksHelp && !includesAny(normalized, STUDIO_NAME_TERMS)) return null;
  const description = STUDIO_DESCRIPTION_PATTERN.exec(command)?.[1];
  const cleaned = description ? cleanCapture(description) : "";
  return { kind: "studioPrompt", command, description: cleaned || undefined };
}

export function classifyVoiceCommand(
  command: string,
  agents: Agent[] = [],
  contextAgentId?: string,
  options: ClassifyOptions = {}
): VoiceIntent {
  const normalized = normalizeVoiceInput(command).normalized;
  if (!normalized) return { kind: "none", command };

  // Pendência aberta: aprovar/negar precede QUALQUER outro intent (RF-18).
  if (options.pendingApproval) {
    const decision = classifyApprovalReply(command, options.lastSpoken);
    if (decision !== "other") return { kind: "approvalReply", command, decision };
  }

  if (isPeriodGreeting(normalized)) return { kind: "morningBriefing", command };

  const studio = classifyStudioIntent(command, normalized);
  if (studio) return studio;

  if (includesAny(normalized, DAILY_COUNCIL_TERMS)) {
    return { kind: "briefing", command, flavor: "status" };
  }

  if (/\b(?:organizar|planejar)\b.*\bsemana\b/.test(normalized)) {
    return { kind: "personal", command, action: "calendar_week" };
  }

  const targetAgentId = matchAgent(normalized, agents);
  const utility = classifyUtilityIntent(command, normalized, targetAgentId);
  if (utility) return utility;
  const personal = classifyPersonalIntent(command, normalized);
  if (personal) return personal;

  // Orca/projetos rodando: a Aurora consulta de verdade; vence o agente em foco e o nome "Projetos".
  // "abra o Orca" segue como app local (utilitário acima), por isso este desvio vem depois dele.
  if (isOrcaQuery(normalized)) return { kind: "none", command };

  // "quais projetos eu tenho" / "atualiza meus projetos": a Aurora lista e sincroniza a descoberta pelo disco;
  // vence o agente em foco e o nome "Projetos". O Orca (acima) tem precedência quando ambos casam.
  if (isProjectsQuery(normalized)) return { kind: "none", command };

  // App fora do catálogo da UI: o backend resolve. Só sem agente chamado.
  const calledAgent = targetAgentId && targetAgentId !== "aurora";
  if (!calledAgent && !options.skipLocalAgent && matchesLocalAgentCommand(normalized)) {
    return { kind: "localAgent", command };
  }

  // O estado de tarefas só é consultado quando o usuário pede status/feedback;
  // qualquer outra mensagem é conversa ("chat") — sem relatório de tarefas.
  const statusRequested =
    includesAny(normalized, TASK_TERMS) ||
    includesAny(normalized, BRIEFING_TERMS) ||
    includesAny(normalized, STATUS_TERMS);
  const flavor: BriefingFlavor = statusRequested ? "status" : "chat";

  // Chamada explícita a um agente específico → ele se torna o agente ativo.
  if (targetAgentId && targetAgentId !== "aurora") {
    return { kind: "briefing", command, targetAgentId, flavor };
  }

  const capability = matchCapabilityIntent(command, normalized);
  if (targetAgentId === "aurora") {
    if (capability) return capability;
    return classifyAuroraIntent(command, normalized);
  }

  if (capability) return capability;

  // Sem chamada explícita e com um agente ativo (não orquestrador): a conversa
  // continua com ele. O Aurora não assume a resposta.
  if (contextAgentId && contextAgentId !== "aurora") {
    return { kind: "briefing", command, targetAgentId: contextAgentId, flavor };
  }

  if (includesAny(normalized, TASK_TERMS)) return { kind: "tasks", command };
  const hasWakeAction =
    includesAny(normalized, WAKE_WORDS) && includesAny(normalized, ACTION_TERMS);
  if (includesAny(normalized, BRIEFING_TERMS) || hasWakeAction) {
    // Sem flavor o backend assumia `full` e desfilava os 15 especialistas por
    // causa de uma palavra como "hoje" ou "agenda". O conselho completo só roda
    // por ordem explícita (DAILY_COUNCIL_TERMS, tratado no topo). Aqui é
    // conversa: o orquestrador puxa o que precisar e responde direto.
    return { kind: "briefing", command, targetAgentId: "aurora", flavor: "chat" };
  }

  // Pedido acionável com baixa confiança: envia uma conversa compacta ao
  // orquestrador. O backend tenta o classificador semântico somente nesse caso.
  if (GENERIC_COMMAND_PATTERN.test(normalized)) {
    return { kind: "briefing", command, targetAgentId: "aurora", flavor: "chat" };
  }

  return { kind: "none", command };
}

/** Encontra um agente pelo texto livre (para uso no wizard). */
export function matchAgentFromText(raw: string, agents: Agent[]): string | undefined {
  return matchAgent(normalizeVoiceText(raw), agents);
}

/** Interpreta prioridade a partir de texto falado. */
export function parsePriority(text: string): "high" | "medium" | "low" {
  const n = normalizeVoiceText(text);
  if (
    n.includes("alta") ||
    n.includes("alto") ||
    n.includes("urgente") ||
    n.includes("critico") ||
    n.includes("high")
  )
    return "high";
  if (n.includes("baixa") || n.includes("baixo") || n.includes("low")) return "low";
  return "medium";
}

/** Interpreta data a partir de texto falado. Retorna ISO string YYYY-MM-DD ou null. */
export function parseDate(text: string): string | null {
  const n = normalizeVoiceText(text);
  if (
    n.includes("pular") ||
    n.includes("sem data") ||
    n.includes("nao sei") ||
    n.includes("nao tenho")
  )
    return null;
  const today = new Date();
  const pad = (d: Date) => d.toISOString().slice(0, 10);
  if (n.includes("hoje")) return pad(today);
  if (n.includes("depois de amanha")) {
    const d = new Date(today);
    d.setDate(d.getDate() + 2);
    return pad(d);
  }
  if (n.includes("amanha")) {
    const d = new Date(today);
    d.setDate(d.getDate() + 1);
    return pad(d);
  }
  if (n.includes("proxima semana") || n.includes("semana que vem")) {
    const d = new Date(today);
    d.setDate(d.getDate() + 7);
    return pad(d);
  }
  const dayPattern = /\bdia\s+(\d{1,2})\b/;
  const numPattern = /\b(\d{1,2})\b/;
  const dayMatch = dayPattern.exec(n) ?? numPattern.exec(n);
  if (dayMatch) {
    const day = Number.parseInt(dayMatch[1]);
    if (day >= 1 && day <= 31) {
      const d = new Date(today.getFullYear(), today.getMonth(), day);
      if (d <= today) d.setMonth(d.getMonth() + 1);
      return pad(d);
    }
  }
  return null;
}
