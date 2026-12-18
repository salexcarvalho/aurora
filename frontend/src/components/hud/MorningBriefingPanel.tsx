import { HudDrawer } from "./HudDrawer";
import { MorningBriefingContent, briefingTitle } from "../cockpit/MorningBriefingCard";
import type { MorningPanelState } from "../../lib/useMorningRoutine";

export interface MorningBriefingPanelProps {
  state: MorningPanelState;
  onClose: () => void;
}

/** Drawer do HUD com o cartão do Bom dia, aberto pela rotina "Aurora, bom dia". */
export function MorningBriefingPanel({ state, onClose }: Readonly<MorningBriefingPanelProps>) {
  const title = state.status === "ready" ? briefingTitle(state.briefing) : "Bom dia";
  return (
    <HudDrawer open={state.status !== "closed"} title={title} onClose={onClose}>
      <div className="p-4">
        {state.status === "loading" && (
          <div className="space-y-2" role="status" aria-label="Montando o resumo">
            {[0, 1, 2].map((row) => (
              <div key={row} className="h-3 animate-pulse rounded bg-slate-800/80" />
            ))}
          </div>
        )}
        {state.status === "error" && (
          <p
            role="alert"
            className="rounded-md border border-rose-400/20 bg-rose-500/10 px-3 py-2 text-xs text-rose-100"
          >
            Não foi possível montar o resumo. {state.message}
          </p>
        )}
        {state.status === "ready" && <MorningBriefingContent briefing={state.briefing} compact />}
      </div>
    </HudDrawer>
  );
}
