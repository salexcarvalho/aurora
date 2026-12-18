const COLORS: Record<string, { dot: string; border: string; text: string }> = {
  "#38bdf8": { dot: "bg-sky-400", border: "border-l-sky-400", text: "text-sky-300" },
  "#a78bfa": { dot: "bg-violet-400", border: "border-l-violet-400", text: "text-violet-300" },
  "#34d399": { dot: "bg-emerald-400", border: "border-l-emerald-400", text: "text-emerald-300" },
  "#f59e0b": { dot: "bg-amber-400", border: "border-l-amber-400", text: "text-amber-300" },
  "#fb7185": { dot: "bg-rose-400", border: "border-l-rose-400", text: "text-rose-300" },
};

const FALLBACK = COLORS["#38bdf8"];

export const PERSONAL_COLOR_OPTIONS = [
  ["#38bdf8", "Azul"],
  ["#a78bfa", "Violeta"],
  ["#34d399", "Verde"],
  ["#f59e0b", "Âmbar"],
  ["#fb7185", "Rosa"],
] as const;

export function personalDotClass(color?: string) {
  return COLORS[color?.toLowerCase() ?? ""]?.dot ?? FALLBACK.dot;
}

export function personalBorderClass(color?: string) {
  return COLORS[color?.toLowerCase() ?? ""]?.border ?? FALLBACK.border;
}

export function personalTextClass(color?: string) {
  return COLORS[color?.toLowerCase() ?? ""]?.text ?? FALLBACK.text;
}
