import { ExternalLink, ShieldAlert } from "lucide-react";
import type { AuroraAlertColor, AuroraWeatherAlert } from "../../types/aurora";
import { cn } from "../../lib/cn";
import { ALERT_COLOR_LABEL, safeUrl, shortDateTime, weatherIcon } from "../../lib/auroraFormat";

const COLOR_STYLE: Record<AuroraAlertColor, { box: string; badge: string }> = {
  yellow: {
    box: "border-yellow-400/40 bg-yellow-500/10",
    badge: "bg-yellow-500/20 text-yellow-100 ring-yellow-400/40",
  },
  orange: {
    box: "border-orange-400/45 bg-orange-500/10",
    badge: "bg-orange-500/20 text-orange-100 ring-orange-400/40",
  },
  red: {
    box: "border-rose-400/50 bg-rose-500/10",
    badge: "bg-rose-500/20 text-rose-100 ring-rose-400/40",
  },
  gray: {
    box: "border-slate-600/50 bg-slate-800/40",
    badge: "bg-slate-500/20 text-slate-200 ring-slate-500/40",
  },
};

const BADGE =
  "inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[10px] uppercase tracking-wider ring-1";

export function WeatherIcon({
  code,
  size = 16,
  className,
}: {
  code: number;
  size?: number;
  className?: string;
}) {
  const Icon = weatherIcon(code);
  return <Icon size={size} aria-hidden="true" className={className} />;
}

export function AlertSourceBadge({ source }: { source: AuroraWeatherAlert["source"] }) {
  return (
    <span className={cn(BADGE, "bg-cyan-500/10 text-cyan-200 ring-cyan-400/25")}>
      {source === "inmet" ? "INMET" : "IDAP"}
    </span>
  );
}

/** Alerta meteorológico: a cor sempre vem acompanhada do texto (badge de nível + severidade). */
export function WeatherAlertItem({
  alert,
  detailed = false,
}: {
  alert: AuroraWeatherAlert;
  detailed?: boolean;
}) {
  const style = COLOR_STYLE[alert.color] ?? COLOR_STYLE.gray;
  const link = safeUrl(alert.url);
  const validity = [shortDateTime(alert.starts_at), shortDateTime(alert.ends_at)]
    .filter(Boolean)
    .join(" → ");
  return (
    <li data-color={alert.color} className={cn("rounded-md border px-3 py-2", style.box)}>
      <div className="flex flex-wrap items-center gap-1.5">
        <ShieldAlert size={12} aria-hidden="true" className="shrink-0 text-slate-200" />
        <span className="text-pretty text-xs font-medium text-slate-100">{alert.event}</span>
        <span className={cn(BADGE, style.badge)}>
          Nível {ALERT_COLOR_LABEL[alert.color] ?? alert.color}
        </span>
        <AlertSourceBadge source={alert.source} />
      </div>
      <p className="mt-1 text-[11px] text-slate-300">
        Severidade: {alert.severity}
        {validity && <span className="text-slate-400"> · {validity}</span>}
      </p>
      {alert.area && <p className="text-[11px] text-slate-400">{alert.area}</p>}
      {detailed && alert.description && (
        <p className="mt-2 text-pretty text-xs leading-5 text-slate-300">{alert.description}</p>
      )}
      {detailed && alert.instruction && (
        <p className="mt-2 text-pretty text-xs leading-5 text-slate-200">
          <span className="font-semibold text-slate-100">Instruções: </span>
          {alert.instruction}
        </p>
      )}
      {detailed && link && (
        <a
          href={link}
          target="_blank"
          rel="noopener noreferrer"
          className="mt-2 inline-flex items-center gap-1 text-[11px] text-cyan-300 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
        >
          Ver alerta na fonte <ExternalLink size={11} aria-hidden="true" />
        </a>
      )}
    </li>
  );
}
