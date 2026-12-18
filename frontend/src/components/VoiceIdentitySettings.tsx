import { useEffect, useState } from "react";
import { BRAND } from "../config/brand";
import { Activity, Hand, Save, ShieldCheck, Volume2 } from "lucide-react";
import {
  AURORA_BROWSER_VOICE_PROFILE,
  playVoiceCue,
  naturalPortugueseVoices,
} from "../lib/voiceIdentity";
import { useVoicePreferences } from "../lib/useVoicePreferences";
import { api, authorizedFetch } from "../lib/api";
import { describeTtsStatus } from "../lib/neuralSpeech";
import {
  getCustomVoiceGlossary,
  saveCustomVoiceGlossary,
  type VoiceGlossaryEntry,
} from "../lib/voiceGlossary";

function serializeGlossary(entries: VoiceGlossaryEntry[]) {
  return entries.map((entry) => `${entry.canonical} = ${entry.variants.join(", ")}`).join("\n");
}

function parseGlossary(value: string): VoiceGlossaryEntry[] {
  return value
    .split("\n")
    .map((line) => {
      const [canonical, variants = ""] = line.split("=", 2);
      return {
        canonical: canonical.trim(),
        variants: variants
          .split(",")
          .map((variant) => variant.trim())
          .filter(Boolean),
      };
    })
    .filter((entry) => entry.canonical && entry.variants.length);
}

export function VoiceIdentitySettings() {
  const [preferences, updatePreferences] = useVoicePreferences();
  const [glossaryDraft, setGlossaryDraft] = useState(() =>
    serializeGlossary(getCustomVoiceGlossary())
  );
  const [glossarySaved, setGlossarySaved] = useState(false);
  const [configuredVoice, setConfiguredVoice] = useState("carregando…");
  const [engineText, setEngineText] = useState("voz do servidor");
  const [voiceTest, setVoiceTest] = useState<{
    provider: string;
    voice: string;
    language: string;
    latency: number;
    error: string | null;
  } | null>(null);
  const [testingVoice, setTestingVoice] = useState<"primary" | "fallback" | null>(null);
  const testPhrase = `${BRAND.orchestratorName} online. Todos os sistemas estão operacionais. Como posso ajudar? Obra.i, Claude Code, Cloud Code, Codex e OpenRouter.`;

  useEffect(() => {
    let active = true;
    void api
      .ttsStatus()
      .then((status) => {
        if (!active) return;
        const profile = status.profiles.find((item) => item.agent_id === "aurora");
        setConfiguredVoice(
          profile?.voice ?? (status.enabled ? "voz configurada" : "voz indisponível")
        );
        setEngineText(describeTtsStatus(status));
      })
      .catch(() => active && setConfiguredVoice("status indisponível"));
    return () => {
      active = false;
    };
  }, []);

  async function testPrimaryVoice() {
    setTestingVoice("primary");
    const started = performance.now();
    try {
      const response = await authorizedFetch("/tts/synthesize", {
        method: "POST",
        body: JSON.stringify({ text: testPhrase, agent_id: "aurora" }),
      });
      if (!response.ok) throw new Error(`Voz do servidor indisponível (${response.status})`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      await new Promise<void>((resolve, reject) => {
        audio.onended = () => resolve();
        audio.onerror = () =>
          reject(new Error("O navegador não conseguiu reproduzir o áudio da voz do servidor."));
        audio.play().catch(reject);
      });
      URL.revokeObjectURL(url);
      setVoiceTest({
        provider: response.headers.get("X-Jarvis-TTS-Provider") ?? "servidor",
        voice: response.headers.get("X-Jarvis-TTS-Voice") ?? configuredVoice,
        language: response.headers.get("X-Jarvis-TTS-Language") ?? "pt-BR",
        latency: Math.round(performance.now() - started),
        error: null,
      });
    } catch (caught) {
      setVoiceTest({
        provider: "servidor",
        voice: configuredVoice,
        language: "pt-BR",
        latency: Math.round(performance.now() - started),
        error: caught instanceof Error ? caught.message : "Falha ao testar a voz do servidor.",
      });
    } finally {
      setTestingVoice(null);
    }
  }

  function testFallbackVoice() {
    setTestingVoice("fallback");
    const started = performance.now();
    const voices = naturalPortugueseVoices(window.speechSynthesis?.getVoices() ?? []);
    const selected = voices[0] ?? null;
    if (!window.speechSynthesis || typeof SpeechSynthesisUtterance === "undefined") {
      setVoiceTest({
        provider: "browser",
        voice: "indisponível",
        language: "pt-BR",
        latency: 0,
        error: "Síntese do navegador indisponível.",
      });
      setTestingVoice(null);
      return;
    }
    if (!selected) {
      setVoiceTest({
        provider: "browser",
        voice: "nenhuma voz natural",
        language: "pt-BR",
        latency: 0,
        error:
          "O navegador não tem voz natural; sem a voz do servidor a resposta fica só em texto.",
      });
      setTestingVoice(null);
      return;
    }
    const utterance = new SpeechSynthesisUtterance(testPhrase);
    utterance.lang = selected.lang;
    utterance.voice = selected;
    utterance.rate = AURORA_BROWSER_VOICE_PROFILE.rate;
    utterance.pitch = AURORA_BROWSER_VOICE_PROFILE.pitch;
    utterance.onend = () => {
      setVoiceTest({
        provider: "browser",
        voice: selected.name,
        language: utterance.lang,
        latency: Math.round(performance.now() - started),
        error: null,
      });
      setTestingVoice(null);
    };
    utterance.onerror = () => {
      setVoiceTest({
        provider: "browser",
        voice: selected.name,
        language: utterance.lang,
        latency: Math.round(performance.now() - started),
        error: "Falha ao reproduzir a voz alternativa.",
      });
      setTestingVoice(null);
    };
    window.speechSynthesis.speak(utterance);
  }

  return (
    <section className="rounded-2xl border border-cyan-500/20 bg-cyan-500/5 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 font-semibold text-cyan-100">
            <Volume2 size={17} /> Voz e identidade sonora
          </div>
          <p className="mt-1 text-xs text-neutral-400">
            Perfil original em português brasileiro: adulto, grave, controlado e levemente mais
            lento.
          </p>
          <p className="mt-1 max-w-2xl text-[11px] leading-relaxed text-neutral-500">
            A voz principal é local (Kokoro, offline): o texto falado não sai da máquina. Se ela
            falhar, a reserva é o edge-tts (Microsoft), que envia o texto falado ao serviço online.
            Sem nenhuma das duas, o navegador só fala se tiver uma voz natural; caso contrário, a
            resposta fica em texto.
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            if (!preferences.soundCues) updatePreferences({ soundCues: true });
            void playVoiceCue("activate");
          }}
          className="rounded-lg border border-cyan-400/20 bg-cyan-400/10 px-3 py-2 text-xs text-cyan-100 transition hover:bg-cyan-400/15"
        >
          Ouvir assinatura
        </button>
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <label className="flex items-start gap-3 rounded-xl border border-neutral-800 bg-neutral-950/45 p-3">
          <input
            type="checkbox"
            checked={preferences.soundCues}
            onChange={(event) => updatePreferences({ soundCues: event.target.checked })}
            className="mt-0.5"
          />
          <span>
            <strong className="block text-sm font-medium text-neutral-100">
              Assinatura sonora
            </strong>
            <span className="mt-1 block text-xs leading-relaxed text-neutral-500">
              Tons sintéticos discretos na ativação e antes das respostas de{" "}
              {BRAND.orchestratorName}.
            </span>
          </span>
        </label>

        <label className="flex items-start gap-3 rounded-xl border border-neutral-800 bg-neutral-950/45 p-3">
          <input
            type="checkbox"
            checked={preferences.clapEnabled}
            onChange={(event) => updatePreferences({ clapEnabled: event.target.checked })}
            className="mt-0.5"
          />
          <span>
            <strong className="flex items-center gap-2 text-sm font-medium text-neutral-100">
              <Hand size={14} /> Ativação por duas palmas
            </strong>
            <span className="mt-1 block text-xs leading-relaxed text-neutral-500">
              Fica armada na FACE somente quando a escuta de voz está desligada.
            </span>
          </span>
        </label>
      </div>

      <label className="mt-3 flex items-start gap-3 rounded-xl border border-neutral-800 bg-neutral-950/45 p-3">
        <input
          type="checkbox"
          checked={preferences.diagnosticEnabled}
          onChange={(event) => updatePreferences({ diagnosticEnabled: event.target.checked })}
          className="mt-0.5"
        />
        <span>
          <strong className="flex items-center gap-2 text-sm font-medium text-neutral-100">
            <Activity size={14} /> Modo de diagnóstico
          </strong>
          <span className="mt-1 block text-xs leading-relaxed text-neutral-500">
            Exibe a linha do tempo, a intenção, o provedor, o modelo e as latências no fim do HUD.
            Nunca mostra credenciais.
          </span>
        </span>
      </label>

      <div className="mt-4 rounded-xl border border-cyan-500/15 bg-neutral-950/40 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <strong className="text-sm font-medium text-neutral-100">
              Teste de voz principal e alternativa
            </strong>
            <p className="mt-1 text-xs text-neutral-500">
              Configurada: {engineText} · {configuredVoice} · pt-BR
            </p>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={testingVoice !== null}
              onClick={() => void testPrimaryVoice()}
              className="rounded-lg border border-cyan-400/20 bg-cyan-400/10 px-3 py-2 text-xs text-cyan-100 disabled:opacity-50"
            >
              {testingVoice === "primary" ? "Testando…" : "Reproduzir principal"}
            </button>
            <button
              type="button"
              disabled={testingVoice !== null}
              onClick={testFallbackVoice}
              className="rounded-lg border border-amber-300/20 bg-amber-300/10 px-3 py-2 text-xs text-amber-100 disabled:opacity-50"
            >
              {testingVoice === "fallback" ? "Testando…" : "Reproduzir fallback"}
            </button>
          </div>
        </div>
        {voiceTest && (
          <div
            className={`mt-3 grid gap-2 rounded-lg border p-3 text-xs sm:grid-cols-4 ${voiceTest.error ? "border-rose-400/20 text-rose-100" : "border-emerald-400/20 text-emerald-100"}`}
          >
            <span>Provedor: {voiceTest.provider}</span>
            <span>Voz: {voiceTest.voice}</span>
            <span>Idioma: {voiceTest.language}</span>
            <span>Latência: {voiceTest.latency} ms</span>
            {voiceTest.error && <span className="sm:col-span-4">Erro: {voiceTest.error}</span>}
          </div>
        )}
      </div>

      {preferences.clapEnabled && (
        <label className="mt-4 block text-xs text-neutral-400">
          Sensibilidade das palmas: {Math.round(preferences.clapSensitivity * 100)}%
          <input
            type="range"
            min="0.25"
            max="1"
            step="0.05"
            value={preferences.clapSensitivity}
            onChange={(event) => updatePreferences({ clapSensitivity: Number(event.target.value) })}
            className="mt-2 w-full accent-cyan-400"
          />
          <span className="mt-1 flex justify-between text-[10px] text-neutral-600">
            <span>menos sensível</span>
            <span>mais sensível</span>
          </span>
        </label>
      )}

      <div className="mt-4 rounded-xl border border-cyan-500/15 bg-neutral-950/40 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <strong className="text-sm font-medium text-neutral-100">
              Glossário de transcrição
            </strong>
            <p className="mt-1 text-xs text-neutral-500">
              Uma entrada por linha: nome canônico = variação 1, variação 2. O texto original é
              sempre preservado.
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              saveCustomVoiceGlossary(parseGlossary(glossaryDraft));
              setGlossarySaved(true);
              window.setTimeout(() => setGlossarySaved(false), 1600);
            }}
            className="flex items-center gap-2 rounded-lg border border-cyan-400/20 bg-cyan-400/10 px-3 py-2 text-xs text-cyan-100"
          >
            <Save size={13} /> {glossarySaved ? "Salvo" : "Salvar glossário"}
          </button>
        </div>
        <textarea
          value={glossaryDraft}
          onChange={(event) => setGlossaryDraft(event.target.value)}
          rows={5}
          placeholder={"meu produto = meu pruduto, meu produto app\ncliente x = cliente xis"}
          className="mt-3 w-full rounded-lg border border-neutral-800 bg-neutral-950 px-3 py-2 font-mono text-xs text-neutral-200 outline-none focus:border-cyan-500/35"
        />
      </div>

      <div className="mt-4 flex items-start gap-2 rounded-lg border border-emerald-500/15 bg-emerald-500/5 p-3 text-xs leading-relaxed text-emerald-100/80">
        <ShieldCheck size={15} className="mt-0.5 shrink-0" />
        <span>
          O detector analisa apenas energia e transientes no navegador. Não grava, transcreve, envia
          ou persiste o áudio. Nenhuma voz de ator ou assinatura de obra existente é usada.
        </span>
      </div>
    </section>
  );
}
