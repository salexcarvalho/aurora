import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarDays, Cloud, Mail, RefreshCw, Save, ShieldCheck, Trash2 } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { api } from "../lib/api";
import type { IntegrationAccount, IntegrationProvider, PersonalSettings } from "../types";
import { PERSONAL_COLOR_OPTIONS, personalDotClass } from "../lib/personalColors";

// Contas de outros provedores (ex.: "outlook-web") vêm de arquivo local e não têm sync OAuth.
const OAUTH_PROVIDERS: string[] = ["google", "microsoft"];

const DEFAULT_SETTINGS: PersonalSettings = {
  timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "America/Sao_Paulo",
  weather_city: null,
  digest_auto: true,
  digest_speak: true,
  digest_length: "short",
};

export function IntegrationSettings() {
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();
  const providers = useQuery({
    queryKey: ["integration-providers"],
    queryFn: api.integrationProviderStatus,
  });
  const accounts = useQuery({
    queryKey: ["integration-accounts"],
    queryFn: api.listIntegrationAccounts,
  });
  const settings = useQuery({ queryKey: ["personal-settings"], queryFn: api.getPersonalSettings });
  const [draft, setDraft] = useState<PersonalSettings>(DEFAULT_SETTINGS);

  useEffect(() => {
    if (settings.data) setDraft(settings.data);
  }, [settings.data]);

  const connect = useMutation({
    mutationFn: ({
      provider,
      capability,
    }: {
      provider: IntegrationProvider;
      capability: "mail" | "calendar";
    }) => api.startIntegrationOAuth(provider, capability),
    onSuccess: ({ authorization_url }) => window.location.assign(authorization_url),
  });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Partial<IntegrationAccount> }) =>
      api.updateIntegrationAccount(id, body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["integration-accounts"] }),
  });
  const sync = useMutation({
    mutationFn: api.syncIntegrationAccount,
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["integration-accounts"] }),
        queryClient.invalidateQueries({ queryKey: ["personal-summary"] }),
        queryClient.invalidateQueries({ queryKey: ["personal-emails"] }),
        queryClient.invalidateQueries({ queryKey: ["personal-calendar"] }),
      ]);
    },
  });
  const disconnect = useMutation({
    mutationFn: api.disconnectIntegrationAccount,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["integration-accounts"] }),
  });
  const saveSettings = useMutation({
    mutationFn: () => api.updatePersonalSettings(draft),
    onSuccess: (saved) => {
      setDraft(saved);
      queryClient.setQueryData(["personal-settings"], saved);
    },
  });

  const callbackStatus = searchParams.get("integration_status");
  const callbackProvider = searchParams.get("integration_provider");
  // `digest_auto`/`digest_speak` não têm consumidor (HUD nem backend): ficam fora
  // da tela, mas seguem no corpo do PUT para não zerar o que já está gravado.
  const error =
    connect.error ?? update.error ?? sync.error ?? disconnect.error ?? saveSettings.error;

  return (
    <section className="space-y-4">
      <div>
        <div className="flex items-center gap-2 font-semibold text-neutral-100">
          <Cloud size={17} /> Integrações pessoais
        </div>
        <p className="mt-1 text-xs text-neutral-500">
          OAuth oficial e acesso somente leitura. Senhas e sessões do navegador nunca são
          solicitadas.
        </p>
      </div>

      {callbackStatus && (
        <div
          className={`rounded-lg border px-3 py-2 text-xs ${callbackStatus === "connected" ? "border-emerald-500/20 bg-emerald-500/5 text-emerald-200" : "border-red-500/20 bg-red-500/5 text-red-200"}`}
        >
          {callbackStatus === "connected"
            ? `Conta ${callbackProvider ?? ""} conectada. A primeira sincronização será iniciada automaticamente.`
            : `A conexão ${callbackProvider ?? ""} não foi concluída (${searchParams.get("integration_error") ?? "erro OAuth"}).`}
        </div>
      )}

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        <ConnectButton
          icon={Mail}
          title="Gmail"
          description="E-mail somente leitura"
          disabled={!providers.data?.google.configured || connect.isPending}
          onClick={() => connect.mutate({ provider: "google", capability: "mail" })}
        />
        <ConnectButton
          icon={CalendarDays}
          title="Google Agenda"
          description="Agendas selecionadas"
          disabled={!providers.data?.google.configured || connect.isPending}
          onClick={() => connect.mutate({ provider: "google", capability: "calendar" })}
        />
        <ConnectButton
          icon={Mail}
          title="Microsoft Mail"
          description="Outlook, Hotmail e Microsoft 365"
          disabled={!providers.data?.microsoft.configured || connect.isPending}
          onClick={() => connect.mutate({ provider: "microsoft", capability: "mail" })}
        />
        <ConnectButton
          icon={CalendarDays}
          title="Microsoft Agenda"
          description="Outlook e Microsoft 365 somente leitura"
          disabled={!providers.data?.microsoft.configured || connect.isPending}
          onClick={() => connect.mutate({ provider: "microsoft", capability: "calendar" })}
        />
      </div>
      {providers.data &&
        (!providers.data.google.configured || !providers.data.microsoft.configured) && (
          <p className="text-[11px] text-amber-300/80">
            Botões desabilitados indicam client ID/secret/redirect ausentes no ambiente do backend.
          </p>
        )}

      <div className="space-y-3">
        {accounts.data?.map((account) => (
          <article
            key={account.id}
            className="rounded-xl border border-neutral-800 bg-neutral-950/50 p-4"
          >
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex items-start gap-3">
                <span className={`mt-1 h-3 w-3 rounded-full ${personalDotClass(account.color)}`} />
                <div>
                  <div className="font-medium text-neutral-100">{account.display_name}</div>
                  <div className="text-xs text-neutral-500">
                    {account.email} · {account.provider}
                  </div>
                  <div className="mt-1 text-[10px] uppercase tracking-wider text-neutral-600">
                    {account.capabilities_json.join(" + ")} · {account.status}
                  </div>
                </div>
              </div>
              <div className="flex gap-2">
                {OAUTH_PROVIDERS.includes(account.provider) && (
                  <button
                    onClick={() => sync.mutate(account.id)}
                    disabled={sync.isPending}
                    className="rounded-lg bg-neutral-800 p-2 text-neutral-300 disabled:opacity-50"
                    aria-label="Sincronizar conta"
                  >
                    <RefreshCw size={14} />
                  </button>
                )}
                <button
                  onClick={() =>
                    window.confirm(
                      `Desconectar ${account.email}? Os caches locais serão apagados.`
                    ) && disconnect.mutate(account.id)
                  }
                  disabled={disconnect.isPending}
                  className="rounded-lg p-2 text-red-300 hover:bg-red-500/10 disabled:opacity-50"
                  aria-label="Desconectar conta"
                >
                  <Trash2 size={14} />
                </button>
              </div>
            </div>
            {account.error_message && (
              <div className="mt-3 rounded-lg bg-red-500/5 px-3 py-2 text-xs text-red-200">
                {account.error_message}
              </div>
            )}
            {account.capabilities_json.includes("mail") && (
              <label className="mt-3 flex items-start gap-2 text-xs text-neutral-300">
                <input
                  type="checkbox"
                  className="mt-0.5"
                  checked={account.ai_triage_enabled}
                  onChange={(event) =>
                    update.mutate({
                      id: account.id,
                      body: { ai_triage_enabled: event.target.checked },
                    })
                  }
                />
                <span>
                  Triagem por IA nesta conta
                  <span className="block text-[10px] text-neutral-600">
                    Envia somente remetente, assunto e até 200 caracteres do trecho. Desligado usa
                    regras locais.
                  </span>
                </span>
              </label>
            )}
            <div className="mt-3 grid gap-3 md:grid-cols-[1fr_auto_140px]">
              <label className="text-[10px] uppercase tracking-wider text-neutral-600">
                Apelido
                <input
                  defaultValue={account.display_name}
                  onBlur={(event) =>
                    event.target.value.trim() &&
                    event.target.value.trim() !== account.display_name &&
                    update.mutate({
                      id: account.id,
                      body: { display_name: event.target.value.trim() },
                    })
                  }
                  className="mt-1 w-full rounded-lg border border-neutral-800 bg-neutral-950 px-2 py-1.5 text-xs normal-case tracking-normal text-neutral-300"
                />
              </label>
              <label className="text-[10px] uppercase tracking-wider text-neutral-600">
                Cor
                <select
                  defaultValue={account.color.toLowerCase()}
                  onChange={(event) =>
                    update.mutate({ id: account.id, body: { color: event.target.value } })
                  }
                  className="mt-1 block rounded border border-neutral-800 bg-neutral-950 px-2 py-1.5 text-xs normal-case tracking-normal text-neutral-300"
                >
                  {PERSONAL_COLOR_OPTIONS.map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-[10px] uppercase tracking-wider text-neutral-600">
                Intervalo (min)
                <input
                  type="number"
                  min={5}
                  max={1440}
                  defaultValue={account.sync_interval_minutes}
                  onBlur={(event) =>
                    update.mutate({
                      id: account.id,
                      body: { sync_interval_minutes: Number(event.target.value) },
                    })
                  }
                  className="mt-1 w-full rounded-lg border border-neutral-800 bg-neutral-950 px-2 py-1.5 text-xs normal-case tracking-normal text-neutral-300"
                />
              </label>
            </div>
            <div className="mt-3 text-[10px] text-neutral-600">
              Última sincronização:{" "}
              {account.last_sync_at
                ? new Date(account.last_sync_at).toLocaleString("pt-BR")
                : "ainda não executada"}
            </div>
          </article>
        ))}
        {!accounts.isLoading && !accounts.data?.length && (
          <div className="rounded-xl border border-dashed border-neutral-800 p-5 text-center text-sm text-neutral-500">
            Nenhuma conta conectada.
          </div>
        )}
      </div>

      <div className="rounded-xl border border-neutral-800 bg-neutral-950/50 p-4">
        <div className="mb-3 flex items-center gap-2 text-sm font-medium text-neutral-200">
          <ShieldCheck size={15} /> Resumo pessoal (digest)
        </div>
        <p className="mb-3 text-[11px] text-neutral-500">
          Resumo de e-mails, agenda e notícias. A cidade do clima fica em “Bom dia & Integrações”.
        </p>
        <div className="grid gap-3 md:grid-cols-2">
          <label className="text-xs text-neutral-400">
            Fuso horário
            <input
              value={draft.timezone}
              onChange={(event) => setDraft({ ...draft, timezone: event.target.value })}
              className="mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm"
            />
          </label>
          <label className="text-xs text-neutral-400">
            Tamanho
            <select
              value={draft.digest_length}
              onChange={(event) =>
                setDraft({ ...draft, digest_length: event.target.value as "short" | "medium" })
              }
              className="ml-2 rounded-lg border border-neutral-700 bg-neutral-950 px-2 py-1"
            >
              <option value="short">Curto</option>
              <option value="medium">Médio</option>
            </select>
          </label>
        </div>
        <button
          onClick={() => saveSettings.mutate()}
          disabled={saveSettings.isPending}
          className="mt-4 flex items-center gap-2 rounded-lg bg-sky-500/15 px-3 py-2 text-xs text-sky-200 ring-1 ring-sky-500/30 disabled:opacity-50"
        >
          <Save size={14} /> Salvar preferências
        </button>
        {saveSettings.isSuccess && (
          <span role="status" className="ml-3 text-xs text-emerald-300">
            Salvo.
          </span>
        )}
        {settings.isError && (
          <p role="alert" className="mt-3 text-xs text-red-300">
            Não foi possível carregar o resumo pessoal.
          </p>
        )}
      </div>

      {error && (
        <div className="rounded-lg border border-red-500/20 bg-red-500/5 p-3 text-xs text-red-200">
          {error instanceof Error ? error.message : "Falha na integração."}
        </div>
      )}
    </section>
  );
}

function ConnectButton({
  icon: Icon,
  title,
  description,
  disabled,
  onClick,
}: {
  icon: typeof Mail;
  title: string;
  description: string;
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      className="rounded-xl border border-neutral-800 bg-neutral-950/50 p-4 text-left transition hover:border-sky-500/30 disabled:cursor-not-allowed disabled:opacity-40"
    >
      <Icon size={18} className="text-sky-300" />
      <div className="mt-2 text-sm font-medium text-neutral-100">Conectar {title}</div>
      <div className="mt-1 text-[11px] text-neutral-500">{description}</div>
    </button>
  );
}
