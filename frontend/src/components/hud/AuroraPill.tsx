import { useEffect, useRef, useState, type FormEvent } from "react";
import { History, Info, Mic, MicOff, PenLine, Play, Send, Volume2, VolumeX } from "lucide-react";
import { getVoiceControls, setVoiceControls, useVoiceControls } from "../../lib/voiceControls";

export interface AuroraPillProps {
  onSend: (text: string) => void;
  /** Aguardando resposta: bloqueia novo envio de texto e o check-in. */
  busy?: boolean;
  onMic?: () => void;
  micListening?: boolean;
  micDisabled?: boolean;
  onCheckin: () => void;
  onOpenHistory: () => void;
  historyOpen?: boolean;
  onOpenStatus: () => void;
  statusOpen?: boolean;
  /** Abre o Estúdio de Prompt; sem esta prop o botão não aparece (sem permissão). */
  onOpenStudio?: () => void;
  studioOpen?: boolean;
  speakerName?: string;
  /** Texto a colocar na caixa (ex. "Ajustar plano"); `nonce` novo reaplica o mesmo texto. */
  prefill?: { text: string; nonce: number } | null;
}

const GHOST_BUTTON =
  "inline-flex h-12 flex-col items-center justify-center gap-0.5 rounded-full px-3 text-[10px] text-[#9fb3d6] md:h-10 md:flex-row md:gap-1.5 md:text-[13px] transition hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80 disabled:opacity-40 aria-pressed:bg-[#12305a] aria-pressed:text-white";

/**
 * Barra flutuante de controles da Aurora. No desktop é uma "pill" centralizada;
 * no celular vira uma barra inferior fixa com o microfone grande ao centro.
 */
export function AuroraPill({
  onSend,
  busy = false,
  onMic,
  micListening = false,
  micDisabled = false,
  onCheckin,
  onOpenHistory,
  historyOpen = false,
  onOpenStatus,
  statusOpen = false,
  onOpenStudio,
  studioOpen = false,
  speakerName = "Aurora",
  prefill = null,
}: Readonly<AuroraPillProps>) {
  const [draft, setDraft] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const { micMuted, voiceSilenced } = useVoiceControls();

  useEffect(() => {
    if (!prefill) return;
    setDraft(prefill.text);
    inputRef.current?.focus();
  }, [prefill]);

  // M liga/muta o microfone e S liga/silencia a voz (fora de campos de texto).
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const editing =
        target?.tagName === "INPUT" || target?.tagName === "TEXTAREA" || target?.isContentEditable;
      if (editing || event.repeat || event.ctrlKey || event.metaKey || event.altKey) return;
      const key = event.key.toLowerCase();
      if (key !== "m" && key !== "s") return;
      const current = getVoiceControls();
      if (key === "m") setVoiceControls({ micMuted: !current.micMuted });
      else setVoiceControls({ voiceSilenced: !current.voiceSilenced });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || busy) return;
    setDraft("");
    onSend(text);
    inputRef.current?.focus();
  }

  return (
    <div
      role="toolbar"
      aria-label={`Controles da ${speakerName}`}
      className="absolute inset-x-0 bottom-0 z-30 grid grid-cols-[1fr_auto_1fr] items-center gap-x-2 gap-y-3 border-t border-[#16294a] bg-[#060d1e]/90 px-4 pb-[calc(0.75rem+env(safe-area-inset-bottom))] pt-3 [grid-template-areas:'input_input_input''left_mic_right'] md:static md:z-auto md:flex md:w-auto md:gap-1.5 md:rounded-full md:border md:bg-[#081022]/70 md:p-2 md:backdrop-blur-xl"
    >
      <form
        onSubmit={submit}
        className="relative flex items-center [grid-area:input] md:order-2 md:[grid-area:auto]"
      >
        <label htmlFor="aurora-pill-input" className="sr-only">
          Mensagem para a {speakerName}
        </label>
        <input
          id="aurora-pill-input"
          ref={inputRef}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder={`Escreva para a ${speakerName}…`}
          autoComplete="off"
          className="h-10 w-full rounded-full border border-[#1d3355] bg-transparent px-4 text-[13px] text-[#dbe7ff] placeholder:text-[#6f86ad] transition-[width,border-color] duration-300 focus:border-cyan-300/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80 md:w-52 md:focus:w-72"
        />
        {draft.trim() !== "" && (
          <button
            type="submit"
            disabled={busy}
            aria-label="Enviar mensagem"
            className="absolute right-1 grid size-8 place-items-center rounded-full bg-[#12305a] text-white transition hover:bg-[#1a4278] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80 disabled:opacity-40"
          >
            <Send size={14} aria-hidden="true" />
          </button>
        )}
      </form>

      {onMic && (
        <button
          type="button"
          onClick={onMic}
          disabled={micDisabled || micMuted}
          aria-label="Falar por voz"
          aria-pressed={micListening}
          title="Microfone"
          className={`grid size-16 place-items-center justify-self-center rounded-full border transition [grid-area:mic] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80 disabled:opacity-40 md:order-1 md:size-10 md:[grid-area:auto] ${
            micListening
              ? "border-cyan-300/70 bg-cyan-400/20 text-white shadow-[0_0_28px_-6px_rgba(46,230,197,0.9)]"
              : "border-[#24406b] bg-[#0d1d3a] text-[#7fe8d6] hover:text-white"
          }`}
        >
          {micMuted ? (
            <MicOff className="size-7 md:size-[18px]" aria-hidden="true" />
          ) : (
            <Mic className="size-7 md:size-[18px]" aria-hidden="true" />
          )}
        </button>
      )}

      <div className="flex items-center gap-1 [grid-area:left] md:order-3 md:ml-1 md:border-l md:border-[#1d3355] md:pl-2">
        <button
          type="button"
          onClick={onCheckin}
          disabled={busy}
          aria-label={`Check-in com a ${speakerName}`}
          title="Check-in"
          className={`${GHOST_BUTTON} text-[#7fe8d6]`}
        >
          <Play size={15} aria-hidden="true" />
          <span>Check-in</span>
        </button>
        <button
          type="button"
          onClick={onOpenHistory}
          aria-label="Abrir histórico da conversa"
          aria-pressed={historyOpen}
          title="Histórico (H)"
          className={GHOST_BUTTON}
        >
          <History size={15} aria-hidden="true" />
          <span>Histórico</span>
        </button>
        {onOpenStudio && (
          <button
            type="button"
            onClick={onOpenStudio}
            aria-label="Abrir estúdio de prompt"
            aria-pressed={studioOpen}
            title="Estúdio de Prompt"
            className={GHOST_BUTTON}
          >
            <PenLine size={15} aria-hidden="true" />
            <span>Estúdio</span>
          </button>
        )}
      </div>

      <div className="flex items-center justify-end gap-1 [grid-area:right] md:order-4">
        <button
          type="button"
          onClick={() => setVoiceControls({ micMuted: !micMuted })}
          aria-label="Microfone"
          aria-pressed={micMuted}
          title={
            micMuted
              ? "Microfone mudo — toque para ligar (M)"
              : "Microfone ligado — toque para silenciar (M)"
          }
          className={`${GHOST_BUTTON} ${micMuted ? "!bg-red-500/20 !text-red-200" : "text-[#7fe8d6]"}`}
        >
          {micMuted ? (
            <MicOff size={15} aria-hidden="true" />
          ) : (
            <Mic size={15} aria-hidden="true" />
          )}
          <span>{micMuted ? "Microfone mudo" : "Microfone ligado"}</span>
        </button>
        <button
          type="button"
          onClick={() => setVoiceControls({ voiceSilenced: !voiceSilenced })}
          aria-label="Voz da Aurora"
          aria-pressed={voiceSilenced}
          title={
            voiceSilenced
              ? "Silêncio — toque para ligar a voz (S)"
              : "Voz ligada — toque para silenciar (S)"
          }
          className={`${GHOST_BUTTON} ${voiceSilenced ? "!bg-amber-500/20 !text-amber-200" : "text-[#7fe8d6]"}`}
        >
          {voiceSilenced ? (
            <VolumeX size={15} aria-hidden="true" />
          ) : (
            <Volume2 size={15} aria-hidden="true" />
          )}
          <span>{voiceSilenced ? "Silêncio" : "Voz ligada"}</span>
        </button>
        <button
          type="button"
          onClick={onOpenStatus}
          aria-label="Status técnico"
          aria-pressed={statusOpen}
          title="Status técnico"
          className={`${GHOST_BUTTON} px-2.5`}
        >
          <Info size={16} aria-hidden="true" />
          <span className="md:sr-only">Status</span>
        </button>
      </div>
    </div>
  );
}
