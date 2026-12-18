import { useQuery } from "@tanstack/react-query";
import { auroraApi } from "./auroraApi";

export const AURORA_REFETCH_MS = 5 * 60_000;

export function useAuroraAgenda(date?: string) {
  return useQuery({
    queryKey: ["aurora", "agenda", date ?? "today"],
    queryFn: () => auroraApi.getAgendaToday(date),
    retry: false,
    staleTime: 60_000,
    refetchInterval: AURORA_REFETCH_MS,
  });
}

export function useAuroraWeather() {
  return useQuery({
    queryKey: ["aurora", "weather"],
    queryFn: auroraApi.getWeather,
    retry: false,
    staleTime: 60_000,
    refetchInterval: AURORA_REFETCH_MS,
  });
}

export const ALERTS_REFETCH_MS = 30_000;
export const UPTIME_REFETCH_MS = 60_000;
export const ALERTS_QUERY_KEY = ["aurora", "alerts"] as const;

export function useAuroraAlerts() {
  return useQuery({
    queryKey: ALERTS_QUERY_KEY,
    queryFn: () => auroraApi.getAlerts(),
    retry: false,
    refetchInterval: ALERTS_REFETCH_MS,
    // Sem isto o polling pausa com a aba oculta e o aviso sonoro nunca chega.
    refetchIntervalInBackground: true,
  });
}

export function useAuroraUptime() {
  return useQuery({
    queryKey: ["aurora", "uptime"],
    queryFn: auroraApi.getUptime,
    retry: false,
    staleTime: 30_000,
    refetchInterval: UPTIME_REFETCH_MS,
  });
}

export const BRIEFING_REFETCH_MS = 30 * 60_000;

export const BRIEFING_QUERY_KEY = ["aurora", "briefing", "today"] as const;
export const MORNING_SETTINGS_QUERY_KEY = ["aurora", "morning", "settings"] as const;

export function useAuroraMorningBriefing() {
  return useQuery({
    queryKey: BRIEFING_QUERY_KEY,
    queryFn: auroraApi.getMorningBriefing,
    retry: false,
    staleTime: 5 * 60_000,
    refetchInterval: BRIEFING_REFETCH_MS,
  });
}

export const RUNS_REFETCH_MS = 30_000;

export function useAuroraRuns() {
  return useQuery({
    queryKey: ["aurora", "runs"],
    queryFn: auroraApi.getRuns,
    retry: false,
    refetchInterval: RUNS_REFETCH_MS,
  });
}

export const NOW_REFETCH_MS = 60_000;

export function useAuroraNow() {
  return useQuery({
    queryKey: ["aurora", "now"],
    queryFn: auroraApi.getNow,
    retry: false,
    staleTime: 30_000,
    refetchInterval: NOW_REFETCH_MS,
  });
}
