import { Moon, Zap } from "lucide-react";
import { Link } from "react-router-dom";
import { clockTime, safeUrl } from "../../lib/auroraFormat";
import { useAuroraNow } from "../../lib/useAurora";
import type { AuroraNowItem, AuroraNowSeverity } from "../../types/aurora";
import { HudCard } from "../hud/HudCard";

const BODY_MAX_CHARS = 140;

const SEVERITY_STYLE: Record<AuroraNowSeverity, { label: string; dot: string; text: string }> = {
  info: { label: "Info", dot: "bg-sky-400", text: "text-sky-300" },
  warning: { label: "Atenção", dot: "bg-amber-400", text: "text-amber-300" },
  critical: { label: "Crítico", dot: "bg-rose-400", text: "text-rose-300" },
};

const LINK_CLASS = "text-cyan-300 underline-offset-2 hover:underline focus-visible:underline";

/** Corta o texto no limite, sem deixar espaço pendurado antes das reticências. */
export function truncateBody(value: string, max = BODY_MAX_CHARS): string {
  const text = value.trim();
  return text.length <= max ? text : `${text.slice(0, max).trimEnd()}…`;
}

function isInternalPath(value: string): boolean {
  return value.startsWith("/") && !value.startsWith("//");
}

function ActionLink({ url, title }: { url: string; title: string }) {
  const label = `Abrir: ${title}`;
  if (isInternalPath(url)) {
    return (
      <Link to={url} aria-label={label} className={LINK_CLASS}>
        Abrir
      </Link>
    );
  }
  const href = safeUrl(url);
  if (!href) return null;
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={label}
      className={LINK_CLASS}
    >
      Abrir
    </a>
  );
}

function NowItem({ item }: { item: AuroraNowItem }) {
  const style = SEVERITY_STYLE[item.severity] ?? SEVERITY_STYLE.info;
  return (
    <li className="flex gap-3 rounded-md border border-slate-700/50 bg-slate-900/50 px-3 py-2">
      <span
        role="img"
        aria-label={`Severidade: ${style.label}`}
        className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${style.dot}`}
      />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-slate-100">{item.title}</p>
        {item.body && (
          <p className="mt-0.5 text-pretty text-xs text-slate-400">{truncateBody(item.body)}</p>
        )}
        <p className="mt-1 flex flex-wrap items-center gap-x-2 text-[11px] text-slate-500">
          <span className={`font-semibold ${style.text}`}>{style.label}</span>
          <time dateTime={item.at} className="tabular-nums">
            {clockTime(item.at)}
          </time>
          <span>{item.source}</span>
          {item.action_url && <ActionLink url={item.action_url} title={item.title} />}
        </p>
      </div>
    </li>
  );
}

function QuietBadge() {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-slate-600/60 bg-slate-800/60 px-2 py-0.5 text-[10px] text-slate-300">
      <Moon size={11} aria-hidden="true" />
      Silêncio 22h–7h
    </span>
  );
}

/** Cartão "Agora": o que pede sua atenção neste momento (GET /aurora/now, a cada 60 s). */
export function AgoraCard({ className }: { className?: string }) {
  const now = useAuroraNow();

  return (
    <HudCard
      title="Agora"
      icon={Zap}
      className={className}
      action={now.data?.quiet_hours ? <QuietBadge /> : undefined}
    >
      {now.isLoading && (
        <div className="space-y-2" aria-label="Carregando agora">
          {[0, 1, 2].map((row) => (
            <div key={row} className="h-3 animate-pulse rounded bg-slate-800/80" />
          ))}
        </div>
      )}

      {now.isError && (
        <p role="alert" className="text-xs text-slate-500">
          Não foi possível carregar o Agora.
        </p>
      )}

      {now.data &&
        (now.data.items.length === 0 ? (
          <p className="text-sm text-slate-400">Nada pedindo sua decisão agora.</p>
        ) : (
          <ul aria-label="Itens pedindo atenção agora" className="space-y-2">
            {now.data.items.slice(0, 5).map((item) => (
              <NowItem key={item.id} item={item} />
            ))}
          </ul>
        ))}
    </HudCard>
  );
}
