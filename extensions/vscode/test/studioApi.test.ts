import { describe, expect, it } from "vitest";
import { HttpClient } from "../src/http";
import {
  parseDelivery,
  parseDetail,
  parseOptions,
  parsePreview,
  parseSummary,
  StudioApi,
  StudioApiError,
  type StudioAuth,
} from "../src/studioApi";
import {
  deliveryBody,
  detailBody,
  FakeStudioBackend,
  LAUNCH_HASH,
  optionsBody,
  previewBody,
  PROMPT,
  project,
  SESSION_ID,
  summary,
} from "./studioFixtures";
import { BASE, jsonResponse } from "./helpers";

class FakeAuth implements StudioAuth {
  drops = 0;
  tokens = 0;
  async ensureAccessToken(): Promise<string> {
    this.tokens += 1;
    return `access-${this.tokens}`;
  }
  dropMemory(): void {
    this.drops += 1;
  }
}

function rig() {
  const backend = new FakeStudioBackend();
  const auth = new FakeAuth();
  const http = new HttpClient({ getBaseUrl: () => BASE, clientVersion: "0.2.0", fetchImpl: backend.studioFetch });
  return { backend, auth, api: new StudioApi(http, auth) };
}

async function failureOf(promise: Promise<unknown>): Promise<StudioApiError> {
  try {
    await promise;
  } catch (error) {
    expect(error).toBeInstanceOf(StudioApiError);
    return error as StudioApiError;
  }
  throw new Error("esperava uma falha");
}

describe("parsers", () => {
  it("resumo e detalhe viram o modelo da extensão e ignoram campos extras", () => {
    expect(parseSummary(summary({ extra: "x" })).approved).toBe(true);
    const detail = parseDetail(detailBody({ launch: { ide: "vscode", project_id: "bussola", task_id: null, launch_hash: "h", confirmed_at: "2026-11-16T12:00:00Z" } }));
    expect(detail).toMatchObject({ approved: true, approvedRound: 1, rounds: 1, lastRoundStatus: "completed" });
    expect(detail.launch).toEqual({ ide: "vscode", projectId: "bussola", confirmedAt: "2026-11-16T12:00:00Z" });
    expect(parseDetail(detailBody({ approved: null, rounds: [] }))).toMatchObject({ approved: false, lastRoundStatus: null });
  });

  it.each([
    [() => parseSummary({ id: 1 })],
    [() => parseSummary(null)],
    [() => parseDetail({ ...detailBody(), rounds: "x" })],
    [() => parseOptions({ ...optionsBody(), execution_enabled: "sim" })],
    [() => parsePreview({ ...previewBody(), launch_hash: 7 })],
  ])("resposta fora do contrato vira bad_response", (run) => {
    expect(run).toThrowError(StudioApiError);
  });

  it("opções: descarta candidatos de US com ID inválido e mantém o resto", () => {
    const options = parseOptions(
      optionsBody({
        project: project({ id: "corp", name: "Portal", group: "corp" }),
        us_candidates: [{ id: 2048, title: "Filtro" }, { id: 0, title: "zero" }, { id: 1.5, title: "x" }],
        use_speckit: true,
      }),
    );
    expect(options.currentProject?.id).toBe("corp");
    expect(options.usCandidates).toEqual([{ id: 2048, title: "Filtro" }]);
    expect(options.useSpeckit).toBe(true);
  });

  it("prévia sem delivery_supported=true é de backend incompatível", () => {
    expect(parsePreview(previewBody()).launchHash).toBe(LAUNCH_HASH);
    const old = oldBackendPreview();
    expect(() => parsePreview(old)).toThrowError(/incompatible_backend/);
    expect(() => parsePreview({ ...previewBody(), delivery_supported: false })).toThrowError(/incompatible_backend/);
    expect(() => parsePreview({ ...previewBody(), delivery_supported: "true" })).toThrowError(/incompatible_backend/);
  });

  it("entrega exige delivery=extension e launch_text (backend antigo ignora o campo)", () => {
    expect(parseDelivery(deliveryBody())).toEqual({ reused: false, launchText: PROMPT });
    expect(() => parseDelivery(deliveryBody({ delivery: "host", launch_text: null }))).toThrowError(/incompatible_backend/);
    expect(() => parseDelivery(deliveryBody({ launch_text: "" }))).toThrowError(/bad_response/);
    expect(() => parseDelivery(deliveryBody({ launch_text: null }))).toThrowError(StudioApiError);
  });
});

/** Prévia de um backend antigo: sem o campo `delivery_supported`. */
function oldBackendPreview(): Record<string, unknown> {
  const body = previewBody();
  delete body["delivery_supported"];
  return body;
}

describe("StudioApi: chamadas", () => {
  it("lista sessões com bearer e cabeçalho de cliente", async () => {
    const { api, backend } = rig();
    backend.json("GET /sessions", [summary(), summary({ id: "outra", approved: false })]);
    const sessions = await api.listSessions();
    expect(sessions.map((item) => item.approved)).toEqual([true, false]);
    const call = backend.studioCalls[0]!;
    expect(call.headers.get("authorization")).toBe("Bearer access-1");
    expect(call.headers.get("x-aurora-client")).toBe("vscode/0.2.0");
  });

  it("a prévia nunca pede worktree nem workspace e sempre é do VS Code", async () => {
    const { api, backend } = rig();
    backend.json(`POST /sessions/${SESSION_ID}/launch/preview`, previewBody());
    const preview = await api.preview(SESSION_ID, { projectId: "bussola", useSpeckit: true, usId: null });
    expect(preview).toMatchObject({ launchHash: LAUNCH_HASH, projectName: "Bússola", promptLen: PROMPT.length, command: null });
    expect(backend.studioCalls[0]!.body).toEqual({
      project_id: "bussola",
      ide: "vscode",
      new_worktree: false,
      use_speckit: true,
      us_id: null,
      use_workspace: false,
    });
  });

  it("backend antigo (prévia sem delivery_supported): recusa e nunca chega à entrega", async () => {
    const { api, backend } = rig();
    const old = oldBackendPreview();
    backend.json(`POST /sessions/${SESSION_ID}/launch/preview`, old);
    await expect(api.preview(SESSION_ID, { projectId: "bussola", useSpeckit: false, usId: null })).rejects.toMatchObject({
      code: "incompatible_backend",
    });
    expect(backend.studioCalls).toHaveLength(1);
    expect(backend.studioCalls.some((call) => call.key.includes("/launch/vscode"))).toBe(false);
  });

  it.each([0, -1, 100_000_000, 1.5, Number.NaN])("a prévia recusa us_id %s antes de qualquer chamada", async (usId) => {
    const { api, backend } = rig();
    backend.json(`POST /sessions/${SESSION_ID}/launch/preview`, previewBody());
    await expect(api.preview(SESSION_ID, { projectId: "corp", useSpeckit: false, usId })).rejects.toMatchObject({
      code: "validation",
    });
    expect(backend.studioCalls).toHaveLength(0);
  });

  it.each([1, 99_999_999])("a prévia aceita us_id %s (limites da faixa)", async (usId) => {
    const { api, backend } = rig();
    backend.json(`POST /sessions/${SESSION_ID}/launch/preview`, previewBody());
    await api.preview(SESSION_ID, { projectId: "corp", useSpeckit: false, usId });
    expect(backend.studioCalls[0]!.body).toMatchObject({ us_id: usId });
  });

  it("a entrega envia confirmed=true, delivery=extension e o hash da prévia", async () => {
    const { api, backend } = rig();
    backend.json(`POST /sessions/${SESSION_ID}/launch/vscode`, deliveryBody());
    const delivery = await api.deliver(SESSION_ID, LAUNCH_HASH);
    expect(delivery.launchText).toBe(PROMPT);
    expect(backend.studioCalls[0]!.body).toEqual({ launch_hash: LAUNCH_HASH, confirmed: true, delivery: "extension" });
  });

  it("401 com access token revogado: um refresh e uma nova tentativa", async () => {
    const { api, backend, auth } = rig();
    let hits = 0;
    backend.routes.set("GET /sessions", () => {
      hits += 1;
      return hits === 1 ? jsonResponse({ detail: "x" }, { status: 401 }) : jsonResponse([summary()]);
    });
    expect(await api.listSessions()).toHaveLength(1);
    expect(auth.drops).toBe(1);
    expect(hits).toBe(2);
  });

  it("401 persistente não entra em laço", async () => {
    const { api, backend } = rig();
    backend.json("GET /sessions", { detail: "x" }, 401);
    expect((await failureOf(api.listSessions())).code).toBe("unauthorized");
    expect(backend.studioCalls).toHaveLength(2);
  });

  it.each([
    [403, { detail: { code: "approval_required", message: "texto longo do backend" } }, "approval_required"],
    [403, { detail: "Permissão insuficiente" }, "forbidden"],
    [404, { detail: "nada" }, "not_found"],
    [422, { detail: [{ loc: ["body"] }] }, "validation"],
    [503, { detail: { code: "host_unavailable", message: "m" } }, "host_unavailable"],
    [500, "html", "server"],
    [418, { detail: { code: "Maiúscula inválida!" } }, "http_418"],
  ])("erro %s vira o código %s sem expor corpo", async (status, body, code) => {
    const { api, backend } = rig();
    backend.routes.set(`GET /sessions/${SESSION_ID}/launch-options`, () => jsonResponse(body, { status }));
    const error = await failureOf(api.launchOptions(SESSION_ID));
    expect(error.code).toBe(code);
    expect(error.status).toBe(status);
    expect(error.message).not.toContain("texto longo");
  });

  it("recusa id de sessão que não seja seguro antes de sair", async () => {
    const { api, backend } = rig();
    for (const id of ["../x", "a/b", "a%2Fb", "", "x".repeat(65), "a b"]) {
      expect((await failureOf(api.getSession(id))).code).toBe("bad_session_id");
    }
    expect(backend.studioCalls).toHaveLength(0);
  });

  it("corpo que não é JSON vira bad_response", async () => {
    const { api, backend } = rig();
    backend.routes.set("GET /sessions", () => new Response("<html>", { status: 200 }));
    expect((await failureOf(api.listSessions())).code).toBe("bad_response");
  });
});
