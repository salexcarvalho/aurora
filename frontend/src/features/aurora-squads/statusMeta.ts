import { Check, Circle, Hourglass, Play, Search, X, type LucideIcon } from "lucide-react";
import type { AgentState } from "./types";

type StatusMeta = { label: string; icon: LucideIcon; badge: string; ring: string };

const BASE_BADGE = "border";

/** Rótulo (texto), ícone e estilo por estado. A cor nunca é o único indicador. */
export const STATUS_META: Record<AgentState, StatusMeta> = {
  idle: {
    label: "parado",
    icon: Circle,
    badge: `${BASE_BADGE} border-aurora-navy-line text-aurora-ivory-dim`,
    ring: "#2a3b66",
  },
  analyzing: {
    label: "analisando",
    icon: Search,
    badge: `${BASE_BADGE} border-sky-300/50 text-sky-200`,
    ring: "#7dd3fc",
  },
  executing: {
    label: "executando",
    icon: Play,
    badge: `${BASE_BADGE} border-aurora-copper text-aurora-copper`,
    ring: "#c0763a",
  },
  awaiting_approval: {
    label: "aguardando aprovação",
    icon: Hourglass,
    badge: `${BASE_BADGE} border-amber-200/60 text-amber-100`,
    ring: "#fde68a",
  },
  done: {
    label: "concluído",
    icon: Check,
    badge: `${BASE_BADGE} border-emerald-300/50 text-emerald-200`,
    ring: "#6ee7b7",
  },
  failed: {
    label: "falha",
    icon: X,
    badge: `${BASE_BADGE} border-rose-300/60 text-rose-200`,
    ring: "#fda4af",
  },
};

/** Estados em que o avatar anima. */
export const ANIMATED_STATES: readonly AgentState[] = ["analyzing", "executing"];

export function formatTime(iso: string): string {
  return iso.slice(11, 19);
}
