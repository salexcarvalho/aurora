import type { ReactNode } from "react";
import { useVoiceControls } from "../../lib/voiceControls";

export interface AuroraStageProps {
  /** A esfera (botão) — preenche o quadrado reservado a ela. */
  orb: ReactNode;
  /** Wordmark em caixa alta (ex.: "AURORA"). */
  name: string;
  /** Linha de estado sob o wordmark (EM ESPERA, SINCRONIZANDO · 50%…). */
  status: ReactNode;
  /** Slot da resposta (≤4 linhas) ou da linha fina de progresso no boot. */
  reply?: ReactNode;
  /** Linha âmbar curta acima da pill. */
  notice?: ReactNode;
  /** A pill de controles (barra fixa no celular). */
  controls?: ReactNode;
}

/**
 * Composição única da tela "Falar com a Aurora" e do boot: esfera grande ao
 * centro, wordmark + estado, resposta e pill. Boot e tela principal usam o mesmo
 * componente — por isso a esfera não salta de lugar na transição.
 */
export function AuroraStage({
  orb,
  name,
  status,
  reply,
  notice,
  controls,
}: Readonly<AuroraStageProps>) {
  const { micMuted, voiceSilenced } = useVoiceControls();
  return (
    <div className="relative flex h-full w-full flex-col items-center overflow-hidden bg-[radial-gradient(ellipse_at_50%_45%,#0b1630_0%,#050914_60%,#02040a_100%)] pt-3 text-[#dbe7ff]">
      <div className="relative grid min-h-0 w-full flex-1 place-items-center [container-type:size]">
        <div className="aspect-square w-[min(80cqw,106cqh)] md:w-[min(100cqw,106cqh)]">{orb}</div>
      </div>

      <div className="mt-1 text-center">
        <p className="pl-[0.5em] text-sm font-light uppercase tracking-[0.5em] text-[#bfe9ff]">
          {name}
        </p>
        <div className="mt-2 text-[11px] uppercase tracking-[0.2em] text-[#6f86ad]">{status}</div>
        {(voiceSilenced || micMuted) && (
          <p
            data-testid="voice-controls-badge"
            className="mt-1 text-[10px] uppercase tracking-[0.2em] text-amber-300"
          >
            {[voiceSilenced && "Silêncio", micMuted && "Microfone mudo"].filter(Boolean).join(" · ")}
          </p>
        )}
      </div>

      <div className="mt-3 min-h-[7rem] w-full">{reply}</div>

      <div className="relative flex h-[9.5rem] w-full items-start justify-center md:h-[5.5rem] md:items-center">
        {notice && (
          <div className="absolute inset-x-0 bottom-full mb-1 flex justify-center px-4 md:bottom-[calc(100%-0.5rem)]">
            {notice}
          </div>
        )}
        {controls}
      </div>
    </div>
  );
}
