import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";

// Painel HUD com vidro (glassmorphism), título e ícone. Ver docs/specs/09-hud-panel.md.
export function HudCard({
  title,
  icon: Icon,
  action,
  children,
  className = "",
}: {
  title: string;
  icon?: LucideIcon;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`rounded-lg border border-cyan-500/15 bg-slate-950/45 backdrop-blur-md shadow-[0_0_24px_-14px_rgba(34,211,238,0.65)] ${className}`}
    >
      <header className="flex items-center justify-between px-4 py-2.5 border-b border-cyan-500/10">
        <div className="flex items-center gap-2 text-cyan-300">
          {Icon && <Icon size={14} />}
          <span className="text-[11px] font-semibold tracking-[0.2em] uppercase">{title}</span>
        </div>
        {action}
      </header>
      <div className="p-4 bg-[linear-gradient(180deg,rgba(15,23,42,0.2),rgba(2,6,23,0.05))]">
        {children}
      </div>
    </section>
  );
}

// Barra de métrica (CPU/RAM/Disk) com trilho e preenchimento neon.
export function MetricBar({
  label,
  value,
  display,
  tone = "cyan",
}: {
  label: string;
  value: number; // 0–100
  display: string;
  tone?: "cyan" | "violet" | "emerald";
}) {
  const fill = {
    cyan: "from-cyan-400 to-sky-500",
    violet: "from-violet-400 to-fuchsia-500",
    emerald: "from-emerald-400 to-teal-500",
  }[tone];
  return (
    <div>
      <div className="flex justify-between text-[11px] text-slate-400 mb-1">
        <span>{label}</span>
        <span className="tabular-nums text-slate-300">{display}</span>
      </div>
      <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
        <div
          className={`h-full rounded-full bg-gradient-to-r ${fill}`}
          style={{ width: `${Math.min(100, Math.max(0, value))}%` }}
        />
      </div>
    </div>
  );
}
