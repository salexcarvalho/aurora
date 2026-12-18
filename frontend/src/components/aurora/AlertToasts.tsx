import { useEffect } from "react";
import { X } from "lucide-react";
import { cn } from "../../lib/cn";
import { LEVEL_STYLE } from "./alertLevels";
import type { AlertToast } from "./useAlertNotifications";

const TOAST_MS = 8_000;

function Toast({ toast, onDismiss }: { toast: AlertToast; onDismiss: (id: string) => void }) {
  useEffect(() => {
    const timer = setTimeout(() => onDismiss(toast.id), TOAST_MS);
    return () => clearTimeout(timer);
  }, [onDismiss, toast.id]);

  const style = LEVEL_STYLE[toast.level];
  return (
    <div
      data-level={toast.level}
      className={cn(
        "pointer-events-auto flex items-start gap-3 rounded-lg border bg-slate-950 p-3 shadow-xl",
        style.border
      )}
    >
      <span aria-hidden="true" className={cn("mt-1.5 size-2 shrink-0 rounded-full", style.dot)} />
      <div className="min-w-0 flex-1">
        <p className="text-xs font-semibold text-slate-100">
          <span className={style.text}>{style.label}</span> · {toast.title}
        </p>
        {toast.body && <p className="mt-0.5 line-clamp-2 text-xs text-slate-400">{toast.body}</p>}
      </div>
      <button
        type="button"
        aria-label="Dispensar aviso"
        onClick={() => onDismiss(toast.id)}
        className="grid size-6 shrink-0 place-items-center rounded text-slate-500 hover:text-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
      >
        <X size={14} />
      </button>
    </div>
  );
}

/** Região viva sempre montada: leitores de tela anunciam os avisos que entram nela. */
export function AlertToasts({
  toasts,
  onDismiss,
}: {
  toasts: AlertToast[];
  onDismiss: (id: string) => void;
}) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="pointer-events-none fixed right-4 top-[calc(env(safe-area-inset-top)+4.5rem)] z-50 flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2"
    >
      {toasts.map((toast) => (
        <Toast key={toast.id} toast={toast} onDismiss={onDismiss} />
      ))}
    </div>
  );
}
