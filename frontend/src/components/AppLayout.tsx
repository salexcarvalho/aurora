import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  BrainCircuit,
  CalendarDays,
  CloudSun,
  FileText,
  Gauge,
  FolderKanban,
  LayoutDashboard,
  History,
  ListTodo,
  LogOut,
  Menu,
  Orbit,
  Radar,
  Satellite,
  Settings,
  Users,
  X,
} from "lucide-react";
import { useAuth } from "../lib/auth";
import { api } from "../lib/api";
import { BRAND } from "../config/brand";
import { cn } from "../lib/cn";
import { ROUTES } from "../config/routes";
import { AlertBell } from "./aurora/AlertBell";

interface NavigationItem {
  to: string;
  label: string;
  icon: typeof LayoutDashboard;
  group: "Comando" | "Operação" | "Pessoal" | "Sistema";
  end?: boolean;
}

const NAV: NavigationItem[] = [
  { to: ROUTES.cockpit, label: "Cockpit", icon: LayoutDashboard, end: true, group: "Comando" },
  { to: ROUTES.immersive, label: "Falar com a Aurora", icon: Radar, group: "Comando" },
  { to: "/agents", label: "Aurora", icon: Users, group: "Operação" },
  { to: "/projects", label: "Projetos", icon: FolderKanban, group: "Operação" },
  { to: "/tasks", label: "Tarefas", icon: ListTodo, group: "Operação" },
  { to: ROUTES.sessoes, label: "Sessões", icon: History, group: "Operação" },
  { to: "/memories", label: "Second Brain", icon: BrainCircuit, group: "Operação" },
  { to: "/calendar", label: "Agenda", icon: CalendarDays, group: "Pessoal" },
  { to: ROUTES.weather, label: "Clima", icon: CloudSun, group: "Pessoal" },
  { to: ROUTES.radarIa, label: "Radar IA", icon: Satellite, group: "Pessoal" },
  { to: "/processos", label: "Execuções", icon: Orbit, group: "Sistema" },
  { to: "/performance", label: "Custos & uso", icon: Gauge, group: "Sistema" },
  { to: "/reports", label: "Relatórios", icon: FileText, group: "Sistema" },
  { to: "/settings", label: "Configurações", icon: Settings, group: "Sistema" },
];

const GROUPS = ["Comando", "Operação", "Pessoal", "Sistema"] as const;

function Navigation({ onNavigate }: { onNavigate?: () => void }) {
  const { user, logout } = useAuth();

  return (
    <div className="design-sidebar-surface flex h-full flex-col bg-slate-950">
      <div className="border-b border-slate-800 px-5 py-5">
        <div className="text-base font-bold text-cyan-300">{BRAND.shortName}</div>
        <div className="mt-1 text-xs text-slate-500">Command Center local</div>
      </div>

      <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-4" aria-label="Navegação principal">
        {GROUPS.map((group) => (
          <section key={group} aria-labelledby={`nav-${group}`}>
            <h2 id={`nav-${group}`} className="mb-2 px-3 text-xs font-semibold text-slate-600">
              {group}
            </h2>
            <div className="space-y-1">
              {NAV.filter((item) => item.group === group).map(({ to, label, icon: Icon, end }) => (
                <NavLink
                  key={to}
                  to={to}
                  end={end}
                  onClick={onNavigate}
                  className={({ isActive }) =>
                    cn(
                      "flex min-h-10 items-center gap-3 rounded-lg px-3 text-sm text-slate-400 transition-colors duration-150 hover:bg-slate-900 hover:text-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300",
                      isActive && "bg-cyan-500/10 text-cyan-200 ring-1 ring-inset ring-cyan-500/20"
                    )
                  }
                >
                  <Icon size={17} className="shrink-0" />
                  <span>{label}</span>
                </NavLink>
              ))}
            </div>
          </section>
        ))}
      </nav>

      <div className="border-t border-slate-800 p-4">
        <div className="min-w-0 px-2">
          <div className="truncate text-sm text-slate-200">{user?.name}</div>
          <div className="truncate text-xs text-slate-600">{user?.email}</div>
        </div>
        <button
          type="button"
          onClick={() => void logout()}
          className="mt-3 flex min-h-10 w-full items-center gap-2 rounded-lg px-2 text-sm text-slate-500 transition-colors duration-150 hover:bg-slate-900 hover:text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
        >
          <LogOut size={16} />
          Sair
        </button>
      </div>
    </div>
  );
}

export function AppLayout() {
  const location = useLocation();
  const navigate = useNavigate();
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 60_000 });
  const [mobileNavigation, setMobileNavigation] = useState(false);
  const isCockpit = location.pathname === ROUTES.immersive;
  const currentLabel = NAV.find((item) =>
    item.end ? location.pathname === item.to : location.pathname.startsWith(item.to)
  )?.label;

  useEffect(() => {
    setMobileNavigation(false);
  }, [location.pathname]);

  useEffect(() => {
    const query = new URLSearchParams(location.search);
    if (query.get("face") === "1" && !isCockpit) {
      navigate(ROUTES.immersive, { replace: true });
    }
  }, [isCockpit, location.search, navigate]);

  useEffect(() => {
    function toggleFace(event: KeyboardEvent) {
      const target = event.target;
      if (
        target instanceof HTMLElement &&
        (target.isContentEditable || target.matches("input, textarea, select"))
      ) {
        return;
      }
      if (event.altKey || event.ctrlKey || event.metaKey) return;
      if (event.key.toLowerCase() === "f") {
        event.preventDefault();
        navigate(isCockpit ? ROUTES.cockpit : ROUTES.immersive);
      } else if (event.key === "Escape" && isCockpit) {
        navigate(ROUTES.cockpit);
      }
    }
    window.addEventListener("keydown", toggleFace);
    return () => window.removeEventListener("keydown", toggleFace);
  }, [isCockpit, navigate]);

  return (
    <div
      className="design-shell min-h-dvh bg-slate-950 text-slate-100 lg:grid lg:grid-cols-[16rem_minmax(0,1fr)]"
      data-face-mode={isCockpit ? "on" : "off"}
    >
      <aside className="design-app-aside hidden h-dvh border-r border-slate-800 lg:sticky lg:top-0 lg:block">
        <Navigation />
      </aside>

      {mobileNavigation && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <button
            type="button"
            aria-label="Fechar navegação"
            onClick={() => setMobileNavigation(false)}
            className="absolute inset-0 bg-slate-950/80"
          />
          <aside className="relative z-50 h-dvh w-72 max-w-[85vw] border-r border-slate-800 shadow-xl">
            <button
              type="button"
              aria-label="Fechar menu"
              onClick={() => setMobileNavigation(false)}
              className="absolute right-3 top-[calc(env(safe-area-inset-top)+0.75rem)] z-50 grid size-10 place-items-center rounded-lg text-slate-400 hover:bg-slate-900 hover:text-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
            >
              <X size={19} />
            </button>
            <Navigation onNavigate={() => setMobileNavigation(false)} />
          </aside>
        </div>
      )}

      <div className="min-w-0">
        <header className="design-topbar sticky top-0 z-30 flex min-h-16 items-center justify-between gap-3 border-b border-slate-800 bg-slate-950 px-4 pt-[env(safe-area-inset-top)] sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              aria-label="Abrir navegação"
              onClick={() => setMobileNavigation(true)}
              className="grid size-10 shrink-0 place-items-center rounded-lg text-slate-400 hover:bg-slate-900 hover:text-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 lg:hidden"
            >
              <Menu size={20} />
            </button>
            <div className="min-w-0">
              <div className="truncate text-sm font-semibold text-slate-100">
                {currentLabel ?? BRAND.shortName}
              </div>
              <div className="hidden text-xs text-slate-500 sm:block">
                {new Date().toLocaleDateString("pt-BR", {
                  weekday: "long",
                  day: "numeric",
                  month: "long",
                })}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2 text-xs">
            <NavLink
              to={ROUTES.immersive}
              aria-label="Abrir FACE, modo imersivo"
              className="design-face-launch flex min-h-9 items-center gap-2 rounded-lg border border-cyan-400/20 px-3 text-cyan-200"
            >
              <Radar size={14} />
              <span className="hidden sm:inline">FACE</span>
              <kbd className="hidden font-mono text-[9px] text-cyan-300/60 md:inline">F</kbd>
            </NavLink>
            <AlertBell />
            <div className="flex min-h-9 items-center gap-2 rounded-lg border border-slate-800 px-3 text-slate-400">
              <span
                className={cn(
                  "size-2 rounded-full",
                  health.data?.status === "ok" ? "bg-emerald-400" : "bg-rose-400"
                )}
              />
              <span className="hidden sm:inline">
                {health.data?.status === "ok" ? "Sistemas online" : "Modo degradado"}
              </span>
              <span className="sm:hidden">Status</span>
            </div>
          </div>
        </header>

        <main
          className={cn(
            "design-main min-h-[calc(100dvh-4rem)] min-w-0",
            isCockpit ? "overflow-hidden" : "mx-auto w-full max-w-[112rem] p-4 sm:p-6 lg:p-8"
          )}
        >
          <Outlet />
        </main>
      </div>
    </div>
  );
}
