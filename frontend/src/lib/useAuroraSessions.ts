import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PERM_MANAGE } from "../features/aurora-sessions/ui";
import type { AuroraSessionStudioFilter } from "../types/aurora";
import { auroraApi } from "./auroraApi";
import { useAuth } from "./auth";

export const SESSIONS_QUERY_KEY = ["aurora", "sessions"] as const;

export function useAuroraSessions(studio: AuroraSessionStudioFilter = "include") {
  return useQuery({
    queryKey: [...SESSIONS_QUERY_KEY, "list", studio],
    queryFn: () => auroraApi.listSessions(studio),
    retry: false,
  });
}

export function useAuroraSession(sessionId: string | null) {
  return useQuery({
    queryKey: [...SESSIONS_QUERY_KEY, sessionId],
    queryFn: () => auroraApi.getSession(sessionId as string),
    enabled: sessionId !== null,
    retry: false,
  });
}

export function useAuroraSessionEvents(sessionId: string) {
  return useQuery({
    queryKey: [...SESSIONS_QUERY_KEY, sessionId, "events"],
    queryFn: () => auroraApi.listSessionEvents(sessionId),
    retry: false,
  });
}

/** Mutação sobre sessões: ao concluir, recarrega a lista e o detalhe da sessão aberta. */
export function useSessionMutation<TVariables, TResult>(
  mutationFn: (variables: TVariables) => Promise<TResult>
) {
  const client = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: () => client.invalidateQueries({ queryKey: SESSIONS_QUERY_KEY }),
  });
}

/** Ações de escrita nas sessões exigem `squads.manage`; sem ela a tela fica só leitura. */
export function useCanManageSessions(): boolean {
  return useAuth().hasPermission(PERM_MANAGE);
}
