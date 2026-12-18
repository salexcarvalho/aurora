import { createElement, lazy, Suspense, type ReactNode } from "react";
import { createBrowserRouter, Navigate } from "react-router-dom";
import { AppLayout } from "./components/AppLayout";
import { RequireAuth } from "./components/RequireAuth";
import { ROUTES } from "./config/routes";
import { removedRoutes } from "./config/removedRoutes";

const Hud = lazy(() => import("./pages/Hud").then((module) => ({ default: module.Hud })));
const LoginPage = lazy(() =>
  import("./pages/Login").then((module) => ({ default: module.LoginPage }))
);
const Dashboard = lazy(() =>
  import("./pages/Dashboard").then((module) => ({ default: module.Dashboard }))
);
const AgentsPage = lazy(() =>
  import("./pages/Agents").then((module) => ({ default: module.AgentsPage }))
);
const ProjectsPage = lazy(() =>
  import("./pages/Projects").then((module) => ({ default: module.ProjectsPage }))
);
const TasksPage = lazy(() =>
  import("./pages/Tasks").then((module) => ({ default: module.TasksPage }))
);
const MemoriesPage = lazy(() =>
  import("./pages/Memories").then((module) => ({ default: module.MemoriesPage }))
);
const ReportsPage = lazy(() =>
  import("./pages/Reports").then((module) => ({ default: module.ReportsPage }))
);
const SettingsPage = lazy(() =>
  import("./pages/Settings").then((module) => ({ default: module.SettingsPage }))
);
const CalendarPage = lazy(() =>
  import("./pages/Calendar").then((module) => ({ default: module.CalendarPage }))
);
const RadarIAPage = lazy(() =>
  import("./pages/RadarIA").then((module) => ({ default: module.RadarIAPage }))
);
const ProcessosPage = lazy(() =>
  import("./pages/Processos").then((module) => ({ default: module.ProcessosPage }))
);
const WeatherPage = lazy(() =>
  import("./pages/WeatherPage").then((module) => ({ default: module.WeatherPage }))
);
const PerformancePage = lazy(() =>
  import("./pages/Performance").then((module) => ({ default: module.PerformancePage }))
);

const AuroraSquadsPage = lazy(() =>
  import("./features/aurora-squads/AuroraSquadsPage").then((module) => ({
    default: module.AuroraSquadsPage,
  }))
);

const ExecucoesPage = lazy(() =>
  import("./pages/Execucoes").then((module) => ({ default: module.ExecucoesPage }))
);

const SessoesPage = lazy(() =>
  import("./pages/Sessoes").then((module) => ({ default: module.SessoesPage }))
);

function loading(element: ReactNode) {
  return (
    <Suspense
      fallback={
        <div className="min-h-[30vh] grid place-items-center text-xs uppercase tracking-[0.3em] text-sky-400">
          Carregando módulo…
        </div>
      }
    >
      {element}
    </Suspense>
  );
}

// Preview isolado do núcleo AURORA. `import.meta.env.DEV` vira `false` no build,
// então o ramo (e o chunk do OrbPreview) é eliminado da produção.
const devRoutes = import.meta.env.DEV
  ? [
      {
        path: "/dev/orb",
        element: loading(
          createElement(
            lazy(() =>
              import("./dev/OrbPreview").then((module) => ({ default: module.OrbPreview }))
            )
          )
        ),
      },
    ]
  : [];

export const router = createBrowserRouter([
  ...devRoutes,
  { path: "/login", element: loading(<LoginPage />) },
  {
    path: "/",
    element: (
      <RequireAuth>
        <AppLayout />
      </RequireAuth>
    ),
    children: [
      { index: true, element: <Navigate to={ROUTES.defaultAuthenticated} replace /> },
      { path: "dashboard", element: <Navigate to={ROUTES.cockpit} replace /> },
      { path: "cockpit", element: loading(<Dashboard />) },
      { path: "cockpit/immersive", element: loading(<Hud />) },
      ...removedRoutes,
      { path: "agents", element: loading(<AgentsPage />) },
      { path: "projects", element: loading(<ProjectsPage />) },
      { path: "tasks", element: loading(<TasksPage />) },
      { path: "memories", element: loading(<MemoriesPage />) },
      { path: "calendar", element: loading(<CalendarPage />) },
      { path: "clima", element: loading(<WeatherPage />) },
      { path: "radar-ia", element: loading(<RadarIAPage />) },
      { path: "processos", element: loading(<ProcessosPage />) },
      { path: "performance", element: loading(<PerformancePage />) },
      { path: ROUTES.experimentalSquads.slice(1), element: loading(<AuroraSquadsPage />) },
      { path: ROUTES.execucoes.slice(1), element: loading(<ExecucoesPage />) },
      { path: ROUTES.sessoes.slice(1), element: loading(<SessoesPage />) },
      { path: "reports", element: loading(<ReportsPage />) },
      { path: "settings", element: loading(<SettingsPage />) },
    ],
  },
]);
