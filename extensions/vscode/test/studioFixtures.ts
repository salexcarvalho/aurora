// Dados e backend simulado do Estúdio para os testes da Fase 2 (sem rede, sem VS Code).
import { FakeBackend, jsonResponse } from "./helpers";
import type { FetchLike } from "../src/http";

export const SESSION_ID = "11111111-2222-3333-4444-555555555555";
export const PROMPT = "PROMPT-SENTINELA objetivo: exportar csv.\n## Critérios de aceite\n- 403 sem permissão\n";
export const LAUNCH_HASH = "abcdef0123456789abcdef0123456789";

export const summary = (over: Record<string, unknown> = {}): Record<string, unknown> => ({
  id: SESSION_ID,
  title: "Estúdio: exportar csv",
  status: "active",
  project_id: null,
  rounds: 2,
  last_round_status: "completed",
  approved: true,
  created_at: "2026-11-16T10:00:00Z",
  updated_at: "2026-11-16T11:00:00Z",
  ...over,
});

export const project = (over: Record<string, unknown> = {}): Record<string, unknown> => ({
  id: "bussola",
  name: "Bússola",
  group: "pessoal",
  restricted: false,
  default_ide: "orca",
  orca_available: true,
  orca_reason: null,
  ...over,
});

export const optionsBody = (over: Record<string, unknown> = {}): Record<string, unknown> => ({
  project: null,
  suggested_projects: [],
  projects: [project()],
  default_ide: null,
  ides: { orca: { available: true }, vscode: { available: true } },
  requires_us_id: false,
  us_candidates: [],
  execution_enabled: true,
  use_speckit: false,
  approved_corp: false,
  prompt_hash: "ph".repeat(16),
  ...over,
});

export const previewBody = (over: Record<string, unknown> = {}): Record<string, unknown> => ({
  preview: {
    summary: "Abrir Bússola no VS Code",
    project: project(),
    ide: "vscode",
    prompt_hash: "0123456789abcdef0123456789abcdef",
    prompt_len: PROMPT.length,
    acceptance_criteria: [],
    prohibitions: ["Nada é enviado: você revisa e aperta Enter."],
    use_speckit: false,
    warnings: [],
    execution_enabled: true,
    command: null,
    ...over,
  },
  launch_hash: LAUNCH_HASH,
  delivery_supported: true,
});

export const deliveryBody = (over: Record<string, unknown> = {}): Record<string, unknown> => ({
  status: "ok",
  launcher: "extension",
  project_id: "bussola",
  target: "current_window",
  workspace: null,
  reused: false,
  branch: null,
  delivery: "extension",
  launch_text: PROMPT,
  ...over,
});

export const detailBody = (over: Record<string, unknown> = {}): Record<string, unknown> => ({
  id: SESSION_ID,
  title: "Estúdio: exportar csv",
  status: "active",
  project_id: "bussola",
  created_at: "2026-11-16T10:00:00Z",
  updated_at: "2026-11-16T11:00:00Z",
  rounds: [{ id: "r1", round_no: 1, kind: "initial", status: "completed" }],
  approved: { round_id: "r1", round_no: 1, prompt_hash: "h", approved_at: "2026-11-16T10:30:00Z" },
  launch: null,
  ...over,
});

export type Handler = (body: Record<string, unknown> | undefined) => Response;

/** Backend do Estúdio por cima do FakeBackend de auth; `routes` casa "METHOD /caminho" (sem o prefixo /api/aurora/studio). */
export class FakeStudioBackend extends FakeBackend {
  readonly routes = new Map<string, Handler>();
  readonly studioCalls: Array<{ key: string; body: Record<string, unknown> | undefined; headers: Headers }> = [];

  readonly studioFetch: FetchLike = async (input, init) => {
    const url = new URL(input);
    const prefix = "/api/aurora/studio";
    if (!url.pathname.startsWith(prefix)) {
      return this.fetch(input, init);
    }
    const key = `${init?.method ?? "GET"} ${url.pathname.slice(prefix.length)}`;
    const body = typeof init?.body === "string" ? (JSON.parse(init.body) as Record<string, unknown>) : undefined;
    this.studioCalls.push({ key, body, headers: new Headers(init?.headers) });
    const handler = this.routes.get(key);
    return handler ? handler(body) : jsonResponse({ detail: "not found" }, { status: 404 });
  };

  json(key: string, body: unknown, status = 200): void {
    this.routes.set(key, () => jsonResponse(body, { status }));
  }
}
