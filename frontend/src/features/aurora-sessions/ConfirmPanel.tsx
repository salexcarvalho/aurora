import { useEffect, useId, useRef, type KeyboardEvent, type ReactNode } from "react";
import { BUTTON } from "./ui";

interface ConfirmPanelProps {
  title: string;
  confirmLabel: string;
  pending: boolean;
  confirmDisabled?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  children: ReactNode;
}

/** Confirmação explícita inline: recebe o foco ao abrir e fecha com Esc ou "Cancelar". */
export function ConfirmPanel({
  title,
  confirmLabel,
  pending,
  confirmDisabled = false,
  onConfirm,
  onCancel,
  children,
}: ConfirmPanelProps) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();

  useEffect(() => {
    ref.current?.focus();
  }, []);

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === "Escape") onCancel();
  };

  return (
    <div
      ref={ref}
      tabIndex={-1}
      role="group"
      aria-labelledby={titleId}
      onKeyDown={onKeyDown}
      className="space-y-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-cyan-400"
    >
      <p id={titleId} className="font-semibold">
        {title}
      </p>
      {children}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className={BUTTON}
          disabled={pending || confirmDisabled}
          onClick={onConfirm}
        >
          {confirmLabel}
        </button>
        <button type="button" className={BUTTON} disabled={pending} onClick={onCancel}>
          Cancelar
        </button>
      </div>
    </div>
  );
}
