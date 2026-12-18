import { motion } from "framer-motion";
import type { HudEntry } from "./hudFeed";
import { PlanNotice, ToolChips } from "./AuroraToolChips";
import { PlanApprovalCard, type PlanApprovalCardProps } from "./PlanApprovalCard";

export interface AuroraReplyProps {
  /** Última resposta da Aurora; null = nada a mostrar. */
  entry: HudEntry | null;
  /** Aguardando uma nova resposta: a anterior fica esmaecida. */
  stale?: boolean;
  /** Fala parcial / texto em curso: ocupa o lugar da resposta enquanto existir. */
  transcript?: string;
  speakerName?: string;
  /** "Ajustar" no cartão do plano: pré-preenche a caixa de texto. */
  onAdjustPlan?: PlanApprovalCardProps["onAdjust"];
  onPlanDecided?: PlanApprovalCardProps["onDecided"];
}

const TEXT = "line-clamp-4 whitespace-pre-line text-[15px] font-light leading-6";

/**
 * Última resposta da Aurora sob o rótulo de estado: até 4 linhas, fade-in,
 * ~640 px, com chips pequenos das ferramentas usadas. O histórico completo
 * fica no drawer.
 */
export function AuroraReply({
  entry,
  stale = false,
  transcript = "",
  speakerName = "Aurora",
  onAdjustPlan,
  onPlanDecided,
}: Readonly<AuroraReplyProps>) {
  return (
    <section
      aria-label={`Última resposta da ${speakerName}`}
      aria-live="polite"
      className="mx-auto flex w-full max-w-[640px] flex-col items-center px-4 text-center"
    >
      {transcript ? (
        <p data-testid="aurora-transcript" className={`${TEXT} italic text-[#7f93b8]`}>
          {transcript}
        </p>
      ) : (
        entry && (
          <motion.div
            key={entry.id}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: stale ? 0.45 : 1, y: 0 }}
            transition={{ duration: 0.45, ease: "easeOut" }}
            className="flex flex-col items-center gap-2"
          >
            <p data-testid="aurora-reply-text" className={`${TEXT} text-[#cfe4ff]`}>
              {entry.text}
            </p>
            {entry.url && (
              <a
                href={entry.url}
                target="_blank"
                rel="noopener noreferrer"
                className="text-xs text-cyan-300 underline-offset-2 hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-cyan-300"
              >
                Abrir link
              </a>
            )}
            {entry.toolCalls && <ToolChips calls={entry.toolCalls} className="justify-center" />}
            {entry.plan && onAdjustPlan ? (
              <PlanApprovalCard
                plan={entry.plan}
                onAdjust={onAdjustPlan}
                onDecided={onPlanDecided}
              />
            ) : (
              entry.planId && <PlanNotice planId={entry.planId} />
            )}
          </motion.div>
        )
      )}
    </section>
  );
}
