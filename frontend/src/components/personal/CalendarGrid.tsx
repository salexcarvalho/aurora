import type { CalendarEvent } from "../../types";
import { cn } from "../../lib/cn";
import { personalDotClass } from "../../lib/personalColors";

const WEEKDAYS = ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"];

export function localDateKey(date: Date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(
    date.getDate()
  ).padStart(2, "0")}`;
}

export function monthRange(month: Date) {
  const start = new Date(month.getFullYear(), month.getMonth(), 1);
  const end = new Date(month.getFullYear(), month.getMonth() + 1, 1);
  return { start: start.toISOString(), end: end.toISOString() };
}

function calendarDays(month: Date) {
  const first = new Date(month.getFullYear(), month.getMonth(), 1);
  const cursor = new Date(first);
  cursor.setDate(cursor.getDate() - first.getDay());
  return Array.from({ length: 42 }, (_, index) => {
    const date = new Date(cursor);
    date.setDate(cursor.getDate() + index);
    return date;
  });
}

interface CalendarGridProps {
  month: Date;
  selectedDate: Date;
  events: CalendarEvent[];
  onSelectDate: (date: Date) => void;
  compact?: boolean;
}

export function CalendarGrid({
  month,
  selectedDate,
  events,
  onSelectDate,
  compact = false,
}: CalendarGridProps) {
  const eventsByDay = new Map<string, CalendarEvent[]>();
  for (const event of events) {
    const key = localDateKey(new Date(event.starts_at));
    eventsByDay.set(key, [...(eventsByDay.get(key) ?? []), event]);
  }

  const todayKey = localDateKey(new Date());
  const selectedKey = localDateKey(selectedDate);

  return (
    <div>
      <div className="grid grid-cols-7 border-b border-slate-800 pb-2" aria-hidden="true">
        {WEEKDAYS.map((weekday) => (
          <div key={weekday} className="text-center text-xs font-medium text-slate-500">
            {compact ? weekday.slice(0, 1) : weekday}
          </div>
        ))}
      </div>
      <div className="mt-2 grid grid-cols-7 gap-1" role="grid" aria-label="Calendário mensal">
        {calendarDays(month).map((date) => {
          const key = localDateKey(date);
          const dayEvents = eventsByDay.get(key) ?? [];
          const outsideMonth = date.getMonth() !== month.getMonth();
          const selected = key === selectedKey;
          const today = key === todayKey;
          return (
            <button
              key={key}
              type="button"
              role="gridcell"
              aria-label={`${date.toLocaleDateString("pt-BR", {
                day: "numeric",
                month: "long",
              })}, ${dayEvents.length} evento${dayEvents.length === 1 ? "" : "s"}`}
              aria-selected={selected}
              onClick={() => onSelectDate(date)}
              className={cn(
                "group flex min-h-14 flex-col items-center justify-between rounded-lg border border-transparent px-1 py-2 text-sm text-slate-300 transition-colors duration-150 hover:border-cyan-400/30 hover:bg-cyan-500/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300",
                compact && "min-h-11 py-1.5 text-xs",
                outsideMonth && "text-slate-700",
                selected && "border-cyan-400/50 bg-cyan-500/10 text-cyan-100",
                today && !selected && "text-cyan-300"
              )}
            >
              <span
                className={cn("grid size-6 place-items-center rounded-full", today && "font-bold")}
              >
                {date.getDate()}
              </span>
              <span className="flex h-2 items-center justify-center gap-0.5">
                {dayEvents.slice(0, 3).map((event) => (
                  <span
                    key={event.id}
                    className={cn("size-1.5 rounded-full", personalDotClass(event.calendar_color))}
                  />
                ))}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
