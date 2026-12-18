import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, KeyRound, RefreshCw, Save, ShieldCheck, ShieldX, Trash2 } from "lucide-react";
import { api, type AIProviderUpdate } from "../lib/api";
import type { AIProviderConfig, AIProviderProbe } from "../types";
import { AuroraBrainSettings } from "../components/AuroraBrainSettings";
import { IntegrationSettings } from "../components/IntegrationSettings";
import { MorningSettings } from "../components/MorningSettings";
import { VoiceIdentitySettings } from "../components/VoiceIdentitySettings";

const ALLOWED = [
  "Orientar o usuário e analisar prints autorizados",
  "Sugerir export CSV e uso de API oficial",
  "Gerar relatórios, prompts e tarefas",
];

const FORBIDDEN = [
  "Apagar arquivos/diretórios, rm -rf",
  "git reset --hard, git clean -fd, commit, push",
  "docker system prune, drop database/table, truncate, migrate:fresh",
  "Alterar .env, fazer deploy",
  "Enviar mensagem a cliente, publicar post",
  "Pagamentos ou alterar dado financeiro",
  "Coletar cookies, salvar senhas, burlar login/MFA/captcha, scraping",
];

interface ProviderDraft extends AIProviderUpdate {
  api_key: string;
}

function draftFrom(provider: AIProviderConfig): ProviderDraft {
  return {
    display_name: provider.display_name,
    base_url: provider.base_url,
    api_key: "",
    enabled: provider.enabled,
    is_primary: provider.is_primary,
    priority: provider.priority,
    chief_model: provider.chief_model,
    agent_model: provider.agent_model,
    consolidation_model: provider.consolidation_model,
    timeout_seconds: provider.timeout_seconds,
    max_attempts: provider.max_attempts,
    max_output_tokens: provider.max_output_tokens,
    input_cost_per_million: provider.input_cost_per_million,
    output_cost_per_million: provider.output_cost_per_million,
    monthly_budget_usd: provider.monthly_budget_usd,
  };
}

function optionalNumber(value: string) {
  return value.trim() === "" ? null : Number(value);
}

function ProviderCard({ provider }: { provider: AIProviderConfig }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState(() => draftFrom(provider));
  const [probe, setProbe] = useState<AIProviderProbe | null>(null);

  useEffect(() => setDraft(draftFrom(provider)), [provider]);

  const save = useMutation({
    mutationFn: () => {
      const { api_key, ...body } = draft;
      return api.updateAIProvider(provider.provider, {
        ...body,
        ...(api_key.trim() ? { api_key: api_key.trim() } : {}),
      });
    },
    onSuccess: async () => {
      setDraft((current) => ({ ...current, api_key: "" }));
      await queryClient.invalidateQueries({ queryKey: ["ai-providers"] });
      await queryClient.invalidateQueries({ queryKey: ["health"] });
    },
  });
  const test = useMutation({
    mutationFn: () => api.probeAIProvider(provider.provider),
    onSuccess: setProbe,
  });
  const clear = useMutation({
    mutationFn: () => api.clearAIProviderCredential(provider.provider),
    onSuccess: async () => {
      setProbe(null);
      await queryClient.invalidateQueries({ queryKey: ["ai-providers"] });
      await queryClient.invalidateQueries({ queryKey: ["health"] });
    },
  });
  const mutationError = save.error ?? test.error ?? clear.error;

  return (
    <article
      className={`rounded-2xl border p-5 ${provider.is_primary ? "border-sky-400/40 bg-sky-500/5" : "border-neutral-800 bg-neutral-900/40"}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="font-semibold text-neutral-100">{provider.display_name}</h3>
            {provider.is_primary && (
              <span className="rounded-full bg-sky-500/15 px-2 py-0.5 text-[10px] uppercase tracking-wider text-sky-300">
                principal
              </span>
            )}
            {provider.circuit_open && (
              <span className="rounded-full bg-red-500/15 px-2 py-0.5 text-[10px] text-red-300">
                circuito aberto
              </span>
            )}
          </div>
          <p className="mt-1 text-xs text-neutral-500">
            Credencial:{" "}
            {provider.credential_configured
              ? (provider.credential_hint ?? "configurada")
              : "não configurada"}
            {provider.credential_source === "environment"
              ? " · ambiente"
              : provider.credential_source === "database"
                ? " · cofre cifrado"
                : ""}
          </p>
        </div>
        <div className="flex gap-3 text-xs">
          <label className="flex items-center gap-2 text-neutral-300">
            <input
              type="checkbox"
              checked={draft.enabled}
              onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })}
            />
            ativo
          </label>
          <label className="flex items-center gap-2 text-neutral-300">
            <input
              type="checkbox"
              checked={draft.is_primary}
              onChange={(event) => setDraft({ ...draft, is_primary: event.target.checked })}
            />
            principal
          </label>
        </div>
      </div>

      <div className="mt-4 grid gap-3 md:grid-cols-2">
        <label className="text-xs text-neutral-400 md:col-span-2">
          Base URL
          <input
            value={draft.base_url}
            disabled={provider.provider !== "compatible"}
            onChange={(event) => setDraft({ ...draft, base_url: event.target.value })}
            className="mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm text-neutral-200 disabled:opacity-60"
          />
        </label>
        <label className="text-xs text-neutral-400 md:col-span-2">
          Nova chave de API (deixe vazia para preservar)
          <input
            type="password"
            autoComplete="new-password"
            value={draft.api_key}
            onChange={(event) => setDraft({ ...draft, api_key: event.target.value })}
            placeholder={
              provider.provider === "compatible"
                ? "Opcional para servidor local"
                : "A chave não volta para o navegador"
            }
            className="mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm text-neutral-200"
          />
        </label>
        {(["chief_model", "agent_model", "consolidation_model"] as const).map((field) => (
          <label key={field} className="text-xs text-neutral-400">
            {field === "chief_model"
              ? "Modelo principal"
              : field === "agent_model"
                ? "Modelo dos agentes"
                : "Modelo de consolidação"}
            <input
              value={draft[field]}
              onChange={(event) => setDraft({ ...draft, [field]: event.target.value })}
              className="mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm text-neutral-200"
            />
          </label>
        ))}
        <label className="text-xs text-neutral-400">
          Prioridade de fallback
          <input
            type="number"
            min={0}
            max={1000}
            value={draft.priority}
            onChange={(event) => setDraft({ ...draft, priority: Number(event.target.value) })}
            className="mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm"
          />
        </label>
        <label className="text-xs text-neutral-400">
          Timeout (segundos)
          <input
            type="number"
            min={1}
            max={300}
            value={draft.timeout_seconds}
            onChange={(event) =>
              setDraft({ ...draft, timeout_seconds: Number(event.target.value) })
            }
            className="mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm"
          />
        </label>
        <label className="text-xs text-neutral-400">
          Tentativas
          <input
            type="number"
            min={1}
            max={5}
            value={draft.max_attempts}
            onChange={(event) => setDraft({ ...draft, max_attempts: Number(event.target.value) })}
            className="mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm"
          />
        </label>
        <label className="text-xs text-neutral-400">
          Limite de tokens de saída
          <input
            type="number"
            min={16}
            value={draft.max_output_tokens}
            onChange={(event) =>
              setDraft({ ...draft, max_output_tokens: Number(event.target.value) })
            }
            className="mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm"
          />
        </label>
        <label className="text-xs text-neutral-400">
          Custo entrada / 1M tokens (USD)
          <input
            type="number"
            min={0}
            step="0.0001"
            value={draft.input_cost_per_million ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, input_cost_per_million: optionalNumber(event.target.value) })
            }
            className="mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm"
          />
        </label>
        <label className="text-xs text-neutral-400">
          Custo saída / 1M tokens (USD)
          <input
            type="number"
            min={0}
            step="0.0001"
            value={draft.output_cost_per_million ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, output_cost_per_million: optionalNumber(event.target.value) })
            }
            className="mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm"
          />
        </label>
        <label className="text-xs text-neutral-400">
          Orçamento mensal (USD)
          <input
            type="number"
            min={0}
            step="0.01"
            value={draft.monthly_budget_usd ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, monthly_budget_usd: optionalNumber(event.target.value) })
            }
            className="mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm"
          />
          <span className="mt-1 block text-[10px] text-neutral-600">
            Consumido no mês: US$ {provider.month_spend_usd.toFixed(4)}
          </span>
        </label>
      </div>

      {(provider.config_error || mutationError || probe) && (
        <div
          role={provider.config_error || mutationError ? "alert" : "status"}
          className={`mt-4 rounded-lg border px-3 py-2 text-xs ${probe?.ok && !mutationError && !provider.config_error ? "border-emerald-500/20 bg-emerald-500/5 text-emerald-200" : "border-amber-500/20 bg-amber-500/5 text-amber-100"}`}
        >
          {provider.config_error ??
            (mutationError instanceof Error ? mutationError.message : null) ??
            probe?.message}
          {probe && (
            <span className="ml-2 text-neutral-500">
              {probe.latency_ms} ms · {probe.model}
            </span>
          )}
        </div>
      )}

      <div className="mt-4 flex flex-wrap gap-2">
        <button
          onClick={() => save.mutate()}
          disabled={save.isPending}
          className="flex items-center gap-2 rounded-lg bg-sky-500/15 px-3 py-2 text-xs text-sky-200 ring-1 ring-sky-500/30 disabled:opacity-50"
        >
          <Save size={14} /> Salvar
        </button>
        <button
          onClick={() => test.mutate()}
          disabled={test.isPending || !provider.enabled}
          className="flex items-center gap-2 rounded-lg bg-neutral-800 px-3 py-2 text-xs text-neutral-200 disabled:opacity-40"
        >
          <RefreshCw size={14} /> Testar conexão
        </button>
        {provider.credential_source === "database" && (
          <button
            onClick={() =>
              window.confirm(`Remover a credencial de ${provider.display_name}?`) && clear.mutate()
            }
            disabled={clear.isPending}
            className="flex items-center gap-2 rounded-lg px-3 py-2 text-xs text-red-300 hover:bg-red-500/10"
          >
            <Trash2 size={14} /> Remover chave
          </button>
        )}
      </div>
    </article>
  );
}

export function SettingsPage() {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health });
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.listAgents });
  const providers = useQuery({ queryKey: ["ai-providers"], queryFn: api.listAIProviders });
  const externalVault = useQuery({
    queryKey: ["external-obsidian-status"],
    queryFn: api.externalObsidianStatus,
  });

  return (
    <div className="space-y-6 max-w-3xl">
      <header>
        <h1 className="text-2xl font-bold">Segurança & Configurações</h1>
        <p className="text-neutral-400 text-sm">
          Fluxo obrigatório: observar → analisar → sugerir → confirmar → executar → registrar.
        </p>
      </header>

      <div className="rounded-2xl border border-neutral-800 bg-neutral-900/40 p-5 text-sm">
        <div className="flex justify-between">
          <span className="text-neutral-400">Banco de dados</span>
          <span className={health.data?.db === "up" ? "text-emerald-400" : "text-red-400"}>
            {health.isError ? "indisponível" : (health.data?.db ?? "—")}
          </span>
        </div>
        <div className="flex justify-between mt-2">
          <span className="text-neutral-400">IA (LLM)</span>
          <span
            className={health.data?.llm === "configured" ? "text-emerald-400" : "text-amber-400"}
          >
            {health.data?.llm === "configured" ? "configurada" : "modo degradado (sem API key)"}
          </span>
        </div>
        <div className="flex justify-between mt-2">
          <span className="text-neutral-400">Agentes ativos</span>
          <span>{agents.data ? agents.data.filter((agent) => agent.enabled).length : "—"}</span>
        </div>
      </div>

      <AuroraBrainSettings />

      <VoiceIdentitySettings />

      <section className="space-y-4">
        <div>
          <div className="flex items-center gap-2 font-semibold text-neutral-100">
            <KeyRound size={17} /> Provedores e modelos de IA
          </div>
          <p className="mt-1 text-xs text-neutral-500">
            A ordem é: provedor principal, depois prioridades menores. Chaves digitadas ficam apenas
            na memória desta tela até o envio e são cifradas no backend. Configure{" "}
            <code>AI_CREDENTIAL_MASTER_KEY</code> no ambiente antes de cadastrar.
          </p>
        </div>
        {providers.isLoading && (
          <div role="status" className="text-sm text-neutral-500">
            Carregando provedores…
          </div>
        )}
        {providers.error && (
          <div
            role="alert"
            className="rounded-lg border border-red-500/20 bg-red-500/5 p-3 text-sm text-red-200"
          >
            {providers.error.message}
          </div>
        )}
        {providers.data?.length === 0 && (
          <div className="rounded-lg border border-dashed border-neutral-800 p-4 text-sm text-neutral-500">
            Nenhum provedor de IA disponível.
          </div>
        )}
        <div className="space-y-4">
          {providers.data?.map((provider) => (
            <ProviderCard key={provider.provider} provider={provider} />
          ))}
        </div>
      </section>

      <MorningSettings />

      <IntegrationSettings />

      <section className="rounded-2xl border border-neutral-800 bg-neutral-900/40 p-5">
        <div className="flex items-center gap-2 font-semibold text-neutral-100">
          <BookOpen size={17} /> Obsidian pessoal
        </div>
        <p className="mt-2 text-sm text-neutral-400">
          {externalVault.isLoading
            ? "Verificando o vault externo…"
            : externalVault.error
              ? externalVault.error.message
              : externalVault.data?.message}
        </p>
        {externalVault.data?.available && (
          <div className="mt-3 flex flex-wrap gap-2 text-xs text-neutral-300">
            <span className="rounded-full border border-neutral-700 px-2.5 py-1">
              {externalVault.data.name}
            </span>
            <span className="rounded-full border border-neutral-700 px-2.5 py-1">
              {externalVault.data.notes} notas
            </span>
            <span className="rounded-full border border-emerald-500/30 px-2.5 py-1 text-emerald-300">
              somente leitura
            </span>
          </div>
        )}
      </section>

      <div className="grid md:grid-cols-2 gap-4">
        <section className="rounded-2xl border border-emerald-500/20 bg-emerald-500/5 p-5">
          <div className="flex items-center gap-2 text-emerald-300 font-semibold mb-3">
            <ShieldCheck size={16} /> Permitido
          </div>
          <ul className="space-y-1.5 text-sm text-neutral-300 list-disc list-inside">
            {ALLOWED.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </section>
        <section className="rounded-2xl border border-red-500/20 bg-red-500/5 p-5">
          <div className="flex items-center gap-2 text-red-300 font-semibold mb-3">
            <ShieldX size={16} /> Bloqueado sem confirmação
          </div>
          <ul className="space-y-1.5 text-sm text-neutral-300 list-disc list-inside">
            {FORBIDDEN.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
        </section>
      </div>

      <p className="text-xs text-neutral-500">
        O agente <span className="text-violet-300">Sentinela</span> pode vetar qualquer ação.
        Ações sugeridas que batem nesses padrões aparecem marcadas em vermelho no briefing.
      </p>
    </div>
  );
}
