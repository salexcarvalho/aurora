import {
  Cloud,
  CloudDrizzle,
  CloudFog,
  CloudLightning,
  CloudRain,
  CloudSnow,
  CloudSun,
  Sun,
  type LucideIcon,
} from "lucide-react";
import type { AuroraAlertColor } from "../types/aurora";

const WALL_CLOCK = /T(\d{2}):(\d{2})/;
const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})/;

/** Hora "HH:MM" do relógio do backend (sem converter para o fuso do navegador). */
export function clockTime(value: string | null | undefined): string {
  if (!value) return "--:--";
  const match = WALL_CLOCK.exec(value);
  if (match) return `${match[1]}:${match[2]}`;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
}

/** "2026-11-13T09:00" → "13/11 09:00". */
export function shortDateTime(value: string | null | undefined): string {
  if (!value) return "";
  const date = DATE_ONLY.exec(value);
  const time = WALL_CLOCK.exec(value);
  if (!date) return value;
  return `${date[3]}/${date[2]}${time ? ` ${time[1]}:${time[2]}` : ""}`;
}

export function formatMinutes(minutes: number): string {
  const total = Math.max(0, Math.round(minutes));
  const hours = Math.floor(total / 60);
  const rest = total % 60;
  if (!hours) return `${rest} min`;
  return rest ? `${hours}h${String(rest).padStart(2, "0")}` : `${hours}h`;
}

export function formatHours(hours: number): string {
  return `${hours.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} h`;
}

export function toDateKey(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

export function todayKey(): string {
  return toDateKey(new Date());
}

export function shiftDateKey(key: string, days: number): string {
  const match = DATE_ONLY.exec(key);
  if (!match) return key;
  const next = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]) + days);
  return toDateKey(next);
}

export function longDateLabel(key: string): string {
  const match = DATE_ONLY.exec(key);
  if (!match) return key;
  return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3])).toLocaleDateString(
    "pt-BR",
    { weekday: "long", day: "numeric", month: "long" }
  );
}

export function isTentative(status: string): boolean {
  return status.toLowerCase() === "tentative";
}

export function statusLabel(status: string): string | null {
  switch (status.toLowerCase()) {
    case "tentative":
      return "Tentativo";
    case "outofoffice":
      return "Fora do escritório";
    case "busy":
    case "":
      return null;
    default:
      return status;
  }
}

/** Ícone aproximado para o código WMO (Open-Meteo). */
export function weatherIcon(code: number): LucideIcon {
  if (code === 0) return Sun;
  if (code <= 2) return CloudSun;
  if (code === 3) return Cloud;
  if (code === 45 || code === 48) return CloudFog;
  if (code >= 51 && code <= 57) return CloudDrizzle;
  if ((code >= 61 && code <= 67) || (code >= 80 && code <= 82)) return CloudRain;
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return CloudSnow;
  if (code >= 95) return CloudLightning;
  return Cloud;
}

export const ALERT_COLOR_LABEL: Record<AuroraAlertColor, string> = {
  yellow: "Amarelo",
  orange: "Laranja",
  red: "Vermelho",
  gray: "Cinza",
};

export function degrees(value: number): string {
  return `${Math.round(value)}°`;
}

/** Só aceita links http(s) vindos de fontes externas. */
export function safeUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const parsed = new URL(value);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null;
  } catch {
    return null;
  }
}
