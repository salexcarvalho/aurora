import { useMutation } from "@tanstack/react-query";
import { CheckCircle2, Plus, PlugZap, Trash2 } from "lucide-react";
import { auroraApi } from "../lib/auroraApi";
import type {
  AuroraGithubTestResult,
  AuroraMetricsSource,
  AuroraMetricsSourceUpdate,
  AuroraMetricsTestResult,
} from "../types/aurora";
import { Block, INPUT, LABEL, SECONDARY_BUTTON } from "./morningSettingsUi";

export const MAX_SOURCES = 10;
const METRICS_PATH = "/admin/business-metrics";
const CHECKBOX_LABEL = "flex items-center gap-2 text-xs text-neutral-300";

/** Fonte no formulário. O token digitado é write-only: nunca vem do backend. */
export interface SourceDraft {
  /** Chave estável para o React (não é o id do backend). */
  key: string;
  /** null = fonte nova (o backend deriva o id do nome). */
  id: string | null;
  name: string;
  base_url: string;
  enabled: boolean;
  has_token: boolean;
  token: string;
  clearToken: boolean;
}

let newSourceCounter = 0;

export function emptySource(): SourceDraft {
  newSourceCounter += 1;
  return {
    key: `new-${newSourceCounter}`,
    id: null,
    name: "",
    base_url: "",
    enabled: true,
    has_token: false,
    token: "",
    clearToken: false,
  };
}

export function sourcesFromSettings(sources: AuroraMetricsSource[]): SourceDraft[] {
  return sources.map((source) => ({
    key: `saved-${source.id}`,
    id: source.id,
    name: source.name,
    base_url: source.base_url,
    enabled: source.enabled,
    has_token: source.has_token,
    token: "",
    clearToken: false,
  }));
}

/** `undefined` = não mexe no token; "" = limpa; texto = troca. */
export function sourceTokenPayload(source: SourceDraft): string | undefined {
  if (source.token.trim()) return source.token.trim();
  return source.clearToken ? "" : undefined;
}

export function sourcesPayload(sources: SourceDraft[]): AuroraMetricsSourceUpdate[] {
  return sources.map((source) => {
    const token = sourceTokenPayload(source);
    return {
      ...(source.id ? { id: source.id } : {}),
      name: source.name.trim(),
      base_url: source.base_url.trim(),
      enabled: source.enabled,
      ...(token === undefined ? {} : { token }),
    };
  });
}

function sourceChanged(draft: SourceDraft, saved: AuroraMetricsSource | undefined): boolean {
  return (
    saved === undefined ||
    draft.name.trim() !== saved.name ||
    draft.base_url.trim() !== saved.base_url ||
    draft.enabled !== saved.enabled ||
    sourceTokenPayload(draft) !== undefined
  );
}

/** Lista só vai no PUT quando mudou (ela substitui a salva; token ausente mantém o atual). */
export function sourcesChanged(drafts: SourceDraft[], saved: AuroraMetricsSource[]): boolean {
  if (drafts.length !== saved.length) return true;
  return drafts.some((draft) =>
    sourceChanged(
      draft,
      saved.find((s) => s.id === draft.id)
    )
  );
}

function MetricsTestResult({ result }: { result: AuroraMetricsTestResult }) {
  if (!result.ok) {
    return (
      <p role="alert" className="text-xs text-red-300">
        Falha na conexão{result.error ? `: ${result.error}` : "."}
      </p>
    );
  }
  return (
    <p role="status" className="flex items-center gap-1 text-xs text-emerald-300">
      <CheckCircle2 size={14} aria-hidden="true" />
      Fonte respondeu · {result.count ?? 0} métricas
      {result.stale ? " · dado desatualizado (mais de 36 h)" : ""}
    </p>
  );
}

function SourceCard({
  source,
  onChange,
  onRemove,
}: {
  source: SourceDraft;
  onChange: (patch: Partial<SourceDraft>) => void;
  onRemove: () => void;
}) {
  // Testa com o que está no formulário (URL e token digitados valem; sem eles, a fonte salva).
  const test = useMutation({
    mutationFn: () =>
      auroraApi.testMetricsSource({
        ...(source.id ? { source_id: source.id } : {}),
        base_url: source.base_url.trim(),
        ...(source.token.trim() ? { token: source.token.trim() } : {}),
      }),
  });
  const label = source.name.trim() || "nova";
  const configured = source.has_token && !source.clearToken;
  return (
    <li className="rounded-lg border border-neutral-800 p-3">
      <div className="grid gap-3 md:grid-cols-2">
        <label className={LABEL}>
          Nome da fonte
          <input
            value={source.name}
            onChange={(event) => onChange({ name: event.target.value })}
            placeholder="Ex.: Magnetus IA"
            className={INPUT}
          />
        </label>
        <label className={LABEL}>
          URL base da fonte
          <input
            type="url"
            inputMode="url"
            value={source.base_url}
            onChange={(event) => onChange({ base_url: event.target.value })}
            placeholder="https://produto.exemplo.com"
            className={INPUT}
          />
        </label>
        <label className="text-xs text-neutral-400 md:col-span-2">
          Token de serviço (somente leitura)
          <input
            type="password"
            autoComplete="new-password"
            value={source.token}
            onChange={(event) =>
              onChange({
                token: event.target.value,
                clearToken: event.target.value ? false : source.clearToken,
              })
            }
            placeholder={configured ? "Deixe vazio para manter o atual" : "Cole o token"}
            className={INPUT}
          />
        </label>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <label className={CHECKBOX_LABEL}>
          <input
            type="checkbox"
            checked={source.enabled}
            onChange={(event) => onChange({ enabled: event.target.checked })}
          />
          Fonte ativa
        </label>
        {configured && (
          <span className="flex items-center gap-1 text-xs text-emerald-300">
            <CheckCircle2 size={14} aria-hidden="true" /> Token configurado ✓
          </span>
        )}
        {source.clearToken && (
          <span className="text-xs text-amber-300">O token será removido ao salvar.</span>
        )}
        {source.has_token && !source.clearToken && (
          <button
            type="button"
            onClick={() => onChange({ clearToken: true, token: "" })}
            className={SECONDARY_BUTTON}
            aria-label={`Limpar token da fonte ${label}`}
          >
            Limpar token
          </button>
        )}
        {source.clearToken && (
          <button
            type="button"
            onClick={() => onChange({ clearToken: false })}
            className={SECONDARY_BUTTON}
            aria-label={`Manter token da fonte ${label}`}
          >
            Manter token
          </button>
        )}
        <button
          type="button"
          onClick={() => test.mutate()}
          disabled={test.isPending || source.clearToken || !source.base_url.trim()}
          className={SECONDARY_BUTTON}
          aria-label={`Testar fonte ${label}`}
        >
          <PlugZap size={14} aria-hidden="true" /> Testar fonte
        </button>
        <button
          type="button"
          onClick={onRemove}
          className={SECONDARY_BUTTON}
          aria-label={`Remover fonte ${label}`}
        >
          <Trash2 size={14} aria-hidden="true" /> Remover
        </button>
      </div>
      <div className="mt-2">
        {test.data && <MetricsTestResult result={test.data} />}
        {test.error && (
          <p role="alert" className="text-xs text-red-300">
            {test.error instanceof Error ? test.error.message : "Falha ao testar."}
          </p>
        )}
      </div>
    </li>
  );
}

/** Fontes de métricas de negócio do Bom dia (somente leitura, token write-only). */
export function MetricsBlock({
  sources,
  onChange,
}: {
  sources: SourceDraft[];
  onChange: (sources: SourceDraft[]) => void;
}) {
  const update = (key: string, patch: Partial<SourceDraft>) =>
    onChange(sources.map((source) => (source.key === key ? { ...source, ...patch } : source)));
  return (
    <Block
      title="Métricas de negócio"
      hint={`Cada produto expõe GET <URL base>${METRICS_PATH} com um token de serviço só de leitura. O token só é enviado, nunca volta para o navegador. Dados com mais de 36 h não são falados.`}
    >
      {sources.length === 0 ? (
        <p className="text-xs text-neutral-500">Nenhuma fonte configurada.</p>
      ) : (
        <ul aria-label="Fontes de métricas" className="space-y-3">
          {sources.map((source) => (
            <SourceCard
              key={source.key}
              source={source}
              onChange={(patch) => update(source.key, patch)}
              onRemove={() => onChange(sources.filter((item) => item.key !== source.key))}
            />
          ))}
        </ul>
      )}
      <button
        type="button"
        onClick={() => onChange([...sources, emptySource()])}
        disabled={sources.length >= MAX_SOURCES}
        className={`${SECONDARY_BUTTON} mt-3`}
      >
        <Plus size={14} aria-hidden="true" /> Adicionar fonte
      </button>
    </Block>
  );
}

/** `undefined` = não mexe no token GitHub; "" = limpa; texto = troca. */
export function githubPayload(typed: string, clearing: boolean): string | undefined {
  if (typed.trim()) return typed.trim();
  return clearing ? "" : undefined;
}

function GithubTestResult({ result }: { result: AuroraGithubTestResult }) {
  return result.ok ? (
    <p role="status" className="flex items-center gap-1 text-xs text-emerald-300">
      <CheckCircle2 size={14} aria-hidden="true" />
      Conectado{result.login ? ` como ${result.login}` : ""}
    </p>
  ) : (
    <p role="alert" className="text-xs text-red-300">
      Falha na conexão{result.error ? `: ${result.error}` : "."}
    </p>
  );
}

/** Token GitHub somente leitura: avisa deploy/CI com falhas seguidas nos projetos do Bom dia. */
export function GithubBlock({
  hasToken,
  token,
  clearing,
  onToken,
  onClear,
}: {
  hasToken: boolean;
  token: string;
  clearing: boolean;
  onToken: (value: string) => void;
  onClear: (value: boolean) => void;
}) {
  const test = useMutation({
    mutationFn: () => auroraApi.testGithubConnection(token.trim() || undefined),
  });
  const configured = hasToken && !clearing;
  return (
    <Block
      title="GitHub (deploy e CI dos projetos)"
      hint="Token fine-grained com permissão Actions: leitura. Sem ele, o Bom dia não consulta o GitHub. O token só é enviado, nunca volta para o navegador."
    >
      <label className="text-xs text-neutral-400">
        Token GitHub (somente leitura)
        <input
          type="password"
          autoComplete="new-password"
          value={token}
          onChange={(event) => onToken(event.target.value)}
          placeholder={configured ? "Deixe vazio para manter o atual" : "Cole o token"}
          className={INPUT}
        />
      </label>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {configured && (
          <span className="flex items-center gap-1 text-xs text-emerald-300">
            <CheckCircle2 size={14} aria-hidden="true" /> Token GitHub configurado ✓
          </span>
        )}
        {clearing && (
          <span className="text-xs text-amber-300">O token GitHub será removido ao salvar.</span>
        )}
        {hasToken && !clearing && (
          <button type="button" onClick={() => onClear(true)} className={SECONDARY_BUTTON}>
            Limpar token GitHub
          </button>
        )}
        {clearing && (
          <button type="button" onClick={() => onClear(false)} className={SECONDARY_BUTTON}>
            Manter token GitHub
          </button>
        )}
        <button
          type="button"
          onClick={() => test.mutate()}
          disabled={test.isPending || clearing || (!hasToken && !token.trim())}
          className={SECONDARY_BUTTON}
        >
          <PlugZap size={14} aria-hidden="true" /> Testar token GitHub
        </button>
      </div>
      <div className="mt-2">
        {test.data && <GithubTestResult result={test.data} />}
        {test.error && (
          <p role="alert" className="text-xs text-red-300">
            {test.error instanceof Error ? test.error.message : "Falha ao testar."}
          </p>
        )}
      </div>
    </Block>
  );
}
