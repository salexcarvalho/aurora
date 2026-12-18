import { useEffect, useRef, type ReactNode } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { X } from "lucide-react";

export interface HudDrawerProps {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
}

/** Drawer à direita, fechado por padrão. Esc e o botão Fechar o dispensam. */
export function HudDrawer({ open, title, onClose, children }: Readonly<HudDrawerProps>) {
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    closeRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  return (
    <AnimatePresence>
      {open && (
        <motion.aside
          key={title}
          role="dialog"
          aria-label={title}
          initial={{ x: 40, opacity: 0 }}
          animate={{ x: 0, opacity: 1 }}
          exit={{ x: 40, opacity: 0 }}
          transition={{ duration: 0.25, ease: "easeOut" }}
          className="absolute inset-y-0 right-0 z-40 flex w-[min(24rem,100vw)] flex-col border-l border-[#16294a] bg-[#060d1e]/95 text-[#dbe7ff] shadow-2xl backdrop-blur-xl"
        >
          <header className="flex items-center justify-between border-b border-[#16294a] px-4 py-3">
            <h2 className="text-[11px] font-medium uppercase tracking-[0.28em] text-[#9fb3d6]">
              {title}
            </h2>
            <button
              ref={closeRef}
              type="button"
              onClick={onClose}
              aria-label={`Fechar ${title.toLowerCase()}`}
              className="grid size-9 place-items-center rounded-full text-[#9fb3d6] transition hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80"
            >
              <X size={16} aria-hidden="true" />
            </button>
          </header>
          <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
        </motion.aside>
      )}
    </AnimatePresence>
  );
}
