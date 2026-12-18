import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, PlugZap, Save, Sunrise } from "lucide-react";
import { AuroraApiError, auroraApi } from "../lib/auroraApi";
import { BRIEFING_QUERY_KEY, MORNING_SETTINGS_QUERY_KEY } from "../lib/useAurora";
import type {
  AuroraAzureTestResult,
  AuroraMorningSettings,
  AuroraMorningSettingsUpdate,
} from "../types/aurora";
import {
  GithubBlock,
  MetricsBlock,
  githubPayload,
  sourcesChanged,
  sourcesFromSettings,
  sourcesPayload,
  type SourceDraft,
} from "./MorningMetricsBlocks";
import {
  Block,
  INPUT,
  LABEL,
  PRIMARY_BUTTON,
  SECONDARY_BUTTON,
  SUBTLE,
  VALUE,
} from "./morningSettingsUi";

// Convenção do backend (Python `weekday()`): 0 = segunda ... 6 = domingo.
const WEEKDAYS = [
  { value: 0, label: "Seg" },
  { value: 1, label: "Ter" },
  { value: 2, label: "Qua" },
  { value: 3, label: "Qui" },
  { value: 4, label: "Sex" },
  { value: 5, label: "Sáb" },
  { value: 6, label: "Dom" },
];

const VAULT_UNAVAILABLE_STATUS = 503;

export interface MorningDraft {
  enabled: boolean;
  run_at: string;
  weekdays: number[];
  speak_on_greeting: boolean;
  city_name: string;
  organization: string;
  projects: string;
  sources: SourceDraft[];
  /** Token GitHub digitado (write-only); `github_clear` remove o salvo. */
  github_token: string;
  github_clear: boolean;
}

export function draftFromSettings(settings: AuroraMorningSettings): MorningDraft {
  return {
    enabled: settings.enabled,
    run_at: settings.run_at,
    weekdays: settings.weekdays,
    speak_on_greeting: settings.speak_on_greeting,
    city_name: settings.weather.city_name,
    organization: settings.azure.organization ?? "",
    projects: settings.azure.projects.join(", "),
    sources: sourcesFromSettings(settings.metrics.sources),
    github_token: "",
    github_clear: false,
  };
}

/** Lista de projetos digitada ("A, B,, C") -> ["A", "B", "C"]. */
export function parseProjects(text: string): string[] {
  return text
    .split(",")
    .map((name) => name.trim())
    .filter(Boolean);
}

/**
 * PAT é write-only: só vai no corpo quando digitado (valor) ou limpo (""). A cidade só
 * vai quando mudou (o backend aceita "Santos-SP" e deduz a UF).
 */
export function buildUpdate(
  draft: MorningDraft,
  pat: string | null,
  savedCity?: string,
  saved?: AuroraMorningSettings
): AuroraMorningSettingsUpdate {
  const city = draft.city_name.trim();
  const github = githubPayload(draft.github_token, draft.github_clear);
  const sendSources = saved === undefined || sourcesChanged(draft.sources, saved.metrics.sources);
  return {
    enabled: draft.enabled,
    run_at: draft.run_at,
    weekdays: [...draft.weekdays].sort((a, b) => a - b),
    speak_on_greeting: draft.speak_on_greeting,
    ...(savedCity !== undefined && city === savedCity.trim()
      ? {}
      : { weather: { city_name: city } }),
    azure: { organization: draft.organization.trim(), projects: parseProjects(draft.projects) },
    ...(pat === null ? {} : { azure_pat: pat }),
    ...(sendSources ? { metrics_sources: sourcesPayload(draft.sources) } : {}),
    ...(github === undefined ? {} : { github_token: github }),
  };
}

/** Erro de salvar: o 503 do PAT (sem chave-mestra) merece explicação clara. */
export function saveErrorMessage(error: unknown): string {
  if (error instanceof AuroraApiError && error.status === VAULT_UNAVAILABLE_STATUS) {
    return "Não foi possível guardar a credencial: o cofre de credenciais (chave-mestra) não está configurado no backend.";
  }
  return error instanceof Error && error.message ? error.message : "Falha ao salvar.";
}

function ScheduleBlock({
  draft,
  onChange,
}: {
  draft: MorningDraft;
  onChange: (patch: Partial<MorningDraft>) => void;
}) {
  const toggleDay = (day: number, checked: boolean) =>
    onChange({
      weekdays: checked ? [...draft.weekdays, day] : draft.weekdays.filter((d) => d !== day),
    });
  return (
    <Block title="Bom dia (Aurora)">
      <div className="grid gap-3 md:grid-cols-2">
        <label className="flex items-center gap-2 text-xs text-neutral-300">
          <input
            type="checkbox"
            checked={draft.enabled}
            onChange={(event) => onChange({ enabled: event.target.checked })}
          />
          Gerar o Bom dia automaticamente
        </label>
        <label className="flex items-center gap-2 text-xs text-neutral-300">
          <input
            type="checkbox"
            checked={draft.speak_on_greeting}
            onChange={(event) => onChange({ speak_on_greeting: event.target.checked })}
          />
          Falar o resumo na primeira saudação do dia
        </label>
        <label className={LABEL}>
          Horário
          <input
            type="time"
            value={draft.run_at}
            onChange={(event) => onChange({ run_at: event.target.value })}
            className={INPUT}
          />
        </label>
        <div role="group" aria-label="Dias da semana" className={LABEL}>
          Dias da semana
          <div className="mt-2 flex flex-wrap gap-2">
            {WEEKDAYS.map((day) => (
              <label key={day.value} className="flex items-center gap-1 text-neutral-300">
                <input
                  type="checkbox"
                  checked={draft.weekdays.includes(day.value)}
                  onChange={(event) => toggleDay(day.value, event.target.checked)}
                />
                {day.label}
              </label>
            ))}
          </div>
        </div>
      </div>
    </Block>
  );
}

function WeatherBlock({
  draft,
  settings,
  onChange,
}: {
  draft: MorningDraft;
  settings: AuroraMorningSettings;
  onChange: (patch: Partial<MorningDraft>) => void;
}) {
  const { weather } = settings;
  const place = [weather.city_name, weather.uf].filter(Boolean).join("-");
  return (
    <Block
      title="Clima"
      hint="Cidade única: alimenta o Bom dia, os alertas e o clima do resumo pessoal."
    >
      <label className={LABEL}>
        Cidade (aceita UF, ex.: Santos-SP)
        <input
          value={draft.city_name}
          onChange={(event) => onChange({ city_name: event.target.value })}
          placeholder="Ex.: São Paulo"
          className={INPUT}
        />
      </label>
      <p className="mt-2 text-[11px] text-neutral-500">
        Em uso: {place || "—"} · fonte: {weather.source || "—"}
        {weather.lat !== null && weather.lon !== null
          ? ` · ${weather.lat.toFixed(2)}, ${weather.lon.toFixed(2)}`
          : ""}
      </p>
    </Block>
  );
}

function AzureTestResult({ result }: { result: AuroraAzureTestResult }) {
  return result.ok ? (
    <p role="status" className="flex items-center gap-1 text-xs text-emerald-300">
      <CheckCircle2 size={14} aria-hidden="true" />
      Conectado{result.user_display_name ? ` como ${result.user_display_name}` : ""}
      {result.count === undefined ? "" : ` · ${result.count} itens`}
    </p>
  ) : (
    <p role="alert" className="text-xs text-red-300">
      Falha na conexão{result.error ? `: ${result.error}` : "."}
    </p>
  );
}

function AzureBlock({
  draft,
  settings,
  pat,
  clearing,
  onChange,
  onPat,
  onClear,
}: {
  draft: MorningDraft;
  settings: AuroraMorningSettings;
  pat: string;
  clearing: boolean;
  onChange: (patch: Partial<MorningDraft>) => void;
  onPat: (value: string) => void;
  onClear: (value: boolean) => void;
}) {
  // Testa com o que está no formulário (o PAT digitado vale; sem ele, o salvo).
  const test = useMutation({
    mutationFn: () =>
      auroraApi.testAzureConnection({
        organization: draft.organization.trim(),
        projects: parseProjects(draft.projects),
        ...(pat.trim() ? { azure_pat: pat.trim() } : {}),
      }),
  });
  const configured = settings.azure.pat_configured && !clearing;
  return (
    <Block title="Azure DevOps" hint="O PAT só é enviado, nunca volta para o navegador.">
      <div className="grid gap-3 md:grid-cols-2">
        <label className={LABEL}>
          Organização
          <input
            value={draft.organization}
            onChange={(event) => onChange({ organization: event.target.value })}
            className={INPUT}
          />
        </label>
        <label className={LABEL}>
          Projetos (separados por vírgula; vazio = todos)
          <input
            value={draft.projects}
            onChange={(event) => onChange({ projects: event.target.value })}
            className={INPUT}
          />
        </label>
        <label className="text-xs text-neutral-400 md:col-span-2">
          Token de acesso pessoal (PAT)
          <input
            type="password"
            autoComplete="new-password"
            value={pat}
            onChange={(event) => onPat(event.target.value)}
            placeholder={configured ? "Deixe vazio para manter o atual" : "Cole o PAT"}
            className={INPUT}
          />
        </label>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {configured && (
          <span className="flex items-center gap-1 text-xs text-emerald-300">
            <CheckCircle2 size={14} aria-hidden="true" /> PAT configurado ✓
          </span>
        )}
        {clearing && <span className="text-xs text-amber-300">O PAT será removido ao salvar.</span>}
        {settings.azure.pat_configured && !clearing && (
          <button type="button" onClick={() => onClear(true)} className={SECONDARY_BUTTON}>
            Limpar PAT
          </button>
        )}
        {clearing && (
          <button type="button" onClick={() => onClear(false)} className={SECONDARY_BUTTON}>
            Manter PAT
          </button>
        )}
        <button
          type="button"
          onClick={() => test.mutate()}
          disabled={test.isPending || clearing}
          className={SECONDARY_BUTTON}
        >
          <PlugZap size={14} aria-hidden="true" /> Testar conexão
        </button>
      </div>
      <div className="mt-2">
        {test.data && <AzureTestResult result={test.data} />}
        {test.error && (
          <p role="alert" className="text-xs text-red-300">
            {test.error instanceof Error ? test.error.message : "Falha ao testar."}
          </p>
        )}
      </div>
    </Block>
  );
}

function MeetbotBlock({ meetbot }: { meetbot: AuroraMorningSettings["meetbot"] }) {
  const failing = meetbot.consecutive_failures > 0;
  return (
    <Block title="Meeting-bot (somente leitura)" hint="Configurado no ambiente do backend.">
      <dl className="grid gap-x-4 gap-y-1 text-xs md:grid-cols-[10rem_1fr]">
        <dt className={SUBTLE}>URL</dt>
        <dd className="break-all text-neutral-200">{meetbot.url || "não configurada"}</dd>
        <dt className={SUBTLE}>Envio</dt>
        <dd className={VALUE}>{meetbot.enabled ? "ligado" : "desligado"}</dd>
        <dt className={SUBTLE}>Último envio</dt>
        <dd className={VALUE}>
          {meetbot.last_sent_at
            ? new Date(meetbot.last_sent_at).toLocaleString("pt-BR")
            : "nenhum ainda"}
        </dd>
        <dt className={SUBTLE}>Falhas seguidas</dt>
        <dd className={failing ? "text-amber-300" : VALUE}>{meetbot.consecutive_failures}</dd>
        <dt className={SUBTLE}>Último erro</dt>
        <dd className={meetbot.last_error ? "text-red-300" : VALUE}>
          {meetbot.last_error ?? "nenhum"}
        </dd>
      </dl>
    </Block>
  );
}

/** `null` = não mexe no PAT; "" = limpa; texto = troca. */
export function patPayload(typed: string, clearing: boolean): string | null {
  if (typed.trim()) return typed.trim();
  return clearing ? "" : null;
}

function useMorningSave(onSaved: () => void) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: AuroraMorningSettingsUpdate) => auroraApi.updateMorningSettings(body),
    onSuccess: (saved) => {
      queryClient.setQueryData(MORNING_SETTINGS_QUERY_KEY, saved);
      // O backend também grava a cidade do resumo pessoal: relê as duas fontes.
      void queryClient.invalidateQueries({ queryKey: ["personal-settings"] });
      void queryClient.invalidateQueries({ queryKey: BRIEFING_QUERY_KEY });
      onSaved();
    },
  });
}

/** Seção "Bom dia & Integrações": liga/desliga, clima, Azure DevOps, métricas de negócio, GitHub e status do meeting-bot. */
export function MorningSettings() {
  const settings = useQuery({
    queryKey: MORNING_SETTINGS_QUERY_KEY,
    queryFn: auroraApi.getMorningSettings,
    retry: false,
  });
  const [draft, setDraft] = useState<MorningDraft | null>(null);
  const [pat, setPat] = useState("");
  const [clearing, setClearing] = useState(false);

  useEffect(() => {
    if (settings.data) setDraft(draftFromSettings(settings.data));
  }, [settings.data]);

  const save = useMorningSave(() => {
    setPat("");
    setClearing(false);
  });

  const patch = (change: Partial<MorningDraft>) =>
    setDraft((current) => (current ? { ...current, ...change } : current));
  const patBody = patPayload(pat, clearing);
  const dirty =
    draft !== null &&
    settings.data !== undefined &&
    (JSON.stringify(draft) !== JSON.stringify(draftFromSettings(settings.data)) ||
      patBody !== null);

  return (
    <section aria-labelledby="morning-settings-title" className="space-y-4">
      <div>
        <h2
          id="morning-settings-title"
          className="flex items-center gap-2 font-semibold text-neutral-100"
        >
          <Sunrise size={17} aria-hidden="true" /> Bom dia & Integrações
        </h2>
        <p className="mt-1 text-xs text-neutral-500">
          “Bom dia” é o resumo falado da Aurora. Não é o “Briefing de agentes” (rodada dos 16
          agentes) nem o “Resumo pessoal” (digest de e-mails, agenda e notícias).
        </p>
      </div>

      {settings.isLoading && (
        <p role="status" className="text-sm text-neutral-500">
          Carregando configurações do Bom dia…
        </p>
      )}
      {settings.isError && (
        <div
          role="alert"
          className="flex flex-wrap items-center gap-3 rounded-lg border border-red-500/20 bg-red-500/5 p-3 text-sm text-red-200"
        >
          Não foi possível carregar o Bom dia.{" "}
          {settings.error instanceof Error ? settings.error.message : ""}
          <button
            type="button"
            onClick={() => void settings.refetch()}
            className={SECONDARY_BUTTON}
          >
            Tentar de novo
          </button>
        </div>
      )}

      {settings.data && draft && (
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate(
              buildUpdate(draft, patBody, settings.data.weather.city_name, settings.data)
            );
          }}
        >
          <ScheduleBlock draft={draft} onChange={patch} />
          <WeatherBlock draft={draft} settings={settings.data} onChange={patch} />
          <AzureBlock
            draft={draft}
            settings={settings.data}
            pat={pat}
            clearing={clearing}
            onChange={patch}
            onPat={(value) => {
              setPat(value);
              if (value) setClearing(false);
            }}
            onClear={(value) => {
              setClearing(value);
              if (value) setPat("");
            }}
          />
          <MetricsBlock sources={draft.sources} onChange={(sources) => patch({ sources })} />
          <GithubBlock
            hasToken={settings.data.github.has_token}
            token={draft.github_token}
            clearing={draft.github_clear}
            onToken={(value) =>
              patch({ github_token: value, github_clear: value ? false : draft.github_clear })
            }
            onClear={(value) =>
              patch({ github_clear: value, github_token: value ? "" : draft.github_token })
            }
          />
          <MeetbotBlock meetbot={settings.data.meetbot} />

          <div className="flex flex-wrap items-center gap-3">
            <button type="submit" disabled={save.isPending || !dirty} className={PRIMARY_BUTTON}>
              <Save size={14} aria-hidden="true" /> Salvar Bom dia
            </button>
            {save.isSuccess && !dirty && (
              <span role="status" className="text-xs text-emerald-300">
                Salvo.
              </span>
            )}
            {save.error && (
              <span role="alert" className="text-xs text-red-300">
                {saveErrorMessage(save.error)}
              </span>
            )}
          </div>
        </form>
      )}
    </section>
  );
}
