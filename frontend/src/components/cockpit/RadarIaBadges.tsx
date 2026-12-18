import { ExternalLink } from "lucide-react";
import type { RadarSource } from "../../types";
import { cn } from "../../lib/cn";

const IMPACT_STYLE: Record<string, string> = {
  alto: "bg-rose-500/15 text-rose-200 ring-rose-400/30",
  medio: "bg-amber-500/15 text-amber-200 ring-amber-400/30",
  baixo: "bg-sky-500/15 text-sky-200 ring-sky-400/30",
};

const IMPACT_LABEL: Record<string, string> = {
  alto: "Impacto alto",
  medio: "Impacto médio",
  baixo: "Impacto baixo",
};

const CATEGORY_LABEL: Record<string, string> = {
  lancamento: "Lançamento",
  mercado: "Mercado",
  pesquisa: "Pesquisa",
  regulacao: "Regulação",
  "ferramenta-dev": "Ferramenta dev",
  seguranca: "Segurança",
};

const BADGE_BASE =
  "inline-flex shrink-0 items-center rounded-full px-2 py-0.5 text-[10px] uppercase tracking-wider ring-1";

/** "2026-11-13" → "13/11/2026" sem passar por Date (evita deslocamento de fuso). */
export function formatRadarDate(value: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  return match ? `${match[3]}/${match[2]}/${match[1]}` : value;
}

export function ImpactBadge({ impact }: { impact: string | null }) {
  if (!impact) return null;
  return (
    <span
      className={cn(
        BADGE_BASE,
        IMPACT_STYLE[impact] ?? "bg-slate-500/15 text-slate-300 ring-slate-500/30"
      )}
    >
      {IMPACT_LABEL[impact] ?? impact}
    </span>
  );
}

export function CategoryBadge({ category }: { category: string | null }) {
  if (!category) return null;
  return (
    <span className={cn(BADGE_BASE, "bg-cyan-500/10 text-cyan-200 ring-cyan-400/25")}>
      {CATEGORY_LABEL[category] ?? category}
    </span>
  );
}

export function RadarSourceLinks({ sources, limit }: { sources: RadarSource[]; limit?: number }) {
  const visible = typeof limit === "number" ? sources.slice(0, limit) : sources;
  if (!visible.length) return null;
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-1">
      {visible.map((source) => (
        <a
          key={source.url}
          href={source.url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1 text-[11px] text-cyan-300/80 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
        >
          {source.name || "Fonte"}
          <ExternalLink size={11} aria-hidden="true" />
        </a>
      ))}
    </div>
  );
}
