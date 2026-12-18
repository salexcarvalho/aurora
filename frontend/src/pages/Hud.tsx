import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { useBriefingStream } from "../lib/useBriefingStream";
import { useVoice, type VoiceApi } from "../lib/useVoice";
import {
  classifyVoiceCommand,
  parsePriority,
  parseDate,
  matchAgentFromText,
  normalizeVoiceText,
  type BriefingFlavor,
  type BrowserIntentAction,
  type PersonalIntentAction,
  type VoiceIntent,
} from "../lib/voiceIntents";
import type { HistoryLine } from "../lib/useBriefingStream";
import { AURORA_ID, nextActiveAgent, resolveResponder, logAgentEvent } from "../lib/agentSession";
import { shortGreeting } from "../lib/greeting";
import { useOptionalAuth } from "../lib/auth";
import { useMorningRoutine } from "../lib/useMorningRoutine";
import { AGENDA_SYNC_START_MESSAGE, syncAgenda } from "../lib/agendaSync";
import { MorningBriefingPanel } from "../components/hud/MorningBriefingPanel";
import { readScreenWithAgent, ScreenCaptureError } from "../lib/screenReader";
import { AuroraOrb } from "../components/aurora/AuroraOrb";
import {
  deriveOrbAudio,
  ORB_STATE_LABEL,
  type AuroraOrbState as OrbState,
} from "../components/aurora/orbModel";
import type { ChatLine } from "../components/hud/chatLine";
import { BootOverlay } from "../components/hud/BootOverlay";
import { AuroraStage } from "../components/hud/AuroraStage";
import { AuroraReply } from "../components/hud/AuroraReply";
import { AuroraPill } from "../components/hud/AuroraPill";
import { EstudioPromptHost } from "../features/estudio-prompt/EstudioPromptHost";
import type { StudioSeed } from "../features/estudio-prompt/EstudioPromptDialog";
import { PERM_MANAGE } from "../features/aurora-sessions/ui";
import { AuroraHistoryDrawer } from "../components/hud/AuroraHistoryDrawer";
import { AuroraStatusDrawer } from "../components/hud/AuroraStatusDrawer";
import { HudNotice } from "../components/hud/HudNotice";
import { pickHudNotice } from "../components/hud/hudNotice";
import { useHudFeed } from "../components/hud/hudFeed";
import type { AuroraChatChannel, AuroraPlanDecisionResult } from "../types/aurora";
import type { Task } from "../types";
import { BRAND } from "../config/brand";
import { createClientId } from "../lib/id";
import { ROUTES } from "../config/routes";
import { playVoiceCue } from "../lib/voiceIdentity";
import { useClapActivation } from "../lib/useClapActivation";
import { useAuroraChat, type AuroraChatController } from "../lib/useAuroraChat";
import { routesPanelToAurora, routesVoiceToAurora } from "../lib/auroraRouting";
import { useVoicePreferences } from "../lib/useVoicePreferences";
import {
  completeInteraction,
  cancelInteraction,
  ensureInteraction,
  failInteraction,
  recordInteractionEvent,
  startInteraction,
  updateInteraction,
  useInteractionDiagnostics,
} from "../lib/interactionDiagnostics";
import { normalizeVoiceInput } from "../lib/voiceGlossary";
import { LocalActionApproval } from "../components/LocalActionApproval";
import type { LocalPending } from "../lib/localAgentsApi";
import {
  decideApproval,
  fetchOpenPending,
  hasLocalAgentToolCall,
  msUntilExpiry,
  planPendingTurn,
  triesLocalFirst,
  tryResolveLocal,
} from "../lib/localAgentFlow";

const LOCAL_AGENT_LABEL = "Agente local";

type TaskWizardStep = "title" | "project" | "agent" | "priority" | "startDate" | "endDate";
interface TaskWizardData {
  step: TaskWizardStep;
  title: string;
  projectId: string | null;
  projectName: string | null;
  agentId: string | null;
  priority: "high" | "medium" | "low";
  startDate: string | null;
  endDate: string | null;
}

const now = () => new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });

interface BrowserActArgs {
  url?: string;
  text?: string;
  target?: string;
}

/** Resposta curta e factual após evidência de sucesso da automação. */
function browserSuccessMessage(
  action: BrowserIntentAction | "open",
  args: BrowserActArgs,
  result: { url?: string | null }
): string {
  switch (action) {
    case "open":
      return "Abri o navegador.";
    case "new_window":
      return "Abri uma nova janela.";
    case "new_tab":
      return "Abri uma nova aba.";
    case "close_tab":
      return "Fechei a aba.";
    case "navigate":
      return `Acessei ${result.url ? new URL(result.url).hostname.replace(/^www\./, "") : "a página"}.`;
    case "type":
      return "Digitei o texto solicitado.";
    case "search":
      return `Pesquisei por "${args.text}".`;
    case "click":
      return `Cliquei em "${args.target}".`;
    case "back":
      return "Voltei para a página anterior.";
    default:
      return "Atualizei a página.";
  }
}

const priorityOrder = { high: 0, medium: 1, low: 2 };

function formatTasks(tasks: Task[]) {
  const ordered = [...tasks].sort((a, b) => priorityOrder[a.priority] - priorityOrder[b.priority]);
  if (ordered.length === 0) return "Nenhuma tarefa aberta no momento.";

  const topTasks = ordered
    .slice(0, 6)
    .map((task, index) => {
      const project = task.project_name ? ` em ${task.project_name}` : "";
      return `${index + 1}. ${task.title}${project}`;
    })
    .join(" ");
  const remaining = ordered.length > 6 ? ` Mais ${ordered.length - 6} ficam na fila.` : "";
  return `Você tem ${ordered.length} tarefa${ordered.length === 1 ? "" : "s"} aberta${ordered.length === 1 ? "" : "s"}. ${topTasks}${remaining}`;
}

export function Hud() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.listAgents });
  const tasks = useQuery({
    queryKey: ["tasks", "open"],
    queryFn: () => api.listTasks({ status: "open" }),
  });
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.listProjects });
  const personalSummary = useQuery({
    queryKey: ["personal-summary"],
    queryFn: api.personalSummary,
    retry: false,
  });
  const briefing = useBriefingStream();
  const interaction = useInteractionDiagnostics();

  const [voiceMode, setVoiceMode] = useState(false);
  const [booted, setBooted] = useState(false);
  const [lines, setLines] = useState<ChatLine[]>([]);
  const [commands, setCommands] = useState(0);
  const [focusedAgentId, setFocusedAgentId] = useState<string | null>("aurora");
  const spokenRef = useRef<Set<string>>(new Set());
  const triggeredRef = useRef(false);
  const voiceRef = useRef<VoiceApi | null>(null);
  const activationSequenceRef = useRef(0);
  const [taskWizard, setTaskWizard] = useState<TaskWizardData | null>(null);
  const [voicePreferences, updateVoicePreferences] = useVoicePreferences();
  const taskWizardRef = useRef<TaskWizardData | null>(null);
  void taskWizard; // estado usado para re-render do indicador visual (futuro)

  // Agentes locais (RF-09/RF-18): pendência de aprovação, "desligado" na sessão
  // (503) e última fala da Aurora (eco do TTS nunca vale como aprovação).
  const [localPending, setLocalPending] = useState<LocalPending | null>(null);
  const localPendingRef = useRef<LocalPending | null>(null);
  const localDisabledRef = useRef(false);
  const lastSpokenRef = useRef("");
  const speechEndedAtRef = useRef<number | undefined>(undefined);
  const decidingRef = useRef(false);
  const [deciding, setDeciding] = useState(false);
  const updateLocalPending = useCallback((next: LocalPending | null) => {
    localPendingRef.current = next;
    setLocalPending(next);
  }, []);

  const agentById = (id?: string | null) => agents.data?.find((a) => a.id === id);

  // Ref do agente ativo — evita closures desatualizadas nos handlers de voz.
  const focusedRef = useRef<string>(AURORA_ID);
  useEffect(() => {
    focusedRef.current = focusedAgentId ?? AURORA_ID;
  }, [focusedAgentId]);

  const pushLine = useCallback((l: Omit<ChatLine, "id" | "time">) => {
    setLines((prev) => [...prev, { ...l, id: createClientId("chat"), time: now() }]);
  }, []);

  /**
   * Responde como o agente ATIVO (fonte única: focusedRef). Garante que nome
   * exibido, voz e cor pertencem ao mesmo agente; divergências são logadas.
   */
  const respondAsActive = useCallback(
    (text: string, label?: string, options?: { url?: string; speak?: boolean }) => {
      const { agentId: internalAgentId } = resolveResponder(focusedRef.current);
      logAgentEvent("respond", {
        responderAgentId: AURORA_ID,
        internalAgentId,
        label: label ?? null,
      });
      pushLine({
        who: "aurora",
        name: label ? `${BRAND.orchestratorName} · ${label}` : BRAND.orchestratorName,
        text,
        url: options?.url,
      });
      if (options?.speak !== false && voiceMode) {
        voiceRef.current?.speak(text, {
          agentId: AURORA_ID,
          label: label ?? BRAND.orchestratorName,
        });
      } else if (options?.speak !== false) {
        completeInteraction({ stage: "response" });
      }
    },
    [agents.data, pushLine, voiceMode]
  );

  // Rotina "Aurora, bom dia": cartão + fala. A marca do dia (primeira ativação)
  // vem do backend, com cache local por usuário+data como fallback.
  const auth = useOptionalAuth();
  const userName = auth?.user?.name;
  const speakMorning = useCallback(
    (text: string) => {
      pushLine({ who: "aurora", name: BRAND.orchestratorName, text });
      voiceRef.current?.speak(text, {
        agentId: AURORA_ID,
        label: BRAND.orchestratorName,
        listenAfter: true,
      });
    },
    [pushLine]
  );
  const morning = useMorningRoutine({ userId: auth?.user?.id, speak: speakMorning });

  // Memória de curto prazo: últimas trocas da conversa (sem conteúdo sensível,
  // são as mesmas linhas já exibidas no painel).
  const linesRef = useRef<ChatLine[]>([]);
  useEffect(() => {
    linesRef.current = lines;
  }, [lines]);

  const recentHistory = useCallback((): HistoryLine[] => {
    return linesRef.current.slice(-6).map((l) => ({
      role: l.who === "user" ? ("user" as const) : ("agent" as const),
      text: l.text.slice(0, 300),
    }));
  }, []);

  const startBriefing = useCallback(
    (command?: string, targetAgentId?: string, flavor?: BriefingFlavor) => {
      // O agente chamado vira o ativo; protocolo completo é fluxo do Aurora.
      const nextActive = nextActiveAgent(focusedRef.current, targetAgentId ?? AURORA_ID);
      // Conversa simples usa o Aurora como alvo lógico. O Chief pode consultar
      // um especialista internamente sem transformar isso em Conselho Diário.
      const backendTarget =
        flavor === "chat"
          ? (targetAgentId ?? AURORA_ID)
          : !targetAgentId || targetAgentId === AURORA_ID
            ? undefined
            : targetAgentId;
      // Conversa direcionada vai como "chat" (sem relatório de tarefas);
      // pedido de status/protocolo segue o fluxo de tarefas existente.
      const mode = flavor === "chat" ? "chat" : "full";
      const history = mode === "chat" ? recentHistory() : [];
      const targetRole =
        backendTarget && backendTarget !== AURORA_ID ? agentById(backendTarget)?.role : null;
      const alreadyActive = backendTarget === focusedRef.current;
      logAgentEvent("briefing-start", {
        calledAgentId: targetAgentId ?? null,
        previousActiveAgentId: focusedRef.current,
        activeAgentId: nextActive,
        mode,
      });
      spokenRef.current = new Set();
      setFocusedAgentId(nextActive);
      setCommands((c) => c + 1);
      if (command) pushLine({ who: "user", text: command });
      // Evita repetir "Acionando X." a cada turno de conversa com o mesmo agente.
      if (!(mode === "chat" && alreadyActive)) {
        pushLine({
          who: "aurora",
          name: BRAND.orchestratorName,
          text:
            mode === "chat"
              ? targetRole
                ? `Analisando com a especialidade de ${targetRole}.`
                : "Entendido. Analisando seu pedido…"
              : `Iniciando ${BRAND.protocolName}. Acionando os agentes…`,
        });
      }
      briefing.start(command, backendTarget, mode, history);
    },
    [briefing, pushLine, recentHistory, agents.data]
  );

  const listOpenTasks = useCallback(
    async (command?: string) => {
      setCommands((c) => c + 1);
      if (command) pushLine({ who: "user", text: command });
      respondAsActive("Consultando suas tarefas abertas…", "Tarefas", { speak: false });
      try {
        const tasks = await api.listTasks({ status: "open" });
        respondAsActive(formatTasks(tasks), "Tarefas");
      } catch (err) {
        const message = err instanceof Error ? err.message : "Não consegui carregar as tarefas.";
        respondAsActive(message, "Tarefas");
      }
    },
    [pushLine, respondAsActive]
  );

  const handlePersonalCommand = useCallback(
    async (action: PersonalIntentAction, command: string, topic?: string) => {
      setCommands((count) => count + 1);
      pushLine({ who: "user", text: command });
      try {
        if (action === "calendar_today" || action === "calendar_week" || action === "next_event") {
          const events = await api.listCalendar();
          const current = new Date();
          const future = events.filter((event) => new Date(event.ends_at) >= current);
          const today = future.filter(
            (event) => new Date(event.starts_at).toDateString() === current.toDateString()
          );
          if (action === "next_event") {
            const next = future.find((event) => new Date(event.starts_at) >= current);
            respondAsActive(
              next
                ? `Seu próximo compromisso é ${next.title}, ${next.all_day ? "durante todo o dia" : `às ${new Date(next.starts_at).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}`}.`
                : "Não há próximo compromisso na janela sincronizada.",
              "Agenda"
            );
          } else {
            const selected = action === "calendar_today" ? today : future.slice(0, 8);
            const label = action === "calendar_today" ? "hoje" : "nos próximos dias";
            respondAsActive(
              selected.length
                ? `Você tem ${selected.length} compromisso${selected.length === 1 ? "" : "s"} ${label}: ${selected.map((event) => `${event.all_day ? "dia todo" : new Date(event.starts_at).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}, ${event.title}`).join("; ")}.`
                : `Não há compromissos ${label}.`,
              "Agenda"
            );
          }
          return;
        }
        if (action === "emails" || action === "important_emails") {
          const emails = await api.listEmails();
          const actions = emails.filter((email) => email.bucket === "acao");
          const info = emails.filter((email) => email.bucket === "info").length;
          const noise = emails.filter((email) => email.bucket === "ruido").length;
          if (action === "important_emails") {
            respondAsActive(
              actions.length
                ? `Há ${actions.length} e-mail${actions.length === 1 ? "" : "s"} pedindo ação: ${actions
                    .slice(0, 5)
                    .map((email) => email.summary || email.subject)
                    .join("; ")}.`
                : "Ótimo: não há e-mails pendentes no balde de ação.",
              "E-mails"
            );
          } else {
            respondAsActive(
              `Sua caixa tem ${actions.length} em ação, ${info} informativos e ${noise} classificados como ruído.`,
              "E-mails"
            );
          }
          return;
        }
        if (action === "news") {
          const [topics, items] = await Promise.all([api.listNewsTopics(), api.listNews()]);
          const selected = topic
            ? topics.filter(
                (item) =>
                  normalizeVoiceText(item.display_name).includes(topic) ||
                  normalizeVoiceText(item.query).includes(topic)
              )
            : topics;
          const headlines = selected.flatMap((item) =>
            items.filter((news) => news.topic_id === item.id).slice(0, 3)
          );
          respondAsActive(
            headlines.length
              ? `No radar: ${headlines
                  .slice(0, 6)
                  .map((item) => item.title.replace(/\s+-\s+[^-]+$/, ""))
                  .join("; ")}.`
              : "Ainda não há manchetes em cache para esse assunto.",
            "Notícias"
          );
          return;
        }
        if (action === "digest") {
          const digest = await api.generateDigest(true);
          respondAsActive(digest.content, "Resumo pessoal");
          window.localStorage.setItem("aurora.last_digest", digest.digest_date);
          return;
        }
        if (action === "refresh_emails") {
          const accounts = (await api.listIntegrationAccounts()).filter((account) =>
            account.capabilities_json.includes("mail")
          );
          const results = await Promise.all(
            accounts.map((account) => api.syncIntegrationAccount(account.id))
          );
          void personalSummary.refetch();
          const failed = results.filter((result) => result.status !== "connected");
          respondAsActive(
            failed.length
              ? `${results.length - failed.length} contas atualizadas e ${failed.length} com erro.`
              : `${results.length} contas de e-mail atualizadas.`,
            "E-mails"
          );
          return;
        }
        if (action === "refresh_news") {
          const result = await api.refreshNews();
          void personalSummary.refetch();
          respondAsActive(
            `${result.headlines} manchetes atualizadas em ${result.topics} assuntos.`,
            "Notícias"
          );
        }
      } catch (error) {
        respondAsActive(
          error instanceof Error
            ? error.message
            : "Não consegui consultar seus dados pessoais agora.",
          "Integrações"
        );
      }
    },
    [personalSummary, pushLine, respondAsActive]
  );

  // --- Wizard de criação de tarefa ---
  const wizardAsk = useCallback(
    (question: string) => {
      const { agentId } = resolveResponder(focusedRef.current);
      // Um orquestrador só fala: o wizard não se apresenta como especialista.
      pushLine({
        who: agentId === AURORA_ID ? "aurora" : "agent",
        name: `${BRAND.orchestratorName} · Nova Tarefa`,
        text: question,
      });
      voiceRef.current?.speak(question, { agentId, label: "Nova Tarefa" });
    },
    [pushLine]
  );

  const createTaskFromWizard = useCallback(
    async (data: Omit<TaskWizardData, "step">) => {
      try {
        const task = await api.createTask({
          title: data.title,
          project_id: data.projectId ?? null,
          project_name: data.projectName ?? null,
          assignee_agent_id: data.agentId ?? null,
          priority: data.priority,
          start_date: data.startDate ?? null,
          end_date: data.endDate ?? null,
        });
        void tasks.refetch();
        setCommands((c) => c + 1);
        const assignedRole = agents.data?.find((a) => a.id === data.agentId)?.role;
        const response = assignedRole
          ? `Tarefa "${task.title}" criada e atribuída a ${assignedRole}.`
          : `Tarefa "${task.title}" criada com sucesso.`;
        respondAsActive(response, "Nova Tarefa");
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Não consegui criar a tarefa.";
        respondAsActive(msg, "Nova Tarefa");
      }
    },
    [agents.data, respondAsActive, tasks]
  );

  const handleWizardStep = useCallback(
    (answer: string) => {
      const wizard = taskWizardRef.current;
      if (!wizard) return;
      pushLine({ who: "user", text: answer });
      const norm = (s: string) =>
        s
          .toLowerCase()
          .normalize("NFD")
          .replace(/[\u0300-\u036f]/g, "");
      switch (wizard.step) {
        case "title": {
          const title = answer.trim() || "Nova tarefa";
          const updated: TaskWizardData = { ...wizard, step: "project", title };
          setTaskWizard(updated);
          taskWizardRef.current = updated;
          wizardAsk('Qual o projeto? Diga o nome ou "sem projeto".');
          break;
        }
        case "project": {
          const n = norm(answer);
          let projectId: string | null = null;
          let projectName: string | null = null;
          if (!n.includes("sem") && !n.includes("nenhum") && !n.includes("pular")) {
            const match = (projects.data ?? []).find((p) =>
              norm(p.name)
                .split(" ")
                .some((word) => word.length > 3 && n.includes(word))
            );
            projectId = match?.id ?? null;
            projectName = match?.name ?? answer.trim();
          }
          const updated: TaskWizardData = { ...wizard, step: "agent", projectId, projectName };
          setTaskWizard(updated);
          taskWizardRef.current = updated;
          wizardAsk('Qual o agente responsável? Diga o nome ou "nenhum".');
          break;
        }
        case "agent": {
          const n = norm(answer);
          let agentId: string | null = null;
          if (!n.includes("nenhum") && !n.includes("sem agente") && !n.includes("pular")) {
            agentId = matchAgentFromText(answer, agents.data ?? []) ?? null;
          }
          const updated: TaskWizardData = { ...wizard, step: "priority", agentId };
          setTaskWizard(updated);
          taskWizardRef.current = updated;
          wizardAsk("Qual a prioridade? Alta, média ou baixa?");
          break;
        }
        case "priority": {
          const priority = parsePriority(answer);
          const updated: TaskWizardData = { ...wizard, step: "startDate", priority };
          setTaskWizard(updated);
          taskWizardRef.current = updated;
          wizardAsk('Qual a data de início? Pode dizer "hoje", "amanhã", "dia 15" ou "pular".');
          break;
        }
        case "startDate": {
          const startDate = parseDate(answer);
          const updated: TaskWizardData = { ...wizard, step: "endDate", startDate };
          setTaskWizard(updated);
          taskWizardRef.current = updated;
          wizardAsk('Qual a data de entrega? Ou diga "pular".');
          break;
        }
        case "endDate": {
          const endDate = parseDate(answer);
          const { step: _step, ...data } = { ...wizard, endDate };
          void _step;
          setTaskWizard(null);
          taskWizardRef.current = null;
          void createTaskFromWizard(data);
          break;
        }
      }
    },
    [agents.data, createTaskFromWizard, projects.data, pushLine, wizardAsk]
  );

  const startTaskWizard = useCallback(() => {
    const initial: TaskWizardData = {
      step: "title",
      title: "",
      projectId: null,
      projectName: null,
      agentId: null,
      priority: "medium",
      startDate: null,
      endDate: null,
    };
    setTaskWizard(initial);
    taskWizardRef.current = initial;
    wizardAsk("Qual é o título da tarefa?");
  }, [wizardAsk]);

  /**
   * Rodada coletiva de feedback: todos os agentes habilitados respondem em
   * sequência sobre as próprias tarefas; ao final o Aurora volta a ser o ativo.
   * Uma rodada por vez — solicitação durante rodada ativa é ignorada (sem
   * respostas duplicadas), apenas registrada.
   */
  const startFeedbackRound = useCallback(
    (command?: string) => {
      if (triggeredRef.current || briefing.state === "running") {
        logAgentEvent("feedback-round-rejected", { reason: "round-already-running" });
        return;
      }
      triggeredRef.current = true;
      logAgentEvent("feedback-round-start", { previousActiveAgentId: focusedRef.current });
      spokenRef.current = new Set();
      setFocusedAgentId(AURORA_ID);
      setCommands((c) => c + 1);
      if (command) pushLine({ who: "user", text: command });
      pushLine({
        who: "aurora",
        name: BRAND.orchestratorName,
        text: "Iniciando rodada de feedback. Cada agente reportará suas tarefas…",
      });
      briefing.start(command, undefined, "feedback");
    },
    [briefing, pushLine]
  );

  /**
   * Abre uma URL aprovada no navegador. Confirma sucesso apenas com evidência
   * (window.open retornou janela); popup bloqueado → link clicável + clipboard.
   */
  const launchUrlInBrowser = useCallback(
    (url: string, label: string) => {
      // Sem "noopener" na string de features: com ele o Chrome retorna null
      // MESMO quando a aba abre, o que gerava falso "popup bloqueado".
      // A janela retornada é a evidência real; o opener é cortado em seguida.
      const win = window.open(url, "_blank");
      if (win) {
        win.opener = null;
        logAgentEvent("command-result", { action: "open-browser", status: "ok" });
        respondAsActive(`Abri o navegador em ${label}.`);
      } else {
        logAgentEvent("command-result", { action: "open-browser", status: "popup-blocked" });
        void navigator.clipboard?.writeText(url).catch(() => undefined);
        respondAsActive(
          `O navegador bloqueou a abertura automática. O endereço foi copiado — clique no link para abrir ${label}.`,
          "Navegação",
          { url }
        );
      }
    },
    [respondAsActive]
  );

  // Sessão de automação do navegador: uma por conversa, persistente entre
  // comandos ("abra o navegador" → "nova janela" → "pesquise…" na MESMA sessão).
  const browserSessionIdRef = useRef<string>(createClientId("browser"));
  const browserSessionActiveRef = useRef(false);

  /**
   * Executa uma ação na sessão de automação. Sucesso só com evidência do
   * backend. Indisponível (sem Playwright/ambiente Docker sem display) →
   * fallback real por aba quando a ação permite; senão, limitação específica.
   */
  const browserAct = useCallback(
    async (action: BrowserIntentAction | "open", args: BrowserActArgs = {}, command?: string) => {
      setCommands((c) => c + 1);
      if (command) pushLine({ who: "user", text: command });
      const sessionId = browserSessionIdRef.current;
      logAgentEvent("command-request", {
        action: `browser.${action}`,
        activeAgentId: focusedRef.current,
        sessionActive: browserSessionActiveRef.current,
      });
      try {
        // navegar/pesquisar sem sessão aberta → abre a sessão primeiro.
        if (!browserSessionActiveRef.current && (action === "navigate" || action === "search")) {
          const opened = await api.browserAct({ session_id: sessionId, action: "open" });
          if (opened.ok) browserSessionActiveRef.current = true;
        }
        const result = await api.browserAct({
          session_id: sessionId,
          action,
          url: args.url ?? null,
          text: args.text ?? null,
          target: args.target ?? null,
        });
        if (result.ok) {
          browserSessionActiveRef.current = true;
          logAgentEvent("command-result", { action: `browser.${action}`, status: "ok" });
          respondAsActive(browserSuccessMessage(action, args, result));
        } else {
          // falha específica do executor (elemento não achado, sessão fechada…)
          logAgentEvent("command-result", { action: `browser.${action}`, status: "failed" });
          respondAsActive(result.detail ?? "A ação no navegador falhou.");
        }
      } catch (err) {
        logAgentEvent("command-result", { action: `browser.${action}`, status: "unavailable" });
        browserSessionActiveRef.current = false;
        const fallbackUrl =
          action === "search" && args.text
            ? `https://www.google.com/search?q=${encodeURIComponent(args.text)}`
            : action === "navigate"
              ? args.url
              : action === "open"
                ? "https://www.google.com"
                : undefined;
        if (fallbackUrl) {
          // executa de forma real possível neste ambiente: nova aba
          launchUrlInBrowser(
            fallbackUrl,
            args.text ?? new URL(fallbackUrl).hostname.replace(/^www\./, "")
          );
        } else {
          respondAsActive(
            err instanceof Error
              ? err.message
              : "Automação do navegador indisponível neste ambiente."
          );
        }
      }
    },
    [launchUrlInBrowser, pushLine, respondAsActive]
  );

  /** Abre URL fora da sessão de automação: valida no backend, abre em aba. */
  const openUrlCommand = useCallback(
    (targetUrl: string, command: string) => {
      setCommands((c) => c + 1);
      pushLine({ who: "user", text: command });
      logAgentEvent("command-request", { action: "open-url", activeAgentId: focusedRef.current });
      // Backend valida/audita a URL; a abertura só é confirmada com evidência.
      void api
        .openUrlAutomation(targetUrl, true)
        .then((result) => {
          if (result.status === "approved" && result.url) {
            launchUrlInBrowser(result.url, new URL(result.url).hostname.replace(/^www\./, ""));
          } else {
            logAgentEvent("command-result", { action: "open-url", status: result.status });
            respondAsActive(result.reason ?? `Não consegui processar ${targetUrl}.`, "Navegação");
          }
        })
        .catch((err) => {
          logAgentEvent("command-result", { action: "open-url", status: "error" });
          respondAsActive(
            err instanceof Error ? err.message : `Não consegui abrir ${targetUrl}.`,
            "Navegação"
          );
        });
    },
    [launchUrlInBrowser, pushLine, respondAsActive]
  );

  /** Abre um aplicativo suportado (VS Code, navegador) via automação auditada. */
  const openApp = useCallback(
    async (appId: string, appLabel: string, command?: string) => {
      setCommands((c) => c + 1);
      if (command) pushLine({ who: "user", text: command });
      logAgentEvent("command-request", {
        action: "open-app",
        appId,
        activeAgentId: focusedRef.current,
      });
      try {
        if (appId === "vscode" || appId === "cloud-code") {
          const nativeResult = await api.openNativeApp({
            name_or_path: appId,
            prefer_wsl: true,
            confirmed: true,
            agent_id: focusedRef.current,
          });
          if (!nativeResult.ok || nativeResult.status !== "approved") {
            logAgentEvent("command-result", {
              action: "open-app-native",
              appId,
              status: nativeResult.status,
            });
            respondAsActive(nativeResult.reason ?? `Não consegui abrir ${appLabel}.`);
            return;
          }
          const workspace =
            typeof nativeResult.evidence.workspace === "string"
              ? nativeResult.evidence.workspace
              : null;
          respondAsActive(
            `Abri ${appLabel}${workspace ? ` no workspace ${workspace}` : ""} pelo WSL.`
          );
          logAgentEvent("command-result", {
            action: "open-app-native",
            appId,
            status: "ok",
          });
          return;
        }
        const result = await api.openAppAutomation(appId);
        if (result.status !== "approved" || !result.url) {
          logAgentEvent("command-result", { action: "open-app", appId, status: result.status });
          respondAsActive(result.reason ?? `Não consegui abrir ${appLabel}.`);
          return;
        }
        if (result.url.startsWith("http")) {
          // Navegador: nova aba; se o popup for bloqueado, oferece o link.
          launchUrlInBrowser(result.url, appLabel);
        } else {
          // Protocolo (ex.: vscode://) — o SO decide o aplicativo, sem caminhos fixos.
          window.location.href = result.url;
          respondAsActive(
            `Solicitei a abertura do ${appLabel}. Se nada acontecer, verifique se ele está instalado e se o navegador permitiu a abertura.`
          );
        }
        logAgentEvent("command-result", { action: "open-app", appId, status: "ok" });
      } catch (err) {
        logAgentEvent("command-result", { action: "open-app", appId, status: "error" });
        respondAsActive(err instanceof Error ? err.message : `Não consegui abrir ${appLabel}.`);
      }
    },
    [launchUrlInBrowser, pushLine, respondAsActive]
  );

  /** Captura a tela (com permissão do usuário/SO) e pede leitura ao agente ativo. */
  const readScreen = useCallback(
    async (command?: string) => {
      setCommands((c) => c + 1);
      if (command) pushLine({ who: "user", text: command });
      const agentId = resolveResponder(focusedRef.current).agentId;
      logAgentEvent("screen-read-request", { activeAgentId: agentId });
      respondAsActive(
        "Analisando sua tela… autorize a captura se o navegador pedir.",
        "Leitura de Tela",
        { speak: false }
      );
      try {
        const description = await readScreenWithAgent(agentId, command);
        logAgentEvent("screen-read-result", { activeAgentId: agentId, status: "ok" });
        respondAsActive(description, "Leitura de Tela");
      } catch (err) {
        const code = err instanceof ScreenCaptureError ? err.code : "api-error";
        logAgentEvent("screen-read-result", { activeAgentId: agentId, status: "error", code });
        const message = err instanceof Error ? err.message : "Não consegui ler a tela agora.";
        respondAsActive(message, "Leitura de Tela");
      }
    },
    [pushLine, respondAsActive]
  );

  /** Troca explícita de agente ativo, com confirmação curta na voz dele. */
  const switchActiveAgent = useCallback(
    (targetAgentId: string, command: string) => {
      setCommands((c) => c + 1);
      pushLine({ who: "user", text: command });
      const next = nextActiveAgent(focusedRef.current, targetAgentId);
      logAgentEvent("agent-switch", { from: focusedRef.current, to: next });
      setFocusedAgentId(next);
      focusedRef.current = next;
      const specialization = agentById(next)?.role;
      respondAsActive(
        next === AURORA_ID
          ? `${BRAND.orchestratorName} na escuta.`
          : `Especialidade ${specialization ?? "selecionada"} ativada. Como posso ajudar?`
      );
    },
    [agents.data, pushLine, respondAsActive]
  );

  /** "Atualize a agenda": sincronização real (Hermes, ~1 min), com aviso falado ao começar e ao terminar. */
  const runAgendaSync = useCallback(
    async (command: string) => {
      setCommands((count) => count + 1);
      pushLine({ who: "user", text: command });
      respondAsActive(AGENDA_SYNC_START_MESSAGE, "Agenda");
      const outcome = await syncAgenda(queryClient);
      respondAsActive(outcome.message, "Agenda");
      if (!outcome.synced)
        failInteraction(outcome.message, { stage: "tool", tool_id: "agenda.sync" });
    },
    [pushLine, queryClient, respondAsActive]
  );

  const runTrackedTool = useCallback(
    async (toolId: string, operation: () => Promise<void>) => {
      recordInteractionEvent("tool_execution_started", "executing-tool", { tool_id: toolId });
      let timeoutId = 0;
      try {
        await Promise.race([
          operation(),
          new Promise<never>((_resolve, reject) => {
            timeoutId = window.setTimeout(
              () => reject(new Error("A ferramenta excedeu 20 segundos.")),
              20_000
            );
          }),
        ]);
        recordInteractionEvent("tool_execution_completed", "synthesizing", {
          tool_id: toolId,
          status: "ok",
        });
      } catch (caught) {
        const message =
          caught instanceof Error ? caught.message : "A ferramenta não concluiu a operação.";
        recordInteractionEvent("tool_execution_completed", "error", {
          tool_id: toolId,
          status: "error",
        });
        respondAsActive(
          message.includes("20 segundos")
            ? "Estou demorando mais que o esperado. Não consegui concluir essa ferramenta; tente novamente."
            : message,
          "Ferramenta"
        );
        failInteraction(message, { stage: "tool", tool_id: toolId });
      } finally {
        window.clearTimeout(timeoutId);
      }
    },
    [respondAsActive]
  );

  // Envio ao chat da Aurora (ref preenchida depois que o hook existe).
  const auroraSendRef = useRef<AuroraChatController["send"] | null>(null);
  const sendToAurora = useCallback(
    (text: string, channel: AuroraChatChannel) =>
      (auroraSendRef.current?.(text, channel) ?? Promise.resolve()).then(() =>
        completeInteraction({ stage: "response" })
      ),
    []
  );

  // Estúdio de Prompt: painel de texto na tela inicial (a Aurora só confirma com uma frase).
  const [studioOpen, setStudioOpen] = useState(false);
  const [studioSeed, setStudioSeed] = useState<StudioSeed>({ text: "", mode: "text", nonce: 0 });
  const inputChannelRef = useRef<StudioSeed["mode"]>("voice");
  const canUseStudio = auth?.hasPermission ? auth.hasPermission(PERM_MANAGE) : true;
  const closeStudio = useCallback(() => setStudioOpen(false), []);
  const openStudio = useCallback(
    (text: string, description?: string) => {
      pushLine({ who: "user", text });
      if (!canUseStudio) {
        respondAsActive("Você não tem permissão para usar o Estúdio de Prompt.", "Estúdio", {
          speak: false,
        });
        return;
      }
      const mode = inputChannelRef.current;
      setStudioSeed((previous) => ({ text: description ?? "", mode, nonce: previous.nonce + 1 }));
      setStudioOpen(true);
      respondAsActive("Abri o Estúdio, acompanhe na tela.", "Estúdio", { speak: mode === "voice" });
    },
    [canUseStudio, pushLine, respondAsActive]
  );

  const runIntentRef = useRef<(intent: VoiceIntent, text: string) => boolean>(() => false);

  const runIntent = useCallback(
    (intent: VoiceIntent, text: string): boolean => {
      switch (intent.kind) {
        case "none":
          // O classificador local é regex: frase fora dos padrões não é ação
          // local. Toda conversa por voz vai para a Aurora (agenda, tarefas,
          // memórias, ferramentas); o Aurora fica com briefing/conselho.
          void sendToAurora(text, "voz");
          return true;
        case "tasks":
          if (briefing.state !== "running")
            void runTrackedTool("tasks.list", () => listOpenTasks(text));
          return true;
        case "createTask":
          pushLine({ who: "user", text });
          startTaskWizard();
          return true;
        case "feedbackRound":
          startFeedbackRound(text);
          return true;
        case "morningBriefing":
          // "bom dia/boa tarde/boa noite": a rotina completa, sob demanda.
          setCommands((count) => count + 1);
          pushLine({ who: "user", text });
          void morning.run(voiceMode);
          return true;
        case "studioPrompt":
          openStudio(text, intent.description);
          return true;
        case "personal":
          void runTrackedTool(`personal.${intent.action}`, () =>
            handlePersonalCommand(intent.action, text, intent.topic)
          );
          return true;
        case "clarify":
          setCommands((count) => count + 1);
          pushLine({ who: "user", text });
          respondAsActive(intent.question, "Complemento necessário");
          return true;
        case "browser":
          void runTrackedTool(`browser.${intent.action}`, () =>
            browserAct(
              intent.action,
              { url: intent.url, text: intent.text, target: intent.target },
              text
            )
          );
          return true;
        case "openApp":
          // navegador = sessão de automação controlável (fallback p/ aba no handler)
          if (intent.appId === "browser")
            void runTrackedTool("browser.open", () => browserAct("open", {}, text));
          else
            void runTrackedTool(`app.${intent.appId}.open`, () =>
              openApp(intent.appId, intent.appLabel, text)
            );
          return true;
        // `runCodeAgent` escreve arquivos no repositório. Vai para o Cockpit
        // como os demais comandos de escrita, onde o usuário confirma vendo o
        // projeto e o prompt interpretados. A camada de ferramentas recusa
        // `code.run_headless` sem confirmação explícita de qualquer forma.
        case "syncAgenda":
          void runAgendaSync(text);
          return true;
        case "runCodeAgent":
        case "openProject":
        case "summarizeProject":
        case "completeTask":
        case "updateTask":
        case "refreshCard":
        case "addTool":
        case "openTool":
          pushLine({ who: "user", text });
          navigate(ROUTES.cockpit);
          respondAsActive(
            "Revise o comando no campo compacto do Cockpit e confirme a ação quando necessário.",
            "Cockpit"
          );
          return true;
        case "readScreen":
          void runTrackedTool("screen.read", () => readScreen(text));
          return true;
        case "localAgent":
          // O backend não tratou (ou está desligado): comportamento antigo.
          return runIntentRef.current(
            classifyVoiceCommand(text, agents.data ?? [], focusedAgentId ?? undefined, {
              skipLocalAgent: true,
            }),
            text
          );
        case "approvalReply":
          // Só é gerado com pendência aberta, tratada antes do despacho.
          return true;
        case "switchAgent":
          switchActiveAgent(intent.targetAgentId, text);
          return true;
        case "openUrl": {
          const targetUrl = intent.url.startsWith("http") ? intent.url : `https://${intent.url}`;
          // Sempre abre no navegador visível do usuário (window.open).
          // browserAct (Playwright headless) fica reservado para ações explícitas de sessão.
          openUrlCommand(targetUrl, text);
          return true;
        }
        case "openView":
          setCommands((c) => c + 1);
          pushLine({ who: "user", text });
          navigate(intent.path);
          respondAsActive(`Abrindo ${intent.label}.`, "Navegação");
          return true;
        case "briefing": {
          if (routesVoiceToAurora(intent)) {
            void sendToAurora(text, "voz");
            return true;
          }
          if (triggeredRef.current || briefing.state === "running") return true;
          triggeredRef.current = true;
          startBriefing(text, intent.targetAgentId, intent.flavor);
          return true;
        }
      }
    },
    [
      agents.data,
      briefing.state,
      browserAct,
      focusedAgentId,
      handlePersonalCommand,
      listOpenTasks,
      morning,
      navigate,
      openApp,
      openStudio,
      openUrlCommand,
      pushLine,
      readScreen,
      respondAsActive,
      runAgendaSync,
      runTrackedTool,
      sendToAurora,
      startBriefing,
      startFeedbackRound,
      startTaskWizard,
      switchActiveAgent,
      voiceMode,
    ]
  );
  useEffect(() => {
    runIntentRef.current = runIntent;
  }, [runIntent]);

  /** Decisão do usuário (voz ou botão) sobre a pendência aberta. */
  const decideLocal = useCallback(
    async (approve: boolean, spoken?: string) => {
      const current = localPendingRef.current;
      if (!current || decidingRef.current) return;
      decidingRef.current = true;
      setDeciding(true);
      try {
        const outcome = await decideApproval(current, approve, spoken);
        // A pendência pode ter sido trocada/expirada durante a chamada.
        if (localPendingRef.current?.id === current.id) updateLocalPending(outcome.pending);
        respondAsActive(outcome.speech, LOCAL_AGENT_LABEL);
      } finally {
        decidingRef.current = false;
        setDeciding(false);
      }
    },
    [respondAsActive, updateLocalPending]
  );

  /** Fala com pendência aberta. Retorna true quando a fala foi consumida. */
  const handlePendingTurn = useCallback(
    (text: string): boolean => {
      const current = localPendingRef.current;
      if (!current) return false;
      const turn = planPendingTurn(text, {
        lastSpoken: lastSpokenRef.current,
        speaking: voiceRef.current?.speaking,
        speechEndedAt: speechEndedAtRef.current,
      });
      if (turn.kind === "ignore") return true;
      if (turn.kind === "decide") {
        setCommands((c) => c + 1);
        pushLine({ who: "user", text });
        void decideLocal(turn.approve, text);
        return true;
      }
      // Qualquer outra fala cancela a pendência e segue o fluxo normal.
      updateLocalPending(null);
      void decideApproval(current, false);
      return false;
    },
    [decideLocal, pushLine, updateLocalPending]
  );

  /** Tenta o backend de agentes locais; sem tratamento (ou 503) cai no `fallback`. */
  const runLocalFirst = useCallback(
    async (text: string, fallback: () => void) => {
      const outcome = await tryResolveLocal(text);
      if (outcome.status === "fallback") {
        if (outcome.disabled) localDisabledRef.current = true;
        fallback();
        return;
      }
      setCommands((c) => c + 1);
      pushLine({ who: "user", text });
      if (outcome.pending) updateLocalPending(outcome.pending);
      respondAsActive(outcome.speech, LOCAL_AGENT_LABEL);
    },
    [pushLine, respondAsActive, updateLocalPending]
  );

  const dispatchCommand = useCallback(
    (text: string) => {
      // Wizard ativo: próxima fala é resposta ao passo atual
      // Aguarda o Aurora terminar de falar para não capturar a pergunta como resposta
      if (taskWizardRef.current) {
        if (voiceRef.current?.speaking) return true;
        handleWizardStep(text);
        return true;
      }
      if (handlePendingTurn(text)) return true;

      const intent = classifyVoiceCommand(text, agents.data ?? [], focusedAgentId ?? undefined);
      if (triesLocalFirst(intent.kind) && !localDisabledRef.current) {
        void runLocalFirst(text, () => runIntentRef.current(intent, text));
        return true;
      }
      return runIntent(intent, text);
    },
    [agents.data, focusedAgentId, handlePendingTurn, handleWizardStep, runIntent, runLocalFirst]
  );

  // Aurora V2: chat com ferramentas + check-in ao ativar a esfera.
  // O TTS existente fala o check-in e as respostas vindas por voz/modo voz.
  const auroraVoiceCaptureRef = useRef(false);
  const auroraChat = useAuroraChat({
    onSpeak: (text, channel) => {
      if (channel !== "checkin" && channel !== "voz" && !voiceMode) return;
      voiceRef.current?.speak(text, {
        agentId: AURORA_ID,
        label: BRAND.orchestratorName,
        listenAfter: channel !== "checkin",
      });
    },
  });
  const [pillPrefill, setPillPrefill] = useState<{ text: string; nonce: number } | null>(null);
  const adjustPlan = useCallback((planId: string) => {
    setPillPrefill((prev) => ({
      text: `Ajustar plano #${planId}: `,
      nonce: (prev?.nonce ?? 0) + 1,
    }));
  }, []);
  const { trackPlanResult } = auroraChat;
  const onPlanDecided = useCallback(
    (_decision: unknown, result: AuroraPlanDecisionResult) => trackPlanResult(result),
    [trackPlanResult]
  );
  const auroraCheckinRef = useRef(auroraChat.checkin);
  useEffect(() => {
    auroraCheckinRef.current = auroraChat.checkin;
  }, [auroraChat.checkin]);
  useEffect(() => {
    auroraSendRef.current = auroraChat.send;
  }, [auroraChat.send]);

  // Painel/pill da Aurora: ação local (abrir navegador/app/URL, tarefas...)
  // executa primeiro no despachante; só o que não é ação vai ao chat V2.
  const routeAuroraInput = useCallback(
    (text: string, channel: AuroraChatChannel) => {
      inputChannelRef.current = channel === "cockpit" ? "text" : "voice";
      const intent = classifyVoiceCommand(text, agents.data ?? [], focusedRef.current);
      if (taskWizardRef.current || localPendingRef.current || !routesPanelToAurora(intent)) {
        dispatchCommand(text);
        return;
      }
      void auroraSendRef.current?.(text, channel);
    },
    [agents.data, dispatchCommand]
  );

  const onVoiceCommand = useCallback(
    (text: string) => {
      // Botão de voz do painel da Aurora: este turno passa pelo roteador do painel.
      if (auroraVoiceCaptureRef.current) {
        auroraVoiceCaptureRef.current = false;
        routeAuroraInput(text, "voz");
        return;
      }
      inputChannelRef.current = "voice";
      const normalized = normalizeVoiceInput(text);
      ensureInteraction("voice");
      updateInteraction({
        original_transcript: normalized.original,
        normalized_transcript: normalized.normalized,
        entities: normalized.entities,
      });
      recordInteractionEvent("intent_routing_started", "routing", { source: "local" });
      const intent = classifyVoiceCommand(text, agents.data ?? [], focusedRef.current, {
        pendingApproval: Boolean(localPendingRef.current),
        lastSpoken: lastSpokenRef.current,
      });
      const handled = dispatchCommand(text);
      updateInteraction({
        interpreted_intent: intent.kind,
        confidence:
          intent.kind === "none"
            ? 0
            : intent.kind === "briefing"
              ? 0.75
              : intent.kind === "clarify"
                ? 0.9
                : 0.98,
        internal_agent_id:
          intent.kind === "briefing" || intent.kind === "clarify"
            ? (intent.targetAgentId ?? AURORA_ID)
            : null,
      });
      recordInteractionEvent("intent_routing_completed", handled ? "generating" : "error", {
        intent: intent.kind,
        handled,
      });
      if (intent.kind === "briefing" && handled) {
        recordInteractionEvent("llm_request_started", "generating", {
          mode: intent.flavor ?? "status",
        });
      }
      if (!handled) {
        respondAsActive(
          "Não consegui interpretar esse comando. Fale novamente com uma frase curta e direta.",
          "Comando"
        );
        failInteraction("Comando não interpretado.", { stage: "routing" });
      }
    },
    [agents.data, dispatchCommand, respondAsActive, routeAuroraInput]
  );

  const voice = useVoice(onVoiceCommand);

  const wasSpeakingRef = useRef(false);
  useEffect(() => {
    // Fim do TTS: abre a janela de graça em que a transcrição ainda pode ser eco.
    if (wasSpeakingRef.current && !voice.speaking) speechEndedAtRef.current = Date.now();
    wasSpeakingRef.current = voice.speaking;
  }, [voice.speaking]);

  useEffect(() => {
    // Registra o que a Aurora fala: a transcrição idêntica é eco do TTS.
    voiceRef.current = {
      ...voice,
      speak: (text, options) => {
        lastSpokenRef.current = text;
        voice.speak(text, options);
      },
    };
  }, [voice]);

  // Aurora usou a tool de agente local: busca a pendência para mostrar o cartão.
  const scannedMessageRef = useRef<string | null>(null);
  useEffect(() => {
    const last = auroraChat.messages[auroraChat.messages.length - 1];
    if (!last || last.role !== "aurora" || last.id === scannedMessageRef.current) return;
    scannedMessageRef.current = last.id;
    if (!hasLocalAgentToolCall(last.toolCalls)) return;
    void fetchOpenPending().then((open) => {
      if (open) updateLocalPending(open);
    });
  }, [auroraChat.messages, updateLocalPending]);

  // Expiração local da pendência (o backend também expira em 60 s).
  useEffect(() => {
    if (!localPending) return;
    const wait = msUntilExpiry(localPending);
    if (wait === null) return;
    const id = localPending.id;
    const timer = setTimeout(() => {
      if (localPendingRef.current?.id === id) updateLocalPending(null);
    }, wait);
    return () => clearTimeout(timer);
  }, [localPending, updateLocalPending]);

  const lastProviderTelemetryRef = useRef("");
  const lastFirstTokenTelemetryRef = useRef<number | null>(null);
  useEffect(() => {
    const telemetry = briefing.telemetry;
    if (!telemetry) return;
    updateInteraction({
      provider: telemetry.provider,
      model: telemetry.model,
      ...(telemetry.internalAgentId ? { internal_agent_id: telemetry.internalAgentId } : {}),
    });
    const providerKey = `${telemetry.provider ?? ""}:${telemetry.model ?? ""}`;
    if (telemetry.provider && providerKey !== lastProviderTelemetryRef.current) {
      lastProviderTelemetryRef.current = providerKey;
      recordInteractionEvent("provider_selected", "generating", {
        provider: telemetry.provider,
        model: telemetry.model,
      });
    }
    if (
      telemetry.firstTokenMs !== null &&
      telemetry.firstTokenMs !== undefined &&
      telemetry.firstTokenMs !== lastFirstTokenTelemetryRef.current
    ) {
      lastFirstTokenTelemetryRef.current = telemetry.firstTokenMs;
      recordInteractionEvent("first_token_received", "generating", {
        first_token_ms: telemetry.firstTokenMs,
      });
    }
  }, [briefing.telemetry]);

  // Primeira ativação do dia: som de abertura + rotina (briefing falado ou
  // check-in). As seguintes só cumprimentam pela hora e abrem a escuta.
  const startActivationFlow = useCallback(
    async (sequence: number, cue: "activate" | "clap") => {
      const plan = await morning.resolvePlan();
      if (activationSequenceRef.current !== sequence) return;
      const greeting = shortGreeting(userName);
      const speakGreeting = () =>
        voiceRef.current?.speak(greeting, {
          agentId: AURORA_ID,
          label: BRAND.orchestratorName,
          listenAfter: true,
        });

      if (!plan.first) {
        pushLine({ who: "aurora", name: BRAND.orchestratorName, text: greeting });
        speakGreeting();
        return;
      }
      if (!plan.speakBriefing) {
        pushLine({ who: "aurora", name: BRAND.orchestratorName, text: greeting });
        morning.acknowledge();
        void auroraCheckinRef.current();
      }
      // A ordem é deliberada: assinatura sonora -> fala -> microfone.
      // O listenAfter evita que o STT transcreva o próprio Aurora.
      await playVoiceCue(cue);
      if (activationSequenceRef.current !== sequence) return;
      if (plan.speakBriefing) await morning.run(true);
      else speakGreeting();
    },
    [morning, pushLine, userName]
  );

  const beginVoiceActivation = useCallback(
    (source: "boot" | "clap") => {
      const sequence = ++activationSequenceRef.current;
      const startingFromBoot = !booted;
      startInteraction(source);
      setVoiceMode(true);
      setFocusedAgentId(AURORA_ID);
      setBooted(true);
      void startActivationFlow(
        sequence,
        source === "clap" && !startingFromBoot ? "clap" : "activate"
      );
    },
    [booted, startActivationFlow]
  );

  const activateFromClaps = useCallback(() => {
    beginVoiceActivation("clap");
  }, [beginVoiceActivation]);

  const clapActivation = useClapActivation(activateFromClaps, {
    enabled: voicePreferences.clapEnabled,
    sensitivity: voicePreferences.clapSensitivity,
    // Com opt-in já concedido, duas palmas também podem sair da tela inicial.
    // Durante STT/TTS o detector pausa para não competir pelo microfone.
    suspended: voiceMode || voice.speaking,
  });

  // Última resposta normalizada por agente — deduplicação contextual: em
  // conversa, não repetir fala semanticamente idêntica à anterior (pedidos de
  // status sempre passam, para refletir mudanças reais nas tarefas).
  const lastReplyByAgentRef = useRef<Record<string, string>>({});

  // Cada mensagem de agente → chat + (se voz) fala.
  useEffect(() => {
    for (const m of briefing.messages) {
      if (!spokenRef.current.has(m.agent_id)) {
        spokenRef.current.add(m.agent_id);
        const specialist = agentById(m.agent_id);
        // Em modo direcionado, o respondente DEVE ser o agente ativo; divergência
        // indica roteamento incorreto e é registrada para diagnóstico.
        const { mismatch } = resolveResponder(focusedRef.current, m.agent_id);
        if (mismatch && focusedRef.current !== AURORA_ID) {
          logAgentEvent("responder-mismatch", {
            activeAgentId: focusedRef.current,
            responderAgentId: m.agent_id,
          });
        }
        const normalizedReply = normalizeVoiceText(m.summary);
        const isDuplicate =
          briefing.mode === "chat" && lastReplyByAgentRef.current[m.agent_id] === normalizedReply;
        lastReplyByAgentRef.current[m.agent_id] = normalizedReply;
        if (isDuplicate) {
          logAgentEvent("duplicate-response-suppressed", { agentId: m.agent_id });
          const fallback = "Sem novidades sobre isso. O que mais posso fazer por você?";
          pushLine({ who: "aurora", name: BRAND.orchestratorName, text: fallback });
          if (voiceMode)
            voice.speak(fallback, { agentId: AURORA_ID, label: BRAND.orchestratorName });
          continue;
        }
        const label = specialist?.role
          ? `${BRAND.orchestratorName} · ${specialist.role}`
          : BRAND.orchestratorName;
        pushLine({ who: "aurora", name: label, text: m.summary });
        if (voiceMode) voice.speak(m.summary, { agentId: AURORA_ID, label });
      }
    }
  }, [briefing.messages]); // eslint-disable-line react-hooks/exhaustive-deps

  // Consolidação.
  useEffect(() => {
    if (briefing.consolidation && !spokenRef.current.has("__c__")) {
      spokenRef.current.add("__c__");
      setFocusedAgentId("aurora");
      pushLine({
        who: "aurora",
        name: `${BRAND.orchestratorName} · Prioridades`,
        text: briefing.consolidation,
      });
      if (voiceMode)
        voice.speak(`${BRAND.orchestratorName}. Prioridades de hoje. ${briefing.consolidation}`, {
          agentId: "aurora",
          label: "Prioridades",
        });
      triggeredRef.current = false;
    }
  }, [briefing.consolidation]); // eslint-disable-line react-hooks/exhaustive-deps

  // Libera novo acionamento quando o briefing conclui (incluindo briefings de agenteúnico sem consolidação).
  // Na rodada de feedback, restaura o Aurora como agente ativo mesmo em erro
  // (equivalente a try/finally): nenhum agente fica "preso" como ativo.
  useEffect(() => {
    if (briefing.state === "completed" || briefing.state === "error") {
      triggeredRef.current = false;
      if (briefing.mode === "feedback") {
        focusedRef.current = AURORA_ID;
        setFocusedAgentId(AURORA_ID);
        logAgentEvent("feedback-round-end", { status: briefing.state, activeAgentId: AURORA_ID });
        if (briefing.state === "completed") {
          // Fala entra na fila e só toca após o áudio do último agente.
          respondAsActive("Rodada de feedback concluída. Estou à disposição.");
        }
      }
      if (briefing.state === "error") {
        failInteraction(briefing.error ?? "A resposta foi interrompida.", { stage: "generation" });
      } else if (briefing.telemetry.errorKind) {
        failInteraction(
          briefing.telemetry.errorMessage ?? "O provedor de IA não concluiu a resposta.",
          {
            stage: "generation",
            error_kind: briefing.telemetry.errorKind,
          }
        );
      } else if (!voiceMode) {
        completeInteraction({ stage: "response" });
      }
    }
  }, [briefing.state, briefing.error, voiceMode]); // eslint-disable-line react-hooks/exhaustive-deps

  // Diagnóstico: registra quem está falando, com qual voz/engine, e o agente ativo.
  useEffect(() => {
    if (voice.speakingAgentId) {
      logAgentEvent("speaking", {
        speakingAgentId: voice.speakingAgentId,
        activeAgentId: focusedRef.current,
        ttsEngine: voice.ttsEngine,
      });
    }
  }, [voice.speakingAgentId, voice.ttsEngine]);

  function toggleVoice() {
    if (voiceMode) {
      activationSequenceRef.current += 1;
      auroraVoiceCaptureRef.current = false;
      voice.stopListening();
      voice.cancelSpeech();
      setVoiceMode(false);
      void playVoiceCue("standby");
    } else {
      const sequence = ++activationSequenceRef.current;
      setVoiceMode(true);
      void startActivationFlow(sequence, "activate");
    }
  }

  function requestAuroraVoice() {
    if (voice.listening) {
      auroraVoiceCaptureRef.current = false;
      voice.stopListening();
      return;
    }
    auroraVoiceCaptureRef.current = true;
    setVoiceMode(true);
    voice.startListening();
  }

  function toggleClapStandby() {
    const enabling = !voicePreferences.clapEnabled;
    if (enabling && voiceMode) {
      activationSequenceRef.current += 1;
      voice.stopListening();
      voice.cancelSpeech();
      setVoiceMode(false);
      void playVoiceCue("standby");
    }
    updateVoicePreferences({ clapEnabled: enabling });
  }

  useEffect(() => {
    if (!booted) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const isEditing =
        target?.tagName === "INPUT" ||
        target?.tagName === "TEXTAREA" ||
        target?.tagName === "BUTTON" ||
        target?.isContentEditable;
      if (event.code !== "Space" || event.repeat || isEditing) return;
      event.preventDefault();
      toggleVoice();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [booted, voiceMode]); // eslint-disable-line react-hooks/exhaustive-deps

  // Boot: o gesto libera áudio; a escuta começa somente após a saudação.
  const activate = useCallback(() => beginVoiceActivation("boot"), [beginVoiceActivation]);

  // Estado do orb.
  const orbState: OrbState =
    (briefing.state === "running" || auroraChat.pending) && !voice.speaking
      ? "thinking"
      : voice.speaking
        ? "speaking"
        : voice.listening
          ? "listening"
          : "idle";

  // Histórico unificado + última resposta (a tela principal mostra só ela).
  const feed = useHudFeed(auroraChat.messages, lines);
  const lastReply = useMemo(
    () => [...feed].reverse().find((e) => e.role === "aurora") ?? null,
    [feed]
  );
  const micAudio = useMemo(
    () => (orbState === "listening" ? deriveOrbAudio(voice.audioLevels) : null),
    [orbState, voice.audioLevels]
  );

  const [historyOpen, setHistoryOpen] = useState(false);
  const [statusOpen, setStatusOpen] = useState(false);
  const closeHistory = useCallback(() => setHistoryOpen(false), []);
  const closeStatus = useCallback(() => setStatusOpen(false), []);

  // H abre/fecha o histórico (fora de campos de texto).
  useEffect(() => {
    if (!booted) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const isEditing =
        target?.tagName === "INPUT" || target?.tagName === "TEXTAREA" || target?.isContentEditable;
      if (event.key.toLowerCase() !== "h" || event.repeat || isEditing) return;
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      setHistoryOpen((open) => !open);
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [booted]);

  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 60_000 });
  const speakerName = BRAND.orchestratorName;
  const notice = pickHudNotice({
    speakerName,
    recognitionError: voice.lastRecognitionError,
    micUnavailable: !voice.supported && voiceMode,
    chatError: auroraChat.error,
    onDismissChatError: auroraChat.clearError,
    briefingError: briefing.error,
    onRetryBriefing: () => void briefing.retry(),
    ttsError: voice.lastTtsError,
    clapError: clapActivation.error,
    backendDown: health.isError,
    running: briefing.state === "running" || briefing.state === "agent-speaking",
    onCancel: () => {
      briefing.cancel();
      voice.cancelSpeech();
      cancelInteraction();
    },
  });
  const transcript = briefing.partialText || voice.transcript;

  return (
    <div className="relative h-[calc(100dvh-4rem)] overflow-hidden bg-[#02040a]">
      <AnimatePresence>{!booted && <BootOverlay onActivate={activate} />}</AnimatePresence>

      {booted && localPending && (
        <div className="absolute inset-x-0 top-4 z-30 flex justify-center px-4">
          <LocalActionApproval
            key={localPending.id}
            pending={localPending}
            busy={deciding}
            onApprove={() => void decideLocal(true)}
            onDeny={() => void decideLocal(false)}
          />
        </div>
      )}

      {booted && (
        <AuroraStage
          orb={
            <motion.button
              type="button"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ duration: 0.5 }}
              onClick={toggleVoice}
              aria-label={voiceMode ? "Pausar voz" : "Ativar voz"}
              aria-pressed={voiceMode}
              className="block w-full rounded-full outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80"
            >
              <AuroraOrb state={orbState} level={micAudio?.level} bands={micAudio?.bands} />
            </motion.button>
          }
          name={speakerName.toUpperCase()}
          status={
            <span role="status" aria-live="polite" data-testid="aurora-state">
              {ORB_STATE_LABEL[orbState]}
            </span>
          }
          reply={
            <AuroraReply
              entry={lastReply}
              transcript={transcript}
              stale={orbState === "thinking"}
              speakerName={speakerName}
              onAdjustPlan={adjustPlan}
              onPlanDecided={onPlanDecided}
            />
          }
          notice={<HudNotice notice={notice} />}
          controls={
            <AuroraPill
              speakerName={speakerName}
              busy={auroraChat.pending}
              prefill={pillPrefill}
              onSend={(text) => routeAuroraInput(text, "cockpit")}
              onMic={requestAuroraVoice}
              micListening={voice.listening}
              micDisabled={!voice.supported}
              onCheckin={() => void auroraChat.checkin()}
              onOpenHistory={() => setHistoryOpen((open) => !open)}
              historyOpen={historyOpen}
              onOpenStatus={() => setStatusOpen((open) => !open)}
              statusOpen={statusOpen}
              onOpenStudio={canUseStudio ? () => setStudioOpen(true) : undefined}
              studioOpen={studioOpen}
            />
          }
        />
      )}

      <MorningBriefingPanel state={morning.panel} onClose={morning.closePanel} />
      {booted && canUseStudio && (
        <EstudioPromptHost open={studioOpen} seed={studioSeed} onClose={closeStudio} />
      )}
      <AuroraHistoryDrawer
        open={historyOpen}
        onClose={closeHistory}
        entries={feed}
        pending={auroraChat.pending}
        speakerName={speakerName}
      />
      <AuroraStatusDrawer
        open={statusOpen}
        onClose={closeStatus}
        voice={voice}
        clapStatus={clapActivation.status}
        clapEnabled={voicePreferences.clapEnabled}
        onToggleClap={toggleClapStandby}
        onReadScreen={() => void readScreen()}
        commands={commands}
      >
        <button
          type="button"
          onClick={() => navigate(ROUTES.cockpit)}
          className="w-full rounded-lg border border-cyan-400/20 px-3 py-2 text-left text-[13px] text-cyan-200 hover:bg-cyan-500/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80"
        >
          Abrir Cockpit completo
        </button>
        {interaction && voicePreferences.diagnosticEnabled && (
          <details className="rounded-lg border border-cyan-400/15 bg-slate-950/60 p-3 text-xs text-slate-400">
            <summary className="cursor-pointer select-none text-cyan-200">
              Diagnóstico da interação · {interaction.state} · {interaction.total_ms ?? "…"} ms
            </summary>
            <div className="mt-3 grid gap-2">
              <span>ID: {interaction.correlation_id.slice(0, 12)}</span>
              <span>Original: {interaction.original_transcript || "—"}</span>
              <span>Normalizado: {interaction.normalized_transcript || "—"}</span>
              <span>Intent: {interaction.interpreted_intent || "—"}</span>
              <span>Confiança: {interaction.confidence ?? "—"}</span>
              <span>Agente interno: {interaction.internal_agent_id || "—"}</span>
              <span>Modelo: {interaction.model || "—"}</span>
              <span>Provedor: {interaction.provider || "—"}</span>
              <span>Tentativas: {briefing.telemetry.attempts || "—"}</span>
              <span>Fallbacks: {briefing.telemetry.fallbacks.join(", ") || "—"}</span>
              <span>HTTP: {briefing.telemetry.statusCode ?? "—"}</span>
              <span>Estratégia: {briefing.telemetry.strategy ?? "—"}</span>
              <span>TTFT: {briefing.telemetry.firstTokenMs ?? "—"} ms</span>
              <span>Tokens/s: {briefing.telemetry.tokensPerSecond ?? "—"}</span>
              <span>Contexto: {briefing.telemetry.contextChars ?? "—"} chars</span>
              <span>Erro: {briefing.telemetry.errorKind || "—"}</span>
              <span>Rota: {briefing.telemetry.routeSource ?? "—"}</span>
              <span>Roteamento: {briefing.telemetry.routingMs ?? "—"} ms</span>
            </div>
            <ol className="mt-3 max-h-40 space-y-1 overflow-auto border-t border-cyan-400/10 pt-2">
              {interaction.timeline.map((event, index) => (
                <li key={`${event.name}-${index}`} className="flex justify-between gap-3">
                  <span>{event.name}</span>
                  <span>{event.elapsed_ms} ms</span>
                </li>
              ))}
            </ol>
          </details>
        )}
      </AuroraStatusDrawer>
    </div>
  );
}
