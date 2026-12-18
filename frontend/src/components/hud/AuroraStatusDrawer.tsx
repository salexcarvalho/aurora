import type { ReactNode } from "react";
import { Camera, Hand } from "lucide-react";
import { BRAND } from "../../config/brand";
import { useServiceChecks } from "../../lib/useServiceChecks";
import { HudDrawer } from "./HudDrawer";

const { statusLabels } = BRAND;

export interface StatusVoiceInfo {
  recognitionEngine: string;
  ttsProvider: string | null;
  ttsVoice: string | null;
  ttsLanguage: string;
  ttsLatencyMs: number | null;
  ttsFallbackReason: string | null;
}

export interface AuroraStatusDrawerProps {
  open: boolean;
  onClose: () => void;
  voice: StatusVoiceInfo;
  clapStatus: string;
  clapEnabled: boolean;
  onToggleClap: () => void;
  onReadScreen: () => void;
  commands: number;
  /** Conteúdo extra (ex.: diagnóstico da interação). */
  children?: ReactNode;
}

const CLAP_LABEL: Record<string, string> = {
  armed: "2 palmas armadas",
  requesting: "armando",
  triggered: "detectado",
  suspended: "pausado",
  denied: "negado",
  unsupported: "indisponível",
  error: "indisponível",
};

function Row({
  label,
  value,
  tone = "",
}: Readonly<{ label: string; value: string; tone?: string }>) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-[#122240] py-2 text-[13px]">
      <dt className="text-[#7f93b8]">{label}</dt>
      <dd className={`text-right ${tone || "text-[#dbe7ff]"}`}>{value}</dd>
    </div>
  );
}

function checkTone(value: string) {
  if (value === "offline" || value === "indisponível") return "text-amber-200";
  if (value === "verificando") return "text-[#6f86ad]";
  return "text-emerald-300";
}

const ACTION_BUTTON =
  "flex w-full items-center gap-2 rounded-lg border border-[#1d3355] px-3 py-2 text-left text-[13px] text-[#9fb3d6] transition hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80";

/** Status técnico fora da tela principal: núcleo, STT, TTS, microfone e segurança. */
export function AuroraStatusDrawer({
  open,
  onClose,
  voice,
  clapStatus,
  clapEnabled,
  onToggleClap,
  onReadScreen,
  commands,
  children,
}: Readonly<AuroraStatusDrawerProps>) {
  return (
    <HudDrawer open={open} title="Status técnico" onClose={onClose}>
      {open && (
        <StatusBody
          voice={voice}
          clapStatus={clapStatus}
          clapEnabled={clapEnabled}
          onToggleClap={onToggleClap}
          onReadScreen={onReadScreen}
          commands={commands}
        >
          {children}
        </StatusBody>
      )}
    </HudDrawer>
  );
}

function StatusBody({
  voice,
  clapStatus,
  clapEnabled,
  onToggleClap,
  onReadScreen,
  commands,
  children,
}: Readonly<Omit<AuroraStatusDrawerProps, "open" | "onClose">>) {
  // Montado só com o drawer aberto: a verificação roda a cada abertura.
  const checks = useServiceChecks();
  return (
    <div className="space-y-5 p-4">
      <dl role="group" aria-label="Serviços">
        <Row label={statusLabels.core} value={checks.core} tone={checkTone(checks.core)} />
        <Row label="STT" value={checks.stt} tone={checkTone(checks.stt)} />
        <Row label="TTS" value={checks.tts} tone={checkTone(checks.tts)} />
        <Row label="Microfone" value={checks.mic} tone={checkTone(checks.mic)} />
        <Row label={statusLabels.security} value="Acesso por perfil" tone="text-amber-200" />
        <Row label="Roteamento" value="Sob demanda" />
        <Row label="Comandos nesta sessão" value={String(commands)} />
      </dl>

      <dl role="group" aria-label="Voz">
        <Row label="Reconhecimento em uso" value={voice.recognitionEngine} />
        <Row label="Voz (TTS)" value={voice.ttsProvider ?? "aguardando"} />
        <Row label="Voz selecionada" value={voice.ttsVoice ?? "não selecionada"} />
        <Row label="Idioma" value={voice.ttsLanguage} />
        <Row
          label="Latência"
          value={voice.ttsLatencyMs === null ? "—" : `${voice.ttsLatencyMs} ms`}
        />
        {voice.ttsFallbackReason && (
          <Row label="Fallback" value={voice.ttsFallbackReason} tone="text-amber-200" />
        )}
        <Row label="Palmas" value={CLAP_LABEL[clapStatus] ?? "desligado"} />
      </dl>

      <div className="space-y-2">
        <button
          type="button"
          onClick={onToggleClap}
          aria-pressed={clapEnabled}
          className={`${ACTION_BUTTON} ${clapEnabled ? "border-emerald-400/40 text-emerald-200" : ""}`}
        >
          <Hand size={15} aria-hidden="true" />
          {clapEnabled ? "Desativar espera por duas palmas" : "Entrar em espera por duas palmas"}
        </button>
        <button type="button" onClick={onReadScreen} className={ACTION_BUTTON}>
          <Camera size={15} aria-hidden="true" />
          Ler a tela atual
        </button>
      </div>

      {children}
    </div>
  );
}
