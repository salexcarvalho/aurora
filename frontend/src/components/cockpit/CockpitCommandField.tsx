import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Keyboard, Mic, MicOff, Send, Square, X } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { api } from "../../lib/api";
import { useVoice } from "../../lib/useVoice";
import {
  classifyVoiceCommand,
  normalizeVoiceText,
  type PersonalIntentAction,
} from "../../lib/voiceIntents";
import { ROUTES } from "../../config/routes";
import type { LocalProject, Priority, Task, UserToolShortcut } from "../../types";
import { cn } from "../../lib/cn";
import { AGENDA_SYNC_START_MESSAGE, syncAgenda } from "../../lib/agendaSync";

type CommandState = "idle" | "listening" | "review" | "executing" | "error";
type PendingAction =
  | { kind: "project"; project: LocalProject }
  | { kind: "task"; title: string }
  | { kind: "completeTask"; task: Task }
  | { kind: "updateTask"; task: Task; priority: Priority }
  | { kind: "newTool"; name: string; toolKind: "url" | "application"; target: string }
  | { kind: "tool"; tool: UserToolShortcut }
  | { kind: "app"; appId: string; label: string }
  | { kind: "url"; url: string };

/** E-mails, notícias e digest foram aposentados (L1): caem no Cockpit, nunca em rota removida. */
const PERSONAL_ROUTES: Record<PersonalIntentAction, string> = {
  calendar_today: ROUTES.calendar,
  calendar_week: ROUTES.calendar,
  next_event: ROUTES.calendar,
  emails: ROUTES.cockpit,
  important_emails: ROUTES.cockpit,
  news: ROUTES.cockpit,
  digest: ROUTES.cockpit,
  refresh_emails: ROUTES.cockpit,
  refresh_news: ROUTES.cockpit,
};

function matchProjects(projects: LocalProject[], query?: string) {
  if (!query) return [];
  const target = normalizeVoiceText(query);
  const exact = projects.filter((project) => normalizeVoiceText(project.name) === target);
  if (exact.length) return exact;
  return projects.filter((project) => {
    const haystack = normalizeVoiceText(`${project.name} ${project.root} ${project.relative_path}`);
    return haystack.includes(target) || target.includes(normalizeVoiceText(project.name));
  });
}

function matchByName<T>(items: T[], query: string, name: (item: T) => string) {
  const target = normalizeVoiceText(query);
  const exact = items.filter((item) => normalizeVoiceText(name(item)) === target);
  if (exact.length) return exact;
  return items.filter((item) => normalizeVoiceText(name(item)).includes(target));
}

export function CockpitCommandField() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [input, setInput] = useState("");
  const [state, setState] = useState<CommandState>("idle");
  const [message, setMessage] = useState("Digite um comando ou use o microfone.");
  const [resultText, setResultText] = useState("");
  const [pending, setPending] = useState<PendingAction | null>(null);
  const [candidates, setCandidates] = useState<LocalProject[]>([]);
  const [candidateAction, setCandidateAction] = useState<"open" | "summary">("open");
  const projects = useQuery({
    queryKey: ["local-projects"],
    queryFn: api.listLocalProjects,
    enabled: false,
    retry: false,
  });
  const tasks = useQuery({
    queryKey: ["tasks", "command-open"],
    queryFn: () => api.listTasks({ status: "open" }),
    enabled: false,
    retry: false,
  });
  const shortcuts = useQuery({
    queryKey: ["tool-shortcuts"],
    queryFn: api.listToolShortcuts,
    enabled: false,
    retry: false,
  });
  const voice = useVoice(undefined, { autoCommit: false });

  useEffect(() => {
    if (voice.transcript) {
      setInput(voice.transcript);
      setState(voice.listening ? "listening" : "review");
      setMessage("Revise a transcrição antes de executar.");
    }
  }, [voice.listening, voice.transcript]);

  const statusLabel = useMemo(() => {
    if (state === "listening") return "Ouvindo";
    if (state === "review") return "Revisão";
    if (state === "executing") return "Executando";
    if (state === "error") return "Atenção";
    return "Pronto";
  }, [state]);

  function reset(nextMessage = "Digite um comando ou use o microfone.", nextResult = "") {
    voice.stopListening();
    voice.cancelSpeech();
    voice.clearTranscript();
    setInput("");
    setPending(null);
    setCandidates([]);
    setCandidateAction("open");
    setState("idle");
    setMessage(nextMessage);
    setResultText(nextResult);
  }

  async function prepareCommand() {
    const command = input.trim();
    if (!command) return;
    voice.stopListening();
    setPending(null);
    setCandidates([]);
    setResultText("");
    setState("executing");
    setMessage("Interpretando comando estruturado…");
    const intent = classifyVoiceCommand(command);

    if (intent.kind === "openView") {
      navigate(intent.path);
      reset(`Abrindo ${intent.label}.`);
      return;
    }
    if (intent.kind === "tasks") {
      navigate("/tasks");
      reset("Abrindo tarefas.");
      return;
    }
    if (intent.kind === "morningBriefing") {
      navigate(ROUTES.cockpit);
      reset('O Bom dia fica no Cockpit; para ouvi-lo, diga "Aurora, bom dia" no HUD.');
      return;
    }
    if (intent.kind === "briefing" || intent.kind === "feedbackRound") {
      navigate(ROUTES.cockpit);
      reset("O briefing do dia fica no Cockpit; para uma rodada falada, use Falar com a Aurora.");
      return;
    }
    if (intent.kind === "personal") {
      navigate(PERSONAL_ROUTES[intent.action]);
      reset("Abrindo o módulo solicitado.");
      return;
    }
    if (intent.kind === "createTask") {
      setPending({ kind: "task", title: intent.title });
      setState("review");
      setMessage(`Confirme a criação da tarefa “${intent.title}”.`);
      return;
    }
    if (intent.kind === "completeTask" || intent.kind === "updateTask") {
      const result = await tasks.refetch();
      if (result.error || !result.data) {
        setState("error");
        setMessage(
          result.error instanceof Error
            ? result.error.message
            : "Não consegui consultar as tarefas."
        );
        return;
      }
      const matches = matchByName(result.data, intent.taskQuery, (task) => task.title);
      if (matches.length !== 1) {
        setState("error");
        setMessage(
          matches.length
            ? "Há mais de uma tarefa compatível; use um título mais específico."
            : `Tarefa “${intent.taskQuery}” não encontrada.`
        );
        return;
      }
      if (intent.kind === "completeTask") {
        setPending({ kind: "completeTask", task: matches[0] });
        setMessage(`Confirme a conclusão da tarefa “${matches[0].title}”.`);
      } else {
        setPending({ kind: "updateTask", task: matches[0], priority: intent.priority });
        setMessage(`Confirme a prioridade ${intent.priority} para “${matches[0].title}”.`);
      }
      setState("review");
      return;
    }
    if (intent.kind === "syncAgenda") {
      setMessage(AGENDA_SYNC_START_MESSAGE);
      const outcome = await syncAgenda(queryClient);
      if (outcome.synced) reset(outcome.message);
      else {
        setState("error");
        setMessage(outcome.message);
      }
      return;
    }
    if (intent.kind === "refreshCard") {
      const queryKeys = {
        tasks: ["tasks"],
        briefing: ["briefings"],
        calendar: ["personal-calendar"],
        emails: ["personal-emails"],
        news: ["personal-news"],
      } as const;
      await queryClient.invalidateQueries({ queryKey: queryKeys[intent.card] });
      reset("Card atualizado; os dados estão sendo recarregados.");
      return;
    }
    if (intent.kind === "addTool") {
      setPending({
        kind: "newTool",
        name: intent.name,
        toolKind: intent.toolKind,
        target: intent.target,
      });
      setState("review");
      setMessage(`Confirme o cadastro da ferramenta “${intent.name}” como ${intent.toolKind}.`);
      return;
    }
    if (intent.kind === "openTool") {
      const result = await shortcuts.refetch();
      if (result.error || !result.data) {
        setState("error");
        setMessage(
          result.error instanceof Error
            ? result.error.message
            : "Não consegui consultar as ferramentas pessoais."
        );
        return;
      }
      const matches = matchByName(result.data, intent.toolQuery, (tool) => tool.name);
      if (matches.length !== 1) {
        setState("error");
        setMessage(
          matches.length
            ? "Há mais de uma ferramenta compatível; use um nome mais específico."
            : `Ferramenta “${intent.toolQuery}” não encontrada.`
        );
        return;
      }
      setPending({ kind: "tool", tool: matches[0] });
      setState("review");
      setMessage(`Confirme a abertura da ferramenta “${matches[0].name}”.`);
      return;
    }
    if (intent.kind === "openApp") {
      setPending({ kind: "app", appId: intent.appId, label: intent.appLabel });
      setState("review");
      setMessage(`Confirme a abertura de ${intent.appLabel}.`);
      return;
    }
    if (intent.kind === "openUrl") {
      setPending({ kind: "url", url: intent.url });
      setState("review");
      setMessage(`Confirme a navegação para ${new URL(intent.url).hostname}.`);
      return;
    }
    if (intent.kind === "openProject" || intent.kind === "summarizeProject") {
      if (!intent.projectQuery) {
        setState("error");
        setMessage(
          "Informe o projeto, por exemplo: “abra o Claude Code no projeto Aurora” ou “resuma o projeto Aurora”."
        );
        return;
      }
      const result = await projects.refetch();
      if (result.error || !result.data) {
        setState("error");
        setMessage(
          result.error instanceof Error
            ? result.error.message
            : "Não consegui consultar os projetos autorizados."
        );
        return;
      }
      const matches = matchProjects(result.data.projects, intent.projectQuery);
      if (matches.length === 1) {
        if (intent.kind === "summarizeProject") {
          await summarizeProject(matches[0]);
          return;
        }
        setPending({ kind: "project", project: matches[0] });
        setState("review");
        setMessage(`Confirme a abertura de ${matches[0].name} no Claude Code.`);
        return;
      }
      if (matches.length > 1) {
        setCandidates(matches.slice(0, 6));
        setCandidateAction(intent.kind === "summarizeProject" ? "summary" : "open");
        setState("review");
        setMessage("Encontrei mais de um projeto. Escolha o workspace correto.");
        return;
      }
      setState("error");
      setMessage(`Projeto “${intent.projectQuery}” não encontrado nas raízes autorizadas.`);
      return;
    }

    setState("error");
    setMessage(
      "Comando não suportado com segurança. Tente abrir um card, criar ou concluir uma tarefa, cadastrar uma ferramenta ou abrir um projeto."
    );
  }

  async function summarizeProject(project: LocalProject) {
    setState("executing");
    setMessage(`Resumindo ${project.name} apenas com metadados e documentação local…`);
    try {
      const result = await api.summarizeLocalProject(project.id);
      reset("Resumo local concluído.", result.summary);
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "Não consegui resumir o projeto.");
    }
  }

  async function confirmPending() {
    if (!pending) return;
    setState("executing");
    setMessage("Executando ação confirmada…");
    try {
      if (pending.kind === "project") {
        const result = await api.openProjectInClaude(pending.project.id, true);
        if (!result.ok)
          throw new Error(result.reason || "O host recusou a abertura do Claude Code.");
        reset(
          result.evidence.reused
            ? "A sessão recente do Claude Code foi reutilizada."
            : `Claude Code aberto em ${pending.project.name}.`
        );
        return;
      }
      if (pending.kind === "task") {
        await api.createTask({ title: pending.title });
        await queryClient.invalidateQueries({ queryKey: ["tasks"] });
        reset(`Tarefa “${pending.title}” criada.`);
        return;
      }
      if (pending.kind === "completeTask") {
        await api.updateTask(pending.task.id, { status: "done" });
        await queryClient.invalidateQueries({ queryKey: ["tasks"] });
        reset(`Tarefa “${pending.task.title}” concluída.`);
        return;
      }
      if (pending.kind === "updateTask") {
        await api.updateTask(pending.task.id, { priority: pending.priority });
        await queryClient.invalidateQueries({ queryKey: ["tasks"] });
        reset(`Prioridade de “${pending.task.title}” atualizada.`);
        return;
      }
      if (pending.kind === "newTool") {
        await api.createToolShortcut({
          name: pending.name,
          kind: pending.toolKind,
          target: pending.target,
        });
        await queryClient.invalidateQueries({ queryKey: ["tool-shortcuts"] });
        reset(`Ferramenta “${pending.name}” adicionada ao catálogo seguro.`);
        return;
      }
      if (pending.kind === "tool") {
        const result = await api.executeToolShortcut(pending.tool.id, true);
        if (!result.ok) throw new Error(result.reason || "A ferramenta recusou a execução.");
        const url = typeof result.evidence.url === "string" ? result.evidence.url : null;
        if (url) window.open(url, "_blank", "noopener,noreferrer");
        reset(`Ferramenta “${pending.tool.name}” aberta.`);
        return;
      }
      if (pending.kind === "app") {
        const result = await api.openNativeApp({
          name_or_path: pending.appId,
          prefer_wsl: true,
          confirmed: true,
        });
        if (!result.ok) throw new Error(result.reason || `Não consegui abrir ${pending.label}.`);
        reset(`${pending.label} aberto.`);
        return;
      }
      const validation = await api.openUrlAutomation(pending.url, true);
      if (validation.status !== "approved" || !validation.url)
        throw new Error(validation.reason || "URL recusada.");
      window.open(validation.url, "_blank", "noopener,noreferrer");
      reset(`Navegação autorizada para ${new URL(validation.url).hostname}.`);
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "A ação confirmada falhou.");
    }
  }

  function chooseProject(project: LocalProject) {
    setCandidates([]);
    if (candidateAction === "summary") {
      void summarizeProject(project);
      return;
    }
    setPending({ kind: "project", project });
    setState("review");
    setMessage(
      `Confirme a abertura de ${project.name} (${project.root}/${project.relative_path}) no Claude Code.`
    );
  }

  return (
    <section
      aria-labelledby="cockpit-command-title"
      className="design-cockpit-command rounded-2xl border border-slate-700 bg-slate-950 shadow-sm"
    >
      <div className="flex flex-col gap-3 p-3 sm:flex-row sm:items-center">
        <div className="flex min-w-0 flex-1 items-center gap-3">
          <div
            className={cn(
              "grid size-10 shrink-0 place-items-center rounded-lg bg-slate-900 text-slate-500",
              voice.listening && "text-cyan-300"
            )}
          >
            {voice.listening ? <Mic size={18} /> : <Keyboard size={18} />}
          </div>
          <div className="min-w-0 flex-1">
            <label id="cockpit-command-title" htmlFor="cockpit-command" className="sr-only">
              Campo de comando do Cockpit
            </label>
            <input
              id="cockpit-command"
              value={input}
              onChange={(event) => {
                setInput(event.target.value);
                setState(event.target.value ? "review" : "idle");
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  void prepareCommand();
                }
              }}
              placeholder="Ex.: abra o Claude Code no projeto Aurora"
              className="h-10 w-full bg-transparent text-sm text-slate-100 outline-none placeholder:text-slate-600"
              autoComplete="off"
            />
            <div className="flex items-center gap-2 text-xs">
              <span
                className={cn(
                  "font-medium",
                  state === "error"
                    ? "text-rose-300"
                    : state === "listening"
                      ? "text-cyan-300"
                      : "text-slate-500"
                )}
              >
                {statusLabel}
              </span>
              <span className="truncate text-slate-600">{message}</span>
            </div>
          </div>
        </div>
        <div className="flex items-center justify-end gap-2">
          {(voice.listening || state === "executing" || input) && (
            <button
              type="button"
              onClick={() => reset()}
              aria-label="Cancelar comando"
              className="grid size-10 place-items-center rounded-lg border border-slate-800 text-slate-500 hover:text-slate-200"
            >
              <X size={16} />
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              if (voice.listening) {
                voice.stopListening();
                setState(input ? "review" : "idle");
              } else {
                setPending(null);
                setCandidates([]);
                setState("listening");
                setMessage("Fale; a transcrição não será executada automaticamente.");
                voice.startListening();
              }
            }}
            aria-label={voice.listening ? "Parar captura de voz" : "Iniciar captura de voz"}
            className={cn(
              "grid size-10 place-items-center rounded-lg border border-slate-700 text-slate-400 hover:text-slate-100",
              voice.listening && "border-cyan-400/60 text-cyan-300"
            )}
          >
            {voice.listening ? (
              <Square size={15} />
            ) : voice.supported ? (
              <Mic size={17} />
            ) : (
              <MicOff size={17} />
            )}
          </button>
          <button
            type="button"
            onClick={() => void prepareCommand()}
            disabled={!input.trim() || state === "executing"}
            aria-label="Revisar comando"
            className="grid size-10 place-items-center rounded-lg bg-cyan-400 text-slate-950 hover:bg-cyan-300 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Send size={16} />
          </button>
        </div>
      </div>

      {(pending || candidates.length > 0 || voice.lastRecognitionError) && (
        <div className="border-t border-slate-800 px-4 py-3">
          {voice.lastRecognitionError && (
            <p role="alert" className="text-sm text-rose-200">
              {voice.lastRecognitionError}
            </p>
          )}
          {candidates.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {candidates.map((project) => (
                <button
                  key={project.id}
                  type="button"
                  onClick={() => chooseProject(project)}
                  className="rounded-lg border border-slate-700 px-3 py-2 text-left text-xs text-slate-300 hover:border-cyan-400/50"
                >
                  <span className="block font-medium text-slate-100">{project.name}</span>
                  <span className="mt-1 block text-slate-600">
                    {project.root}/{project.relative_path}
                  </span>
                </button>
              ))}
            </div>
          )}
          {pending && (
            <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
              <p className="text-pretty text-sm text-slate-400">{message}</p>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => reset()}
                  className="min-h-10 rounded-lg border border-slate-700 px-4 text-sm text-slate-300 hover:bg-slate-900"
                >
                  <X size={14} className="mr-2 inline" />
                  Cancelar
                </button>
                <button
                  type="button"
                  onClick={() => void confirmPending()}
                  className="min-h-10 rounded-lg bg-cyan-400 px-4 text-sm font-semibold text-slate-950 hover:bg-cyan-300"
                >
                  <Check size={14} className="mr-2 inline" />
                  Confirmar
                </button>
              </div>
            </div>
          )}
        </div>
      )}
      {resultText && (
        <div className="border-t border-slate-800 px-4 py-3" aria-live="polite">
          <p className="text-pretty text-sm leading-6 text-slate-300">{resultText}</p>
        </div>
      )}
    </section>
  );
}
