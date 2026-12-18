// Mapa cor → classes Tailwind (gradiente/borda/texto).
// Traduz a tabela de docs/reference/UI_CONCEPT.md.

export interface AgentTheme {
  gradient: string; // bg gradient para o avatar
  ring: string; // cor da borda/realce
  text: string; // cor do texto de destaque
}

const THEMES: Record<string, AgentTheme> = {
  blue: { gradient: "from-sky-500 to-blue-700", ring: "ring-sky-400", text: "text-sky-300" },
  slate: {
    gradient: "from-slate-600 to-slate-900",
    ring: "ring-slate-400",
    text: "text-slate-300",
  },
  "blue-red": {
    gradient: "from-blue-600 to-red-600",
    ring: "ring-blue-400",
    text: "text-blue-300",
  },
  "red-gold": {
    gradient: "from-red-600 to-amber-400",
    ring: "ring-amber-400",
    text: "text-amber-300",
  },
  green: {
    gradient: "from-emerald-500 to-green-700",
    ring: "ring-emerald-400",
    text: "text-emerald-300",
  },
  "black-red": {
    gradient: "from-neutral-900 to-red-700",
    ring: "ring-red-500",
    text: "text-red-300",
  },
  "red-blue": { gradient: "from-red-600 to-blue-600", ring: "ring-red-400", text: "text-red-300" },
  purple: {
    gradient: "from-purple-500 to-fuchsia-700",
    ring: "ring-purple-400",
    text: "text-purple-300",
  },
  "electric-blue": {
    gradient: "from-cyan-400 to-blue-600",
    ring: "ring-cyan-400",
    text: "text-cyan-300",
  },
  "black-violet": {
    gradient: "from-neutral-900 to-violet-700",
    ring: "ring-violet-500",
    text: "text-violet-300",
  },
  orange: {
    gradient: "from-orange-500 to-amber-600",
    ring: "ring-orange-400",
    text: "text-orange-300",
  },
  "green-yellow": {
    gradient: "from-lime-400 to-emerald-600",
    ring: "ring-lime-400",
    text: "text-lime-300",
  },
  violet: {
    gradient: "from-violet-500 to-purple-700",
    ring: "ring-violet-400",
    text: "text-violet-300",
  },
  "orange-brown": {
    gradient: "from-orange-600 to-amber-900",
    ring: "ring-orange-500",
    text: "text-orange-300",
  },
  "red-gray": { gradient: "from-red-600 to-slate-600", ring: "ring-red-400", text: "text-red-300" },
  "red-black": {
    gradient: "from-red-700 to-neutral-900",
    ring: "ring-red-500",
    text: "text-red-300",
  },
};

const FALLBACK: AgentTheme = {
  gradient: "from-slate-600 to-slate-800",
  ring: "ring-slate-400",
  text: "text-slate-300",
};

export function agentTheme(color: string): AgentTheme {
  return THEMES[color] ?? FALLBACK;
}
