import { motion, useReducedMotion } from "framer-motion";
import { ANIMATED_STATES, STATUS_META } from "../statusMeta";
import type { AgentState } from "../types";

type Props = { label: string; status: AgentState };

/** Avatar geométrico em SVG próprio; anima apenas quando há trabalho e o usuário permite movimento. */
export function SquadAvatar({ label, status }: Readonly<Props>) {
  const reduceMotion = useReducedMotion();
  const animate = ANIMATED_STATES.includes(status) && !reduceMotion;
  const ring = STATUS_META[status].ring;

  return (
    <svg viewBox="0 0 40 40" className="h-10 w-10 shrink-0" aria-hidden="true" focusable="false">
      <circle cx="20" cy="20" r="18" className="fill-aurora-navy-soft" />
      <motion.circle
        data-testid="avatar-ring"
        data-animated={animate}
        cx="20"
        cy="20"
        r="17"
        fill="none"
        strokeWidth="2"
        stroke={ring}
        strokeDasharray="6 4"
        style={{ originX: "50%", originY: "50%" }}
        animate={animate ? { rotate: 360 } : { rotate: 0 }}
        transition={animate ? { repeat: Infinity, duration: 6, ease: "linear" } : { duration: 0 }}
      />
      <text
        x="20"
        y="24"
        textAnchor="middle"
        className="fill-aurora-ivory text-[11px] font-semibold"
      >
        {label}
      </text>
    </svg>
  );
}
