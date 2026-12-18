import { AlertTriangle, Clock, Repeat, Video } from "lucide-react";
import type { AuroraAgendaConflict, AuroraAgendaEvent, AuroraFreeBlock } from "../../types/aurora";
import { cn } from "../../lib/cn";
import { clockTime, formatMinutes, isTentative, statusLabel } from "../../lib/auroraFormat";

const BADGE =
  "inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[10px] uppercase tracking-wider ring-1";

export function AgendaStat({
  label,
  value,
  tone = "default",
  className,
}: {
  label: string;
  value: string;
  tone?: "default" | "danger";
  className?: string;
}) {
  return (
    <div
      className={cn("rounded-md border border-slate-700/50 bg-slate-900/50 px-3 py-2", className)}
    >
      <p className="text-[10px] uppercase tracking-wider text-slate-500">{label}</p>
      <p
        className={cn(
          "mt-0.5 text-pretty text-sm font-semibold tabular-nums",
          tone === "danger" ? "text-rose-200" : "text-slate-100"
        )}
      >
        {value}
      </p>
    </div>
  );
}

/** Linha de evento: conflito (vermelho + badge) e Tentative (tracejado âmbar + badge). */
export function AgendaEventRow({ event }: { event: AuroraAgendaEvent }) {
  const tentative = isTentative(event.status);
  const label = statusLabel(event.status);
  return (
    <li
      data-conflict={event.conflict || undefined}
      data-tentative={tentative || undefined}
      className={cn(
        "rounded-md border px-3 py-2",
        event.conflict && "border-rose-400/50 bg-rose-500/10",
        !event.conflict && tentative && "border-dashed border-amber-400/50 bg-amber-500/5",
        !event.conflict && !tentative && "border-slate-700/50 bg-slate-900/50"
      )}
    >
      <div className="flex items-start gap-3">
        <span className="mt-0.5 flex shrink-0 items-center gap-1 font-mono text-[11px] tabular-nums text-cyan-300/90">
          <Clock size={11} aria-hidden="true" />
          {event.all_day ? "Dia todo" : `${clockTime(event.start)}–${clockTime(event.end)}`}
        </span>
        <div className="min-w-0 flex-1 space-y-1">
          <p className="text-pretty text-xs font-medium leading-relaxed text-slate-100">
            {event.title}
          </p>
          <div className="flex flex-wrap gap-1.5">
            {event.conflict && (
              <span className={cn(BADGE, "bg-rose-500/20 text-rose-100 ring-rose-400/40")}>
                <AlertTriangle size={10} aria-hidden="true" /> Conflito
              </span>
            )}
            {label && (
              <span
                className={cn(
                  BADGE,
                  tentative
                    ? "bg-amber-500/15 text-amber-100 ring-amber-400/40"
                    : "bg-slate-500/15 text-slate-300 ring-slate-500/30"
                )}
              >
                {label}
              </span>
            )}
            {event.teams && (
              <span className={cn(BADGE, "bg-sky-500/15 text-sky-200 ring-sky-400/30")}>
                <Video size={10} aria-hidden="true" /> Teams
              </span>
            )}
            {event.recurring && (
              <span className={cn(BADGE, "bg-slate-500/15 text-slate-300 ring-slate-500/30")}>
                <Repeat size={10} aria-hidden="true" /> Recorrente
              </span>
            )}
          </div>
          {event.organizer && (
            <p className="truncate text-[11px] text-slate-500">{event.organizer}</p>
          )}
        </div>
      </div>
    </li>
  );
}

export function AgendaFreeBlocks({ blocks }: { blocks: AuroraFreeBlock[] }) {
  if (!blocks.length) {
    return <p className="text-[11px] text-slate-500">Sem blocos livres neste dia.</p>;
  }
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label="Blocos livres">
      {blocks.map((block) => (
        <li
          key={`${block.start}-${block.end}`}
          className="rounded-md bg-emerald-500/10 px-2 py-1 text-[11px] tabular-nums text-emerald-100 ring-1 ring-emerald-400/25"
        >
          {clockTime(block.start)}–{clockTime(block.end)}{" "}
          <span className="text-emerald-300/70">({formatMinutes(block.minutes)})</span>
        </li>
      ))}
    </ul>
  );
}

export function AgendaConflictList({ conflicts }: { conflicts: AuroraAgendaConflict[] }) {
  if (!conflicts.length) return null;
  return (
    <ul className="space-y-1.5" aria-label="Conflitos de horário">
      {conflicts.map((conflict) => (
        <li
          key={`${conflict.a_id}-${conflict.b_id}`}
          className="flex items-start gap-2 rounded-md border border-rose-400/30 bg-rose-500/10 px-3 py-2 text-[11px] text-rose-100"
        >
          <AlertTriangle size={12} className="mt-0.5 shrink-0" aria-hidden="true" />
          <span className="min-w-0 text-pretty">
            <strong className="font-semibold">{conflict.a_title}</strong> × {conflict.b_title} ·
            sobreposição de {formatMinutes(conflict.overlap_minutes)}
          </span>
        </li>
      ))}
    </ul>
  );
}
