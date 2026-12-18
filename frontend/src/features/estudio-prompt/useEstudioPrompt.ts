import { useCallback, useEffect, useRef, useState, type MutableRefObject } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { auroraStudioApi, secretSpans, studioErrorMessage } from "../../lib/auroraStudioApi";
import type {
  StudioApproved,
  StudioInputMode,
  StudioRoundCreated,
  StudioRoundDetail,
  StudioSecretSpan,
  StudioSessionCreated,
} from "../../types/estudio";
import {
  applyStudioEvent,
  EMPTY_PROGRESS,
  ensureRound,
  latestCompletedRound,
  latestRound,
  lengthProblem,
  markRoundCancelled,
  planRetry,
  promptProblem,
  type RoundProgress,
  type StudioEvent,
  type StudioProgress,
} from "./studioModel";
import { useStudioStream } from "./useStudioStream";

const STORAGE_KEY = "aurora.studio.session";

function readStoredSession(): string | null {
  try {
    return window.sessionStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function writeStoredSession(sessionId: string | null) {
  try {
    if (sessionId) window.sessionStorage.setItem(STORAGE_KEY, sessionId);
    else window.sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // Storage indisponível (modo privado): a sessão só não sobrevive ao reload.
  }
}

export interface StudioStartInput {
  text: string;
  mode: StudioInputMode;
  projectId: string | null;
  useSpeckit: boolean;
}

interface RevisionRequest {
  instruction: string;
  promptText: string;
  /** Presente = rodada `corp_adapt` para este projeto Corp (só o Opus, sem revisores). */
  adaptProjectId?: string;
}

interface ApprovalPayload {
  roundId: string;
  text: string;
}

export interface StudioApproval {
  hash: string;
  roundId: string;
  text: string;
}

interface MutationHandlers {
  onError: (error: unknown) => void;
  onApproveError: (error: unknown, payload: ApprovalPayload) => void;
  onCreated: (created: StudioSessionCreated, input: StudioStartInput) => void;
  onRevised: (created: StudioRoundCreated) => void;
  onCancelled: (roundId: string) => void;
  onApproved: (result: StudioApproved, payload: ApprovalPayload) => void;
}

/** As quatro chamadas de escrita do Estúdio (sessão, nova rodada, cancelar, aprovar). */
function useStudioMutations(sessionId: string | null, handlers: MutationHandlers) {
  const create = useMutation({
    mutationFn: (input: StudioStartInput) =>
      auroraStudioApi.createSession({
        input_text: input.text,
        input_mode: input.mode,
        project_id: input.projectId,
        use_speckit: input.useSpeckit,
      }),
    onSuccess: handlers.onCreated,
    onError: handlers.onError,
  });
  const revise = useMutation({
    mutationFn: (request: RevisionRequest) =>
      auroraStudioApi.createRound(sessionId as string, {
        ...(request.instruction ? { instruction: request.instruction } : {}),
        ...(request.promptText ? { prompt_text: request.promptText } : {}),
        ...(request.adaptProjectId
          ? { kind: "corp_adapt" as const, project_id: request.adaptProjectId }
          : {}),
      }),
    onSuccess: handlers.onRevised,
    onError: handlers.onError,
  });
  const cancel = useMutation({
    mutationFn: (roundId: string) => auroraStudioApi.cancelRound(sessionId as string, roundId),
    onSuccess: (_result, roundId) => handlers.onCancelled(roundId),
    onError: handlers.onError,
  });
  const approve = useMutation({
    mutationFn: (payload: ApprovalPayload) =>
      auroraStudioApi.approve(sessionId as string, {
        round_id: payload.roundId,
        prompt_text: payload.text,
      }),
    onSuccess: handlers.onApproved,
    onError: handlers.onApproveError,
  });
  return { create, revise, cancel, approve };
}

/** Rascunhos do prompt por rodada (a edição à mão sobrevive a trocar de versão). */
function useStudioDrafts(view: RoundProgress | null, original: string) {
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const draftText = view ? (drafts[view.roundId] ?? original) : "";
  const setDraft = useCallback(
    (text: string) => {
      if (view) setDrafts((current) => ({ ...current, [view.roundId]: text }));
    },
    [view]
  );
  const clearDrafts = useCallback(() => setDrafts({}), []);
  return { draftText, setDraft, clearDrafts };
}

interface ActionsContext {
  mutations: Pick<ReturnType<typeof useStudioMutations>, "create" | "revise" | "approve">;
  state: { draftText: string; view: RoundProgress | null; roundCount: number };
  refs: {
    start: MutableRefObject<StudioStartInput | null>;
    revision: MutableRefObject<RevisionRequest | null>;
  };
  setNotice: (notice: string | null) => void;
  reset: () => void;
}

/** Ações do usuário sobre a sessão: iniciar, ajustar (nova rodada), adaptar ao Corp, aprovar e tentar de novo. */
function useStudioActions({ mutations, state, refs, setNotice, reset }: Readonly<ActionsContext>) {
  const { create, revise, approve } = mutations;
  const { draftText, view, roundCount } = state;

  const start = useCallback(
    (input: StudioStartInput) => {
      refs.start.current = input;
      setNotice(null);
      create.mutate(input);
    },
    [create, refs.start, setNotice]
  );

  const reviseWith = useCallback(
    (request: RevisionRequest) => {
      const problem = lengthProblem(request.promptText);
      if (problem) return setNotice(problem);
      refs.revision.current = request;
      revise.mutate(request);
    },
    [refs.revision, revise, setNotice]
  );

  const nextRound = useCallback(
    (instruction: string) => reviseWith({ instruction: instruction.trim(), promptText: draftText }),
    [draftText, reviseWith]
  );

  const adaptTo = useCallback(
    (projectId: string) =>
      reviseWith({ instruction: "", promptText: draftText, adaptProjectId: projectId }),
    [draftText, reviseWith]
  );

  const approveCurrent = useCallback(() => {
    const problem = promptProblem(draftText);
    if (problem || !view) return setNotice(problem);
    approve.mutate({ roundId: view.roundId, text: draftText });
  }, [approve, draftText, setNotice, view]);

  const retry = useCallback(() => {
    const plan = planRetry({
      roundCount,
      hasView: view !== null,
      hasStart: refs.start.current !== null,
      hasRevision: refs.revision.current !== null,
    });
    if (plan === "restart" && refs.start.current) start(refs.start.current);
    else if (plan === "revise" && refs.revision.current) reviseWith(refs.revision.current);
    else if (plan === "reset") reset();
    else reviseWith({ instruction: "", promptText: draftText });
  }, [draftText, refs.revision, refs.start, reset, reviseWith, roundCount, start, view]);

  return { start, nextRound, adaptTo, approve: approveCurrent, retry };
}

/** Estado e ações do painel do Estúdio de Prompt (sessão, rodadas, edição, aprovação). */
export function useEstudioPrompt({ open }: Readonly<{ open: boolean }>) {
  const [sessionId, setSessionId] = useState<string | null>(readStoredSession);
  const [progress, setProgress] = useState<StudioProgress>(EMPTY_PROGRESS);
  const [selectedRoundId, setSelectedRoundId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [approval, setApproval] = useState<StudioApproval | null>(null);
  const [flagged, setFlagged] = useState<StudioSecretSpan[]>([]);
  const startRef = useRef<StudioStartInput | null>(null);
  const revisionRef = useRef<RevisionRequest | null>(null);

  const latest = latestRound(progress);
  const running = latest?.status === "running";
  const view: RoundProgress | null =
    progress.rounds.find((round) => round.roundId === selectedRoundId) ??
    latestCompletedRound(progress);

  const stream = useStudioStream({
    sessionId,
    enabled: open || running,
    lastEventId: progress.lastEventId,
    activeRoundId: latest?.status === "running" ? latest.roundId : null,
    onEvent: useCallback((event: StudioEvent) => {
      setProgress((current) => applyStudioEvent(current, event));
    }, []),
  });

  const detail = useQuery<StudioRoundDetail>({
    queryKey: ["aurora", "studio", sessionId, "round", view?.roundId],
    queryFn: () => auroraStudioApi.getRound(sessionId as string, (view as RoundProgress).roundId),
    enabled: Boolean(sessionId && view),
    retry: false,
    staleTime: Number.POSITIVE_INFINITY,
  });
  const {
    draftText,
    setDraft: storeDraft,
    clearDrafts,
  } = useStudioDrafts(view, detail.data?.prompt_text ?? "");
  const setDraft = useCallback(
    (text: string) => {
      setFlagged([]);
      storeDraft(text);
    },
    [storeDraft]
  );

  const reset = useCallback(() => {
    setSessionId(null);
    writeStoredSession(null);
    setProgress(EMPTY_PROGRESS);
    setSelectedRoundId(null);
    setApproval(null);
    setFlagged([]);
    setNotice(null);
    clearDrafts();
    startRef.current = null;
    revisionRef.current = null;
  }, [clearDrafts]);

  useEffect(() => {
    if (stream.connection !== "gone") return;
    reset();
    setNotice("A sessão anterior do Estúdio não existe mais. Comece de novo.");
  }, [stream.connection, reset]);

  const { create, revise, cancel, approve } = useStudioMutations(sessionId, {
    onError: (error) => setNotice(studioErrorMessage(error)),
    onApproveError: (error, payload) => {
      setNotice(studioErrorMessage(error));
      // O backend mede as posições no texto sem os espaços das pontas.
      setFlagged(secretSpans(error, payload.text.length - payload.text.trimStart().length));
    },
    onCreated: (created, input) => {
      reset();
      startRef.current = input;
      setSessionId(created.session_id);
      writeStoredSession(created.session_id);
      setProgress(ensureRound(EMPTY_PROGRESS, created.round_id, 1));
    },
    onRevised: (created) => {
      setNotice(null);
      setSelectedRoundId(null);
      setProgress((current) => ensureRound(current, created.round_id));
    },
    onCancelled: (roundId) => setProgress((current) => markRoundCancelled(current, roundId)),
    onApproved: (result, payload) => {
      setNotice(null);
      setFlagged([]);
      setApproval({ hash: result.prompt_hash, roundId: payload.roundId, text: payload.text });
    },
  });

  const actions = useStudioActions({
    mutations: { create, revise, approve },
    state: { draftText, view, roundCount: progress.rounds.length },
    refs: { start: startRef, revision: revisionRef },
    setNotice,
    reset,
  });

  return {
    sessionId,
    progress,
    latest,
    running,
    view,
    detail,
    draftText,
    setDraft,
    selectRound: setSelectedRoundId,
    secretSpans: flagged,
    notice,
    dismissNotice: () => setNotice(null),
    approval,
    connection: stream.connection,
    reconnect: stream.reconnect,
    start: actions.start,
    nextRound: actions.nextRound,
    adaptTo: actions.adaptTo,
    approve: actions.approve,
    retry: actions.retry,
    cancelRound: (roundId: string) => cancel.mutate(roundId),
    reset,
    busy: create.isPending || revise.isPending || approve.isPending || cancel.isPending,
    creating: create.isPending,
  };
}

export type EstudioPromptController = ReturnType<typeof useEstudioPrompt>;
