import { useCallback, useEffect, useRef, useState } from "react";
import { highestLevel, pickNewAlerts, shouldNotify } from "../../lib/alertNotify";
import { playAlertSound, primeAlertSound } from "../../lib/alertSound";
import type { AuroraAlert } from "../../types/aurora";

const MAX_TOASTS = 3;

export interface AlertToast {
  id: string;
  level: AuroraAlert["level"];
  title: string;
  body: string;
}

/**
 * Som + toast para alertas importantes/urgentes que chegam entre dois pollings.
 * O primeiro carregamento só grava a linha de base (não notifica).
 */
export function useAlertNotifications(
  items: readonly AuroraAlert[] | undefined,
  now = () => new Date()
) {
  const knownIds = useRef<Set<string> | null>(null);
  const [toasts, setToasts] = useState<AlertToast[]>([]);
  const clock = useRef(now);
  clock.current = now;

  useEffect(() => primeAlertSound(), []);

  useEffect(() => {
    if (!items) return;
    const baseline = knownIds.current;
    knownIds.current = new Set([...(baseline ?? []), ...items.map((item) => item.id)]);
    if (baseline === null) return;

    const date = clock.current();
    const notify = pickNewAlerts(baseline, items).filter((item) => shouldNotify(item.level, date));
    const level = highestLevel(notify);
    if (level === null) return;

    void playAlertSound(level);
    const fresh = notify.map(({ id, level: itemLevel, title, body }) => ({
      id,
      level: itemLevel,
      title,
      body,
    }));
    setToasts((current) => [...current, ...fresh].slice(-MAX_TOASTS));
  }, [items]);

  const dismiss = useCallback((id: string) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
  }, []);

  return { toasts, dismiss };
}
