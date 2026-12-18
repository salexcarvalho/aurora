import { useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { motion } from "framer-motion";
import { LoaderCircle, LockKeyhole, Orbit, ShieldCheck } from "lucide-react";
import { useAuth } from "../lib/auth";
import { BRAND } from "../config/brand";
import { ROUTES } from "../config/routes";
import { CommandPanel, PanelError } from "../components/ui/CommandPanel";
import { TextField } from "../components/ui/TextField";

type Mode = "login" | "bootstrap";

const FALLBACK_ERROR = "Não foi possível autenticar.";

const COPY: Record<Mode, { eyebrow: string; title: string; submit: string; switchLabel: string }> =
  {
    login: {
      eyebrow: "Autenticação",
      title: "Acesso seguro",
      submit: "Entrar",
      switchLabel: "Criar primeiro Owner",
    },
    bootstrap: {
      eyebrow: "Bootstrap Owner",
      title: "Criar primeiro Owner",
      submit: "Criar Owner",
      switchLabel: "Voltar ao login",
    },
  };

function BrandHeader() {
  return (
    <header className="flex items-center gap-4">
      <span className="grid size-12 shrink-0 place-items-center rounded-[0.7rem_0.25rem_0.7rem_0.25rem] border border-cyan-400/40 bg-cyan-400/10 text-cyan-300 shadow-[inset_0_0_18px_rgba(34,211,238,0.1)]">
        <Orbit size={22} aria-hidden="true" />
      </span>
      <div className="min-w-0">
        <h1 className="truncate font-hud text-2xl tracking-[0.14em] text-slate-50">
          {BRAND.stylizedName}
        </h1>
        <p className="mt-1 text-xs text-slate-400">{BRAND.subtitle}</p>
      </div>
    </header>
  );
}

export function LoginPage() {
  const { user, login, bootstrap } = useAuth();
  const location = useLocation();
  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("Owner");
  const [bootstrapToken, setBootstrapToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (user) {
    const from =
      (location.state as { from?: { pathname?: string } } | null)?.from?.pathname ??
      ROUTES.defaultAuthenticated;
    return <Navigate to={from} replace />;
  }

  const isBootstrap = mode === "bootstrap";
  const copy = COPY[mode];

  async function submit(event: FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      if (isBootstrap) await bootstrap(email, password, name, bootstrapToken);
      else await login(email, password);
    } catch (err) {
      setError(err instanceof Error ? err.message : FALLBACK_ERROR);
    } finally {
      setSubmitting(false);
    }
  }

  function toggleMode() {
    setError(null);
    setMode(isBootstrap ? "login" : "bootstrap");
  }

  return (
    <main className="grid min-h-dvh place-items-center px-4 py-10 text-slate-100">
      <motion.div
        className="w-full max-w-md space-y-6"
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.45, ease: [0.22, 1, 0.36, 1] }}
      >
        <BrandHeader />

        <CommandPanel
          title={copy.title}
          eyebrow={copy.eyebrow}
          icon={isBootstrap ? ShieldCheck : LockKeyhole}
        >
          <form onSubmit={submit} aria-busy={submitting} className="space-y-4">
            {isBootstrap && (
              <TextField
                label="Nome"
                name="name"
                autoComplete="name"
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            )}
            <TextField
              label="Email"
              name="email"
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
            <TextField
              label="Senha"
              name="password"
              type="password"
              autoComplete={isBootstrap ? "new-password" : "current-password"}
              required
              minLength={isBootstrap ? 8 : undefined}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
            {isBootstrap && (
              <TextField
                label="Bootstrap token"
                name="bootstrap_token"
                autoComplete="off"
                value={bootstrapToken}
                onChange={(event) => setBootstrapToken(event.target.value)}
              />
            )}

            {error && <PanelError message={error} />}

            <button
              type="submit"
              disabled={submitting}
              className="flex min-h-11 w-full items-center justify-center gap-2 rounded-lg bg-cyan-400 px-4 text-sm font-semibold text-slate-950 transition-colors hover:bg-cyan-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-200 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {submitting && (
                <LoaderCircle size={16} aria-hidden="true" className="motion-safe:animate-spin" />
              )}
              {submitting ? "Autenticando..." : copy.submit}
            </button>
          </form>

          <button
            type="button"
            onClick={toggleMode}
            className="mt-4 flex min-h-10 items-center rounded-lg px-2 text-sm text-cyan-300 transition-colors hover:bg-slate-900 hover:text-cyan-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
          >
            {copy.switchLabel}
          </button>
        </CommandPanel>
      </motion.div>
    </main>
  );
}
