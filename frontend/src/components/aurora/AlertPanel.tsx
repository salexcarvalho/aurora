import { CheckCheck } from "lucide-react";
import { cn } from "../../lib/cn";
import { relativeTimeLabel } from "../../lib/alertNotify";
import type { AuroraAlert } from "../../types/aurora";
import { LEVEL_STYLE } from "./alertLevels";

const BODY_MAX_CHARS = 140;

function truncate(text: string): string {
  return text.length > BODY_MAX_CHARS ? `${text.slice(0, BODY_MAX_CHARS - 1).trimEnd()}…` : text;
}

function AlertRow({ alert }: { alert: AuroraAlert }) {
  const style = LEVEL_STYLE[alert.level];
  return (
    <li
      data-level={alert.level}
      data-unread={alert.seen ? "false" : "true"}
      className={cn(
        "flex gap-3 border-b border-slate-800/70 px-4 py-3 last:border-b-0",
        !alert.seen && "bg-cyan-500/5"
      )}
    >
      <span aria-hidden="true" className={cn("mt-1.5 size-2 shrink-0 rounded-full", style.dot)} />
      <div className="min-w-0 flex-1">
        <p className="flex items-baseline justify-between gap-2">
          <span
            className={cn(
              "truncate text-sm text-slate-100",
              alert.seen ? "font-normal" : "font-semibold"
            )}
          >
            {alert.title}
          </span>
          <time
            dateTime={alert.at}
            title={new Date(alert.at).toLocaleString("pt-BR")}
            className="shrink-0 text-[11px] text-slate-500"
          >
            {relativeTimeLabel(alert.at)}
          </time>
        </p>
        {alert.body && <p className="mt-0.5 text-xs text-slate-400">{truncate(alert.body)}</p>}
        <p className="mt-1 text-[11px] text-slate-500">
          <span className={style.text}>{style.label}</span>
          {alert.source ? ` · ${alert.source}` : ""}
          {alert.seen ? "" : " · não lido"}
        </p>
      </div>
    </li>
  );
}

interface AlertPanelProps {
  id: string;
  alerts: readonly AuroraAlert[];
  unreadCount: number;
  loading: boolean;
  error: Error | null;
  marking: boolean;
  markError: boolean;
  onMarkAllSeen: () => void;
}

export function AlertPanel({
  id,
  alerts,
  unreadCount,
  loading,
  error,
  marking,
  markError,
  onMarkAllSeen,
}: AlertPanelProps) {
  return (
    <div
      id={id}
      role="region"
      aria-label="Alertas da Aurora"
      className="absolute right-0 z-40 mt-2 w-96 max-w-[calc(100vw-2rem)] rounded-xl border border-slate-700 bg-slate-950 shadow-xl"
    >
      <div className="flex items-center justify-between gap-3 border-b border-slate-800 px-4 py-2.5">
        <h2 className="text-sm font-semibold text-slate-100">Alertas</h2>
        <button
          type="button"
          onClick={onMarkAllSeen}
          disabled={unreadCount === 0 || marking}
          className="inline-flex min-h-8 items-center gap-1.5 rounded-md px-2 text-xs text-cyan-200 hover:bg-cyan-500/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <CheckCheck size={14} aria-hidden="true" />
          Marcar tudo como visto
        </button>
      </div>

      {markError && (
        <p role="alert" className="px-4 py-2 text-xs text-rose-200">
          Não foi possível marcar como visto.
        </p>
      )}

      <div className="max-h-96 overflow-y-auto">
        {loading && <p className="px-4 py-6 text-center text-xs text-slate-500">Carregando…</p>}
        {!loading && error && (
          <p role="alert" className="px-4 py-6 text-center text-xs text-rose-200">
            Não foi possível carregar os alertas.
          </p>
        )}
        {!loading && !error && alerts.length === 0 && (
          <p className="px-4 py-6 text-center text-xs text-slate-500">Nenhum alerta.</p>
        )}
        {alerts.length > 0 && (
          <ul aria-label="Lista de alertas">
            {alerts.map((alert) => (
              <AlertRow key={alert.id} alert={alert} />
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
