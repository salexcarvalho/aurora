import type { AuroraAlert, AuroraAlertLevel } from "../types/aurora";

/** Horário silencioso: 22:00 (inclusive) até 06:59, hora local. */
export const QUIET_START_HOUR = 22;
export const QUIET_END_HOUR = 7;

export function isQuietHours(date: Date): boolean {
  const hour = date.getHours();
  return hour >= QUIET_START_HOUR || hour < QUIET_END_HOUR;
}

/**
 * Som e toast: `info` nunca; `urgente` sempre; `importante` fora do horário silencioso.
 */
export function shouldNotify(level: AuroraAlertLevel, date: Date): boolean {
  if (level === "urgente") return true;
  if (level === "importante") return !isQuietHours(date);
  return false;
}

/** Alertas ainda não vistos pelo polling anterior e não lidos (ids de `prevIds` são ignorados). */
export function pickNewAlerts(prevIds: ReadonlySet<string>, items: readonly AuroraAlert[]) {
  return items.filter((item) => !item.seen && !prevIds.has(item.id));
}

const LEVEL_RANK: Record<AuroraAlertLevel, number> = { info: 0, importante: 1, urgente: 2 };

/** Nível mais alto entre os alertas (urgente > importante > info), ou null se vazio. */
export function highestLevel(items: readonly AuroraAlert[]): AuroraAlertLevel | null {
  let best: AuroraAlertLevel | null = null;
  for (const { level } of items) {
    if (best === null || LEVEL_RANK[level] > LEVEL_RANK[best]) best = level;
  }
  return best;
}

const RELATIVE = new Intl.RelativeTimeFormat("pt-BR", { numeric: "auto" });
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;
const WEEK = 7 * DAY;

/** "há 5 minutos", "ontem"; acima de uma semana, data curta pt-BR. */
export function relativeTimeLabel(iso: string, now: Date = new Date()): string {
  const target = new Date(iso);
  if (Number.isNaN(target.getTime())) return iso;
  const diff = target.getTime() - now.getTime();
  const abs = Math.abs(diff);
  if (abs < MINUTE) return "agora";
  if (abs < HOUR) return RELATIVE.format(Math.round(diff / MINUTE), "minute");
  if (abs < DAY) return RELATIVE.format(Math.round(diff / HOUR), "hour");
  if (abs < WEEK) return RELATIVE.format(Math.round(diff / DAY), "day");
  return target.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
}

/** Instante mais recente (ISO original) entre os alertas, ou null se vazio. */
export function latestAlertAt(items: readonly AuroraAlert[]): string | null {
  let best: AuroraAlert | null = null;
  for (const item of items) {
    if (!best || Date.parse(item.at) > Date.parse(best.at)) best = item;
  }
  return best ? best.at : null;
}

/** "1 não lido" / "N não lidos" (usado no aria-label do sino). */
export function unreadLabel(count: number): string {
  return count === 1 ? "1 não lido" : `${count} não lidos`;
}
