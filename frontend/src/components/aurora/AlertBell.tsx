import { useCallback, useEffect, useId, useRef, useState, type RefObject } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import { auroraApi } from "../../lib/auroraApi";
import { latestAlertAt, unreadLabel } from "../../lib/alertNotify";
import { ALERTS_QUERY_KEY, useAuroraAlerts } from "../../lib/useAurora";
import { AlertPanel } from "./AlertPanel";
import { AlertToasts } from "./AlertToasts";
import { useAlertNotifications } from "./useAlertNotifications";

const BADGE_MAX = 99;

function useDismissOnOutside(
  open: boolean,
  container: RefObject<HTMLElement | null>,
  onClose: (restoreFocus: boolean) => void
) {
  useEffect(() => {
    if (!open) return;
    function onPointerDown(event: MouseEvent) {
      if (container.current && !container.current.contains(event.target as Node)) onClose(false);
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") onClose(true);
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open, container, onClose]);
}

/** Sino de alertas do cabeçalho: contador, aviso sonoro/toast e painel suspenso. */
export function AlertBell() {
  const [open, setOpen] = useState(false);
  const container = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panelId = useId();
  const queryClient = useQueryClient();
  const alerts = useAuroraAlerts();
  const items = alerts.data?.items;
  const unread = alerts.data?.unread_count ?? 0;
  const { toasts, dismiss } = useAlertNotifications(items);

  const markSeen = useMutation({
    mutationFn: (until: string) => auroraApi.markAlertsSeen(until),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ALERTS_QUERY_KEY }),
  });

  const close = useCallback((restoreFocus: boolean) => {
    setOpen(false);
    if (restoreFocus) trigger.current?.focus();
  }, []);
  useDismissOnOutside(open, container, close);

  function markAllSeen() {
    markSeen.mutate(latestAlertAt(items ?? []) ?? new Date().toISOString());
  }

  return (
    <div ref={container} className="relative">
      <button
        ref={trigger}
        type="button"
        aria-label={`Alertas, ${unreadLabel(unread)}`}
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={() => setOpen((value) => !value)}
        className="relative grid size-9 place-items-center rounded-lg border border-slate-800 text-slate-400 hover:bg-slate-900 hover:text-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
      >
        <Bell size={16} aria-hidden="true" />
        {unread > 0 && (
          <span
            data-testid="alert-badge"
            className="absolute -right-1.5 -top-1.5 grid min-w-4 place-items-center rounded-full bg-rose-500 px-1 text-[10px] font-semibold leading-4 text-white"
          >
            {unread > BADGE_MAX ? `${BADGE_MAX}+` : unread}
          </span>
        )}
      </button>

      {open && (
        <AlertPanel
          id={panelId}
          alerts={items ?? []}
          unreadCount={unread}
          loading={alerts.isLoading}
          error={alerts.error}
          marking={markSeen.isPending}
          markError={markSeen.isError}
          onMarkAllSeen={markAllSeen}
        />
      )}

      <AlertToasts toasts={toasts} onDismiss={dismiss} />
    </div>
  );
}
