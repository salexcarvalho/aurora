import { motion } from "framer-motion";
import { PenLine, X } from "lucide-react";
import type { StudioInputMode } from "../../types/estudio";
import type { EstudioPromptController } from "./useEstudioPrompt";
import { StudioIntake } from "./StudioIntake";
import { StudioProgressPanel } from "./StudioProgressPanel";
import { StudioResult } from "./StudioResult";
import { useDialogFocus } from "./useDialogFocus";
import { ALERT_BOX, BTN_GHOST } from "./studioUi";

export interface StudioSeed {
  text: string;
  mode: StudioInputMode;
  nonce: number;
}

export interface EstudioPromptDialogProps {
  controller: EstudioPromptController;
  seed: StudioSeed;
  intakeText: string;
  onIntakeTextChange: (text: string) => void;
  onClose: () => void;
}

function ConnectionBanner({ controller }: Readonly<{ controller: EstudioPromptController }>) {
  if (controller.connection !== "lost") return null;
  return (
    <div role="alert" className={`${ALERT_BOX} flex flex-wrap items-center gap-3`}>
      <span>Perdi a conexão com o progresso da squad.</span>
      <button type="button" onClick={controller.reconnect} className={BTN_GHOST}>
        Reconectar
      </button>
    </div>
  );
}

function SessionBody({ controller }: Readonly<{ controller: EstudioPromptController }>) {
  const { latest, view, running } = controller;
  const showProgress = latest !== null && (latest.status !== "completed" || view === null);
  return (
    <div className="space-y-6">
      <ConnectionBanner controller={controller} />
      {latest === null && (
        <p role="status" className="text-sm text-[#9fb3d6]">
          Recuperando a sessão...
        </p>
      )}
      {showProgress && latest && (
        <StudioProgressPanel
          round={latest}
          busy={controller.busy}
          onCancel={() => controller.cancelRound(latest.roundId)}
          onRetry={controller.retry}
        />
      )}
      {view && !running && <StudioResult controller={controller} view={view} />}
    </div>
  );
}

/** Janela do Estúdio de Prompt sobre a tela inicial (modal, foco preso, Esc fecha). */
export function EstudioPromptDialog({
  controller,
  seed,
  intakeText,
  onIntakeTextChange,
  onClose,
}: Readonly<EstudioPromptDialogProps>) {
  const dialog = useDialogFocus(onClose);
  const inSession = controller.sessionId !== null;
  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.2 }}
      className="absolute inset-0 z-50 flex items-center justify-center bg-black/60 p-3 backdrop-blur-sm"
    >
      <div
        ref={dialog.ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby="studio-title"
        tabIndex={-1}
        onKeyDown={dialog.onKeyDown}
        className="flex max-h-full w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-[#16294a] bg-[#060d1e]/95 text-[#dbe7ff] shadow-2xl"
      >
        <header className="flex items-center justify-between gap-3 border-b border-[#16294a] px-5 py-3">
          <h2
            id="studio-title"
            className="flex items-center gap-2 text-[11px] font-medium uppercase tracking-[0.28em] text-[#9fb3d6]"
          >
            <PenLine size={14} aria-hidden="true" />
            Estúdio de Prompt
          </h2>
          <div className="flex items-center gap-2">
            {inSession && (
              <button
                type="button"
                onClick={controller.reset}
                disabled={controller.running}
                className={BTN_GHOST}
              >
                Nova sessão
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Fechar estúdio de prompt"
              className="grid size-9 place-items-center rounded-full text-[#9fb3d6] transition hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80"
            >
              <X size={16} aria-hidden="true" />
            </button>
          </div>
        </header>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {controller.notice && (
            <div role="alert" className={`${ALERT_BOX} flex items-start justify-between gap-3`}>
              <span>{controller.notice}</span>
              <button type="button" onClick={controller.dismissNotice} className={BTN_GHOST}>
                Dispensar
              </button>
            </div>
          )}
          {inSession ? (
            <SessionBody controller={controller} />
          ) : (
            <StudioIntake
              text={intakeText}
              onTextChange={onIntakeTextChange}
              mode={seed.mode}
              busy={controller.creating}
              onStart={controller.start}
            />
          )}
        </div>
      </div>
    </motion.div>
  );
}
