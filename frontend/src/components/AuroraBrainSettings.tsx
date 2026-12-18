import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { Brain, FlaskConical, RefreshCw } from "lucide-react";
import { api } from "../lib/api";
import type {
  AuroraBrainProvider,
  AuroraBrainStatus,
  AuroraBrainSubscription,
  AuroraBrainTest,
  AuroraProviderUsage,
  AuroraRole,
} from "../types";

const PROVIDER_LABELS: Record<string, string> = {
  claude_cli: "Assinatura Claude (CLI)",
  anthropic_api: "API Anthropic",
  auto: "Automático",
  host_cli: "Claude no host",
};

// Provedores que usam a assinatura: custo por chamada é sempre zero.
const SUBSCRIPTION_PROVIDERS = new Set(["claude_cli", "host_cli", "cli"]);

export function providerLabel(key: string | null | undefined) {
  if (!key) return "nenhum";
  return PROVIDER_LABELS[key] ?? key;
}

const ROLE_LABELS: Record<AuroraRole, string> = {
  chief: "Chief (orquestra)",
  agent: "Agentes",
  consolidation: "Consolidação",
  fast: "Fast (barato)",
};

export function formatUsd(value: number | null | undefined) {
  if (value === null || value === undefined) return "—";
  if (value > 0 && value < 0.0001) return "< US$ 0.0001";
  return `US$ ${value.toFixed(value > 0 && value < 0.01 ? 4 : 2)}`;
}

function barColor(budget: AuroraBrainStatus["budget"]) {
  if (budget.blocked) return "bg-red-500";
  if (budget.degraded) return "bg-amber-500";
  if (budget.pct >= 50) return "bg-yellow-400";
  return "bg-emerald-500";
}

function budgetNote(status: AuroraBrainStatus) {
  const { budget, cli } = status;
  if (budget.blocked) {
    return cli.available
      ? "Teto atingido: a API está bloqueada e o CLI da assinatura responde no lugar."
      : "Teto atingido e CLI da assinatura indisponível: chamadas à API Claude falham até o próximo mês.";
  }
  if (budget.degraded) {
    return `Acima de ${budget.degrade_pct}%: chief e agentes estão usando o modelo fast.`;
  }
  return budget.next_threshold
    ? `Próximo alerta em ${budget.next_threshold}% do teto.`
    : "Todos os alertas do mês já foram disparados.";
}

function formatChecked(value: string | null) {
  if (!value) return "nunca";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("pt-BR");
}

function ProviderSummary({ provider }: { provider: AuroraBrainProvider }) {
  return (
    <div className="rounded-lg border border-neutral-800 bg-neutral-900/50 p-3">
      <div className="grid gap-2 sm:grid-cols-2">
        <div>
          <div className="text-xs text-neutral-500">Cérebro configurado</div>
          <div className="font-medium text-neutral-100">{providerLabel(provider.configured)}</div>
        </div>
        <div>
          <div className="text-xs text-neutral-500">Cérebro ativo agora</div>
          <div className="font-medium text-neutral-100">{providerLabel(provider.active)}</div>
        </div>
      </div>
      {provider.fallback_reason && (
        <p className="mt-2 text-xs text-amber-300">Fallback ativo: {provider.fallback_reason}</p>
      )}
    </div>
  );
}

function SubscriptionCard({ subscription }: { subscription: AuroraBrainSubscription }) {
  const { connected } = subscription;
  return (
    <div className="rounded-lg border border-neutral-800 bg-neutral-900/50 p-3">
      <div className="flex items-center justify-between gap-2">
        <div className="text-xs uppercase tracking-wide text-neutral-500">Assinatura Claude</div>
        <span className={connected ? "font-medium text-emerald-400" : "font-medium text-amber-400"}>
          {connected ? "assinatura conectada" : "assinatura não conectada"}
        </span>
      </div>
      <dl className="mt-2 grid gap-1.5 text-xs sm:grid-cols-3">
        <div>
          <dt className="text-neutral-500">Token da assinatura</dt>
          <dd className="text-neutral-200">
            {subscription.token_configured ? "token configurado" : "token ausente"}
          </dd>
        </div>
        <div>
          <dt className="text-neutral-500">CLI do Claude</dt>
          <dd className="text-neutral-200">
            {subscription.cli_installed
              ? `instalada${subscription.cli_version ? ` (${subscription.cli_version})` : ""}`
              : "não instalada"}
          </dd>
        </div>
        <div>
          <dt className="text-neutral-500">Último teste</dt>
          <dd className="text-neutral-200">{formatChecked(subscription.checked_at)}</dd>
        </div>
      </dl>
      {subscription.message && (
        <p className="mt-2 text-xs text-neutral-400">{subscription.message}</p>
      )}
      {!connected && (
        <div className="mt-3 rounded-lg border border-amber-500/20 bg-amber-500/5 p-3 text-xs text-amber-100">
          Rode <code>claude setup-token</code> e coloque <code>CLAUDE_CODE_OAUTH_TOKEN</code> no{" "}
          <code>.env</code>, depois reinicie o backend (<code>docker compose up -d backend</code>).
        </div>
      )}
    </div>
  );
}

function usageCost(key: string, usage: AuroraProviderUsage) {
  return SUBSCRIPTION_PROVIDERS.has(key) ? "US$ 0 (assinatura)" : formatUsd(usage.cost_usd);
}

function UsageByProvider({ usage }: { usage: Record<string, AuroraProviderUsage> }) {
  const entries = Object.entries(usage);
  return (
    <div>
      <div className="text-xs uppercase tracking-wide text-neutral-500">
        Uso do mês por provedor
      </div>
      {entries.length === 0 ? (
        <p className="mt-2 text-xs text-neutral-500">Nenhuma chamada registrada neste mês.</p>
      ) : (
        <ul className="mt-2 space-y-1.5">
          {entries.map(([key, item]) => (
            <li
              key={key}
              className="flex flex-wrap items-baseline justify-between gap-2 rounded-lg border border-neutral-800 bg-neutral-900/50 px-3 py-2"
            >
              <span className="font-medium text-neutral-100">{providerLabel(key)}</span>
              <span className="text-xs text-neutral-300">
                {item.calls} chamadas · entrada {item.input_tokens} · saída {item.output_tokens} ·{" "}
                {usageCost(key, item)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function sourceLabel(source: AuroraBrainTest["source"]) {
  if (source === "claude_cli" || source === "cli") return "Respondido pela assinatura Claude (CLI)";
  return "Claude respondeu";
}

function TestResult({ result }: { result: AuroraBrainTest }) {
  if (!result.ok) {
    return (
      <div
        role="alert"
        className="mt-3 rounded-lg border border-red-500/20 bg-red-500/5 p-3 text-sm text-red-200"
      >
        {result.message}
        {result.fallback_reason && (
          <p className="mt-1 text-xs text-red-300/80">Fallback: {result.fallback_reason}</p>
        )}
      </div>
    );
  }
  return (
    <div className="mt-3 rounded-lg border border-emerald-500/20 bg-emerald-500/5 p-3 text-sm text-emerald-100">
      <div className="font-medium">
        {sourceLabel(result.source)} · {result.model} · {result.latency_ms} ms
      </div>
      {result.fallback_reason && (
        <p className="mt-1 text-xs text-amber-300">Fallback: {result.fallback_reason}</p>
      )}
      {result.text && <p className="mt-1 text-emerald-200/90">“{result.text}”</p>}
      <div className="mt-2 flex flex-wrap gap-2 text-xs text-emerald-200/80">
        <span>entrada {result.input_tokens ?? "—"}</span>
        <span>saída {result.output_tokens ?? "—"}</span>
        <span>cache lido {result.cache_read_tokens ?? 0}</span>
        <span>cache escrito {result.cache_write_tokens ?? 0}</span>
        <span>custo {formatUsd(result.cost_usd)}</span>
        <span>
          ferramentas {result.tool_calls.length ? result.tool_calls.join(", ") : "nenhuma"}
        </span>
      </div>
    </div>
  );
}

export function AuroraBrainSettings() {
  const queryClient = useQueryClient();
  const status = useQuery({ queryKey: ["aurora-brain-status"], queryFn: api.auroraBrainStatus });
  const [result, setResult] = useState<AuroraBrainTest | null>(null);
  const test = useMutation({
    mutationFn: api.testAuroraBrain,
    onSuccess: async (data) => {
      setResult(data);
      await queryClient.invalidateQueries({ queryKey: ["aurora-brain-status"] });
    },
  });

  const data = status.data;
  const pct = data ? Math.min(100, Math.max(0, data.budget.pct)) : 0;

  return (
    <section
      aria-labelledby="aurora-brain-title"
      className="rounded-2xl border border-violet-500/20 bg-violet-500/5 p-5"
    >
      <div className="flex items-center justify-between gap-3">
        <div
          id="aurora-brain-title"
          className="flex items-center gap-2 font-semibold text-neutral-100"
        >
          <Brain size={17} /> Aurora · Cérebro
        </div>
        <button
          type="button"
          onClick={() => void status.refetch()}
          className="rounded-lg p-1.5 text-neutral-400 hover:text-neutral-100"
          aria-label="Atualizar status do cérebro"
        >
          <RefreshCw size={15} />
        </button>
      </div>
      <p className="mt-1 text-xs text-neutral-500">
        A chave da Anthropic fica só no <code>.env</code> do servidor (
        <code>ANTHROPIC_API_KEY</code>) e exige reiniciar o backend (
        <code>docker compose up -d backend</code>). Esta tela nunca mostra a chave nem o token da
        assinatura.
      </p>

      {status.isLoading && <div className="mt-3 text-sm text-neutral-500">Carregando status…</div>}
      {status.error && (
        <div className="mt-3 rounded-lg border border-red-500/20 bg-red-500/5 p-3 text-sm text-red-200">
          {status.error.message}
        </div>
      )}

      {data && (
        <div className="mt-4 space-y-4 text-sm">
          <div className="grid gap-2 sm:grid-cols-3">
            <div className="rounded-lg border border-neutral-800 bg-neutral-900/50 p-3">
              <div className="text-xs text-neutral-500">Provedor ativo</div>
              <div className="font-medium text-neutral-100">{data.provider_active}</div>
            </div>
            <div className="rounded-lg border border-neutral-800 bg-neutral-900/50 p-3">
              <div className="text-xs text-neutral-500">Chave Anthropic</div>
              <div
                className={data.anthropic_key_configured ? "text-emerald-400" : "text-amber-400"}
              >
                {data.anthropic_key_configured ? "configurada" : "não configurada"}
              </div>
            </div>
            <div className="rounded-lg border border-neutral-800 bg-neutral-900/50 p-3">
              <div className="text-xs text-neutral-500">CLI da assinatura ({data.cli.agent})</div>
              <div className={data.cli.available ? "text-emerald-400" : "text-neutral-400"}>
                {data.cli.available ? "disponível" : data.cli.enabled ? "inacessível" : "desligado"}
              </div>
            </div>
          </div>

          {data.brain_provider && <ProviderSummary provider={data.brain_provider} />}
          {data.subscription && <SubscriptionCard subscription={data.subscription} />}
          {data.usage_by_provider && <UsageByProvider usage={data.usage_by_provider} />}

          <div>
            <div className="flex items-baseline justify-between">
              <span className="text-neutral-400">Gasto da API em {data.budget.month}</span>
              <span className="font-medium text-neutral-100">
                {formatUsd(data.budget.spent_usd)} de {formatUsd(data.budget.budget_usd)} (
                {data.budget.pct.toFixed(1)}%)
              </span>
            </div>
            <div
              role="progressbar"
              aria-label="Gasto do mês versus teto"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(pct)}
              className="mt-2 h-2.5 overflow-hidden rounded-full bg-neutral-800"
            >
              <motion.div
                className={`h-full ${barColor(data.budget)}`}
                initial={false}
                animate={{ width: `${pct}%` }}
              />
            </div>
            <p className="mt-1.5 text-xs text-neutral-500">{budgetNote(data)}</p>
          </div>

          <div>
            <div className="text-xs uppercase tracking-wide text-neutral-500">
              Modelos por papel
            </div>
            <dl className="mt-2 grid gap-1.5 sm:grid-cols-2">
              {(Object.keys(ROLE_LABELS) as AuroraRole[]).map((role) => (
                <div key={role} className="flex justify-between gap-2">
                  <dt className="text-neutral-400">{ROLE_LABELS[role]}</dt>
                  <dd className="font-mono text-xs text-neutral-200">{data.models[role]}</dd>
                </div>
              ))}
            </dl>
            <p className="mt-1.5 text-xs text-neutral-500">
              Ajuste com <code>AURORA_MODEL_CHIEF</code>, <code>AURORA_MODEL_AGENT</code> e{" "}
              <code>AURORA_MODEL_FAST</code>. Prompt caching{" "}
              {data.prompt_caching ? "ligado" : "desligado"}.
            </p>
          </div>

          <div>
            <button
              type="button"
              onClick={() => test.mutate()}
              disabled={test.isPending}
              className="inline-flex items-center gap-2 rounded-lg border border-violet-400/40 px-3 py-1.5 text-sm text-violet-100 hover:bg-violet-500/10 disabled:opacity-50"
            >
              <FlaskConical size={15} /> {test.isPending ? "Testando…" : "Testar Claude"}
            </button>
            {test.error && (
              <div
                role="alert"
                className="mt-3 rounded-lg border border-red-500/20 bg-red-500/5 p-3 text-sm text-red-200"
              >
                {test.error.message}
              </div>
            )}
            {result && <TestResult result={result} />}
          </div>
        </div>
      )}
    </section>
  );
}
