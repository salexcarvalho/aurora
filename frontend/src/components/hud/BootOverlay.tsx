import { useEffect, useRef, useState } from "react";
import { motion } from "framer-motion";
import { BRAND } from "../../config/brand";
import { AuroraOrb } from "../aurora/AuroraOrb";
import { useServiceChecks } from "../../lib/useServiceChecks";
import { AuroraStage } from "./AuroraStage";
import { HudNotice } from "./HudNotice";

const BOOT_STEPS = 4;
const STEP_MS = 450;

/**
 * Overlay de inicialização: cobre o gesto do usuário (exigido pelo navegador
 * para microfone/áudio) e arma a voz por padrão. Mesma composição da tela
 * principal: esfera em "thinking" enquanto sincroniza, depois o convite para
 * tocar na esfera ou apertar Espaço. Ver docs/specs/08 + 09.
 */
export function BootOverlay({ onActivate }: Readonly<{ onActivate: () => void }>) {
  const [step, setStep] = useState(0);
  const activatedRef = useRef(false);
  const checks = useServiceChecks();

  useEffect(() => {
    if (step >= BOOT_STEPS) return;
    const id = setTimeout(() => setStep((s) => s + 1), STEP_MS);
    return () => clearTimeout(id);
  }, [step]);

  const ready = step >= BOOT_STEPS;
  const progress = Math.min(100, Math.round((step / BOOT_STEPS) * 100));

  useEffect(() => {
    if (!ready) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const isEditing =
        target?.tagName === "INPUT" || target?.tagName === "TEXTAREA" || target?.isContentEditable;
      if (event.code !== "Space" || event.repeat || isEditing || activatedRef.current) return;
      event.preventDefault();
      activatedRef.current = true;
      onActivate();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onActivate, ready]);

  const activateLabel = `Ativar ${BRAND.orchestratorName}`;

  return (
    <motion.div
      initial={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.5 }}
      className="absolute inset-0 z-[35] bg-[#02040a] text-slate-100"
    >
      <AuroraStage
        orb={
          <button
            type="button"
            disabled={!ready}
            onClick={() => {
              if (activatedRef.current) return;
              activatedRef.current = true;
              onActivate();
            }}
            title={activateLabel}
            aria-label={activateLabel}
            className="block w-full rounded-full outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80 disabled:cursor-wait"
          >
            <AuroraOrb state={ready ? "idle" : "thinking"} />
          </button>
        }
        name={BRAND.orchestratorName.toUpperCase()}
        status={
          ready ? (
            <span className="motion-safe:animate-pulse">Toque na esfera ou espaço</span>
          ) : (
            <span>Sincronizando · {progress}%</span>
          )
        }
        reply={
          <div
            role="progressbar"
            aria-label="Inicialização"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={progress}
            className="mx-auto h-px w-40 overflow-hidden bg-[#16294a]"
          >
            <motion.div
              className="h-full bg-cyan-300/70"
              animate={{ width: `${progress}%` }}
              transition={{ duration: 0.35 }}
            />
          </div>
        }
        notice={
          checks.coreOk === false ? (
            <HudNotice notice={{ text: "Núcleo offline: o backend não respondeu." }} />
          ) : null
        }
      />
    </motion.div>
  );
}
