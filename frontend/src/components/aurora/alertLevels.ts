import type { AuroraAlertLevel } from "../../types/aurora";

export const LEVEL_STYLE: Record<
  AuroraAlertLevel,
  { label: string; dot: string; text: string; border: string }
> = {
  info: {
    label: "Info",
    dot: "bg-sky-400",
    text: "text-sky-300",
    border: "border-slate-700",
  },
  importante: {
    label: "Importante",
    dot: "bg-amber-400",
    text: "text-amber-300",
    border: "border-amber-400/40",
  },
  urgente: {
    label: "Urgente",
    dot: "bg-rose-400",
    text: "text-rose-300",
    border: "border-rose-400/50",
  },
};
