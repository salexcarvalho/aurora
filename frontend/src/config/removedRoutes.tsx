import { Navigate, type RouteObject } from "react-router-dom";
import { ROUTES } from "./routes";

/** Caminhos das telas aposentadas na limpeza L1 (relativos à raiz autenticada). */
export const REMOVED_PATHS = [
  "briefing",
  "emails",
  "news",
  "digest",
  "squads",
  "squads/runs/:runId",
  "instagram-analyst",
  "prompt-builder",
] as const;

/** Links e favoritos antigos dessas telas caem no Cockpit em vez de quebrar. */
export const removedRoutes: RouteObject[] = REMOVED_PATHS.map((path) => ({
  path,
  element: <Navigate to={ROUTES.cockpit} replace />,
}));
