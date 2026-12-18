import { ArrowDown, ArrowUp, RotateCcw, SlidersHorizontal, Star } from "lucide-react";
import type { CockpitCardDefinition, CockpitCardId } from "../../config/cockpitCards";
import { cn } from "../../lib/cn";

interface Props {
  cards: readonly CockpitCardDefinition[];
  order: CockpitCardId[];
  highlighted: CockpitCardId[];
  onMove: (id: CockpitCardId, offset: -1 | 1) => void;
  onHighlight: (id: CockpitCardId) => void;
  onReset: () => void;
}

export function CockpitCardPreferences({
  cards,
  order,
  highlighted,
  onMove,
  onHighlight,
  onReset,
}: Props) {
  const byId = Object.fromEntries(cards.map((card) => [card.id, card])) as Record<
    CockpitCardId,
    CockpitCardDefinition
  >;

  return (
    <details className="relative">
      <summary className="flex min-h-10 cursor-pointer list-none items-center gap-2 rounded-lg border border-slate-700 px-3 text-sm text-slate-300 hover:border-slate-600 hover:text-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300">
        <SlidersHorizontal size={15} /> Organizar cards
      </summary>
      <div className="absolute right-0 z-20 mt-2 w-80 max-w-[calc(100vw-2rem)] rounded-xl border border-slate-700 bg-slate-950 p-3 shadow-xl">
        <div className="mb-3 flex items-start justify-between gap-3">
          <div>
            <p className="text-sm font-semibold text-slate-100">Cards do Cockpit</p>
            <p className="mt-1 text-pretty text-xs text-slate-500">
              Selecione um card secundário para trocar o quarto destaque.
            </p>
          </div>
          <button
            type="button"
            onClick={onReset}
            aria-label="Restaurar organização padrão"
            className="grid size-9 place-items-center rounded-lg text-slate-500 hover:bg-slate-900 hover:text-slate-200"
          >
            <RotateCcw size={15} />
          </button>
        </div>
        <ol className="space-y-1">
          {order.map((id, index) => {
            const card = byId[id];
            const isHighlighted = highlighted.includes(id);
            return (
              <li
                key={id}
                className="flex min-h-11 items-center gap-2 rounded-lg border border-slate-800 px-2"
              >
                <button
                  type="button"
                  onClick={() => onHighlight(id)}
                  disabled={isHighlighted}
                  aria-label={
                    isHighlighted ? `${card.title} está em destaque` : `Destacar ${card.title}`
                  }
                  className={cn(
                    "grid size-8 place-items-center rounded-md text-slate-600 hover:bg-slate-900 hover:text-cyan-300 disabled:cursor-default",
                    isHighlighted && "text-cyan-300"
                  )}
                >
                  <Star size={14} fill={isHighlighted ? "currentColor" : "none"} />
                </button>
                <span className="min-w-0 flex-1 truncate text-sm text-slate-300">{card.title}</span>
                <button
                  type="button"
                  onClick={() => onMove(id, -1)}
                  disabled={index === 0}
                  aria-label={`Mover ${card.title} para cima`}
                  className="grid size-8 place-items-center rounded-md text-slate-500 hover:bg-slate-900 hover:text-slate-200 disabled:opacity-30"
                >
                  <ArrowUp size={14} />
                </button>
                <button
                  type="button"
                  onClick={() => onMove(id, 1)}
                  disabled={index === order.length - 1}
                  aria-label={`Mover ${card.title} para baixo`}
                  className="grid size-8 place-items-center rounded-md text-slate-500 hover:bg-slate-900 hover:text-slate-200 disabled:opacity-30"
                >
                  <ArrowDown size={14} />
                </button>
              </li>
            );
          })}
        </ol>
      </div>
    </details>
  );
}
