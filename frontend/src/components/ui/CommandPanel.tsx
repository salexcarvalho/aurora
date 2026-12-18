import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { cn } from "../../lib/cn";

interface CommandPanelProps {
  title: string;
  eyebrow?: string;
  icon?: LucideIcon;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
  contentClassName?: string;
  updatedAt?: number;
}

export function CommandPanel({
  title,
  eyebrow,
  icon: Icon,
  action,
  children,
  className,
  contentClassName,
  updatedAt,
}: CommandPanelProps) {
  return (
    <section
      className={cn(
        "design-panel overflow-hidden rounded-2xl border border-slate-800 bg-slate-950/70 shadow-sm",
        className
      )}
    >
      <header className="design-panel-header flex min-h-16 items-center justify-between gap-4 border-b border-slate-800 px-5 py-3">
        <div className="min-w-0">
          {eyebrow && <p className="mb-1 text-xs font-medium text-cyan-300/70">{eyebrow}</p>}
          <h2 className="flex items-center gap-2 text-balance text-sm font-semibold text-slate-100">
            {Icon && <Icon size={16} className="shrink-0 text-cyan-300" />}
            <span className="truncate">{title}</span>
          </h2>
          {Boolean(updatedAt) && (
            <time
              className="mt-1 block text-[10px] text-slate-600"
              dateTime={new Date(updatedAt!).toISOString()}
            >
              Atualizado{" "}
              {new Date(updatedAt!).toLocaleTimeString("pt-BR", {
                hour: "2-digit",
                minute: "2-digit",
              })}
            </time>
          )}
        </div>
        {action && <div className="shrink-0">{action}</div>}
      </header>
      <div className={cn("design-panel-content p-5", contentClassName)}>{children}</div>
    </section>
  );
}

export function PanelSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="space-y-3" aria-label="Carregando conteúdo">
      {Array.from({ length: rows }, (_, index) => (
        <div
          key={index}
          className={cn(
            "h-4 animate-pulse rounded bg-slate-800",
            index % 2 === 0 ? "w-full" : "w-4/5"
          )}
        />
      ))}
    </div>
  );
}

export function PanelError({ message }: { message: string }) {
  return (
    <div
      role="alert"
      className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-100"
    >
      {message}
    </div>
  );
}

export function PanelEmpty({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="grid min-h-28 place-items-center rounded-xl border border-dashed border-slate-700 p-5 text-center">
      <div>
        <p className="text-pretty text-sm text-slate-400">{children}</p>
        {action && <div className="mt-3">{action}</div>}
      </div>
    </div>
  );
}
