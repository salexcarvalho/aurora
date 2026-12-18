import type { QueryClient } from "@tanstack/react-query";
import { auroraApi } from "./auroraApi";

/** Frase curta falada/exibida assim que a sincronização começa (leva cerca de 1 minuto). */
export const AGENDA_SYNC_START_MESSAGE = "Sincronizando a agenda...";
export const AGENDA_SYNC_OK_MESSAGE = "Agenda sincronizada.";
export const AGENDA_SYNC_FAIL_MESSAGE = "Não consegui sincronizar a agenda agora.";

export interface AgendaSyncOutcome {
  synced: boolean;
  message: string;
}

/** Cards que leem a agenda: Aurora (Cockpit/HUD) e calendário pessoal (Dashboard/Agenda). */
const AGENDA_QUERY_KEYS = [["aurora", "agenda"], ["personal-calendar"]] as const;

let inFlight: Promise<AgendaSyncOutcome> | null = null;

async function runSync(queryClient: QueryClient): Promise<AgendaSyncOutcome> {
  try {
    const result = await auroraApi.syncAgenda();
    if (!result.sincronizado) {
      return { synced: false, message: result.motivo?.trim() || AGENDA_SYNC_FAIL_MESSAGE };
    }
    await Promise.all(
      AGENDA_QUERY_KEYS.map((queryKey) => queryClient.invalidateQueries({ queryKey }))
    );
    return { synced: true, message: result.fala?.trim() || AGENDA_SYNC_OK_MESSAGE };
  } catch {
    return { synced: false, message: AGENDA_SYNC_FAIL_MESSAGE };
  }
}

/**
 * Dispara a sincronização real da agenda (Hermes) e, só se der certo, recarrega os cards.
 * Chamadas simultâneas compartilham a mesma execução (não duplica o coletor).
 */
export function syncAgenda(queryClient: QueryClient): Promise<AgendaSyncOutcome> {
  inFlight ??= runSync(queryClient).finally(() => {
    inFlight = null;
  });
  return inFlight;
}
