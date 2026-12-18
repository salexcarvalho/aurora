import { HeartPulse } from "lucide-react";
import { cn } from "../../lib/cn";
import { shortDateTime } from "../../lib/auroraFormat";
import { useAuroraUptime } from "../../lib/useAurora";
import { HudCard } from "../hud/HudCard";
import type { AuroraUptimeStatus, AuroraUptimeTarget } from "../../types/aurora";

export const TLS_WARN_DAYS = 14;

const STATUS: Record<AuroraUptimeStatus, { label: string; dot: string }> = {
  up: { label: "No ar", dot: "bg-emerald-400" },
  down: { label: "Fora do ar", dot: "bg-rose-400" },
  unknown: { label: "Sem dados", dot: "bg-slate-500" },
};

function percent(value: number | null): string {
  return value === null ? "—" : `${value.toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%`;
}

function latency(value: number | null): string {
  return value === null ? "—" : `${Math.round(value)} ms`;
}

function tlsWarning(days: number | null): string | null {
  if (days === null || days >= TLS_WARN_DAYS) return null;
  if (days < 0) return "Certificado TLS expirado";
  return days === 1 ? "Certificado TLS expira em 1 dia" : `Certificado TLS expira em ${days} dias`;
}

function TargetRow({ target }: { target: AuroraUptimeTarget }) {
  const status = STATUS[target.status];
  const warning = tlsWarning(target.tls_days_left);
  return (
    <li
      data-status={target.status}
      className="rounded-md border border-slate-700/50 bg-slate-900/50 px-3 py-2"
    >
      <div className="flex items-center gap-2">
        <span aria-hidden="true" className={cn("size-2.5 shrink-0 rounded-full", status.dot)} />
        <span className="sr-only">{status.label}:</span>
        <span className="min-w-0 flex-1 truncate text-sm text-slate-100">{target.name}</span>
        <span className="text-[11px] tabular-nums text-slate-300" title="Disponibilidade em 24 h">
          {percent(target.uptime_24h)}
          <span className="sr-only"> em 24 horas</span>
        </span>
        <span className="text-[11px] tabular-nums text-slate-400" title="Latência mediana (p50)">
          {latency(target.p50_ms)}
          <span className="sr-only"> de latência mediana</span>
        </span>
      </div>
      {warning && (
        <p className="mt-1 pl-4 text-[11px] text-amber-300" data-testid="tls-warning">
          {warning}
        </p>
      )}
    </li>
  );
}

/** Cartão Saúde: disponibilidade dos alvos monitorados, TLS e incidentes abertos (L7). */
export function HealthCard({ className }: { className?: string }) {
  const uptime = useAuroraUptime();
  const data = uptime.data;
  const incidents = data?.open_incidents ?? [];

  return (
    <HudCard title="Saúde" icon={HeartPulse} className={className}>
      {uptime.isLoading && (
        <div className="space-y-2" aria-label="Carregando saúde">
          {[0, 1, 2].map((row) => (
            <div key={row} className="h-3 animate-pulse rounded bg-slate-800/80" />
          ))}
        </div>
      )}

      {uptime.isError && (
        <p
          role="alert"
          className="rounded-md border border-rose-400/20 bg-rose-500/10 px-3 py-2 text-xs text-rose-100"
        >
          Não foi possível carregar a saúde dos serviços.
          {uptime.error instanceof Error && uptime.error.message ? ` ${uptime.error.message}` : ""}
        </p>
      )}

      {data && (
        <div className="space-y-3">
          {incidents.length > 0 && (
            <ul aria-label="Incidentes abertos" className="space-y-1.5">
              {incidents.map((incident) => (
                <li
                  key={incident.target_id}
                  className="rounded-md border border-rose-400/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-100"
                >
                  <span className="font-semibold">Incidente aberto:</span> {incident.name} · desde{" "}
                  {shortDateTime(incident.started_at)}
                </li>
              ))}
            </ul>
          )}

          {data.targets.length === 0 ? (
            <p className="rounded-md border border-dashed border-slate-700 px-3 py-3 text-center text-xs text-slate-400">
              Nenhum serviço monitorado
            </p>
          ) : (
            <ul aria-label="Serviços monitorados" className="space-y-1.5">
              {data.targets.map((target) => (
                <TargetRow key={target.id} target={target} />
              ))}
            </ul>
          )}
        </div>
      )}
    </HudCard>
  );
}
