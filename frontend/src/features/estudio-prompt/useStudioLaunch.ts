import { useCallback, useMemo, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { auroraApi } from "../../lib/auroraApi";
import { auroraStudioApi, studioErrorMessage } from "../../lib/auroraStudioApi";
import type { StudioIde, StudioLaunchOrca, StudioLaunchVscode } from "../../types/estudio";
import {
  EMPTY_CHOICE,
  launchBlockReason,
  resolveSelection,
  runIsActive,
  runOfTask,
  type LaunchChoice,
} from "./launchModel";

const POLL_MS = 5000;

type LaunchStep = "launch" | "approve" | "execute" | "vscode";

const STEP_LABELS: Record<LaunchStep, string> = {
  launch: "Criar a tarefa",
  approve: "Emitir a aprovação de uso único",
  execute: "Executar no Orca",
  vscode: "Abrir no VS Code (e criar a worktree, se pedida)",
};

/** Resultado do lançamento: Orca (run acompanhado em `/sessoes`) ou VS Code (prompt pré-preenchido, sem envio). */
export type LaunchOutcome =
  { kind: "orca"; orca: StudioLaunchOrca } | { kind: "vscode"; vscode: StudioLaunchVscode };

/**
 * Encadeia o fluxo existente a partir de UM clique: tarefa + dispatch (Estúdio), aprovação de uso único e execução
 * (`/aurora/sessions/tasks`). O token vive só neste escopo (memória), nunca em estado nem armazenamento.
 */
async function runOrcaLaunch(
  sessionId: string,
  launchHash: string,
  onStep: (step: LaunchStep) => void
): Promise<StudioLaunchOrca> {
  onStep("launch");
  const launched = await auroraStudioApi.launchOrca(sessionId, launchHash);
  onStep("approve");
  const approval = await auroraApi.approveSessionTaskExecution(launched.task_id);
  onStep("execute");
  await auroraApi.executeSessionTask(launched.task_id, approval.approval_token);
  return launched;
}

/** VS Code: UM clique (a confirmação humana vai no corpo); o backend emite a aprovação assinada R2. */
async function runVscodeLaunch(
  sessionId: string,
  launchHash: string,
  onStep: (step: LaunchStep) => void
): Promise<StudioLaunchVscode> {
  onStep("vscode");
  return auroraStudioApi.launchVscode(sessionId, launchHash);
}

async function runLaunch(
  sessionId: string,
  request: { launchHash: string; ide: StudioIde },
  onStep: (step: LaunchStep) => void
): Promise<LaunchOutcome> {
  if (request.ide === "vscode") {
    return { kind: "vscode", vscode: await runVscodeLaunch(sessionId, request.launchHash, onStep) };
  }
  return { kind: "orca", orca: await runOrcaLaunch(sessionId, request.launchHash, onStep) };
}

export interface UseStudioLaunchArgs {
  sessionId: string;
  /** Hash do prompt aprovado: muda quando o usuário aprova outro texto. */
  promptHash: string;
}

/** Estado do lançamento (Orca ou VS Code): opções, escolhas, prévia, confirmação ("Aprovar e executar") e acompanhamento. */
export function useStudioLaunch({ sessionId, promptHash }: Readonly<UseStudioLaunchArgs>) {
  const [choice, setChoice] = useState<LaunchChoice>(EMPTY_CHOICE);
  const [failure, setFailure] = useState<string | null>(null);
  const step = useRef<LaunchStep>("launch");

  const options = useQuery({
    queryKey: ["aurora", "studio", sessionId, "launch-options", promptHash],
    queryFn: () => auroraStudioApi.launchOptions(sessionId),
    retry: false,
  });
  const selection = useMemo(
    () => (options.data ? resolveSelection(options.data, choice) : null),
    [options.data, choice]
  );
  const blockReason =
    options.data && selection ? launchBlockReason(options.data, selection) : "Carregando opções.";

  const preview = useMutation({
    mutationFn: () => {
      const vscode = selection?.ide === "vscode";
      return auroraStudioApi.launchPreview(sessionId, {
        project_id: selection?.projectId ?? "",
        ide: selection?.ide ?? "orca",
        new_worktree: selection?.worktree ?? !vscode,
        use_speckit: selection?.speckit ?? false,
        ...(vscode
          ? {
              use_workspace: (selection?.workspace ?? false) && !selection?.worktree,
              us_id: selection?.usId,
            }
          : {}),
      });
    },
    onMutate: () => setFailure(null),
    onError: (error) => setFailure(studioErrorMessage(error)),
  });
  const { reset: resetPreview } = preview;

  const confirm = useMutation({
    mutationFn: (request: { launchHash: string; ide: StudioIde }) =>
      runLaunch(sessionId, request, (current) => {
        step.current = current;
      }),
    onMutate: () => setFailure(null),
    onError: (error) => setFailure(`${STEP_LABELS[step.current]}: ${studioErrorMessage(error)}`),
  });

  const update = useCallback(
    (patch: Partial<LaunchChoice>) => {
      setChoice((current) => ({ ...current, ...patch }));
      setFailure(null);
      resetPreview();
    },
    [resetPreview]
  );

  const launched = confirm.data ?? null;
  const orcaTask = launched?.kind === "orca" ? launched.orca.task_id : null;
  const tracking = useQuery({
    queryKey: ["aurora", "studio", sessionId, "launch-run", orcaTask],
    queryFn: () => auroraApi.getSession(sessionId),
    enabled: orcaTask !== null,
    retry: false,
    refetchInterval: (query) =>
      orcaTask && runIsActive(runOfTask(query.state.data, orcaTask)) ? POLL_MS : false,
  });

  return {
    options,
    selection,
    blockReason,
    setProject: (projectId: string) => update({ projectId, ide: null }),
    setIde: (ide: StudioIde) => update({ ide }),
    setSpeckit: (speckit: boolean) => update({ speckit }),
    setWorkspace: (workspace: boolean) => update({ workspace }),
    setWorktree: (worktree: boolean) => update({ worktree }),
    setUsText: (usText: string) => update({ usText, usLater: false }),
    setUsLater: (usLater: boolean) => update({ usLater, usText: usLater ? "" : choice.usText }),
    preview,
    requestPreview: () => preview.mutate(),
    confirm: () =>
      preview.data &&
      confirm.mutate({ launchHash: preview.data.launch_hash, ide: preview.data.preview.ide }),
    confirming: confirm.isPending,
    launched,
    run: orcaTask ? runOfTask(tracking.data, orcaTask) : null,
    failure,
  };
}

export type StudioLaunchController = ReturnType<typeof useStudioLaunch>;
