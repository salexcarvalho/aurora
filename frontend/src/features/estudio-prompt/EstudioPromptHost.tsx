import { useEffect, useRef, useState } from "react";
import { AnimatePresence } from "framer-motion";
import { EstudioPromptDialog, type StudioSeed } from "./EstudioPromptDialog";
import { useEstudioPrompt } from "./useEstudioPrompt";

export interface EstudioPromptHostProps {
  open: boolean;
  seed: StudioSeed;
  onClose: () => void;
}

/**
 * Fica sempre montado na tela inicial: o estado da sessão (e o SSE de uma
 * rodada em andamento) sobrevive a fechar e reabrir o painel.
 */
export function EstudioPromptHost({ open, seed, onClose }: Readonly<EstudioPromptHostProps>) {
  const controller = useEstudioPrompt({ open });
  const [intakeText, setIntakeText] = useState(seed.text);
  const latest = useRef({ running: controller.running, reset: controller.reset });

  useEffect(() => {
    latest.current = { running: controller.running, reset: controller.reset };
  });

  // Nova descrição vinda de voz/texto com a sessão parada: recomeça com ela.
  useEffect(() => {
    if (!seed.text) return;
    setIntakeText(seed.text);
    if (!latest.current.running) latest.current.reset();
  }, [seed.nonce, seed.text]);

  // Sessão iniciada: o texto da descrição já foi enviado.
  useEffect(() => {
    if (controller.sessionId) setIntakeText("");
  }, [controller.sessionId]);

  return (
    <AnimatePresence>
      {open && (
        <EstudioPromptDialog
          key="studio"
          controller={controller}
          seed={seed}
          intakeText={intakeText}
          onIntakeTextChange={setIntakeText}
          onClose={onClose}
        />
      )}
    </AnimatePresence>
  );
}
