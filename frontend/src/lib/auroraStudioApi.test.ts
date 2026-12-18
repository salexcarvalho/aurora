import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuroraApiError } from "./auroraApi";
import { auroraStudioApi, secretSpans, studioErrorMessage } from "./auroraStudioApi";

const authorizedFetch = vi.hoisted(() => vi.fn());

vi.mock("./api", () => ({ authorizedFetch }));

function respond(body: unknown, status = 200) {
  authorizedFetch.mockResolvedValue({
    ok: status < 400,
    status,
    json: () => Promise.resolve(body),
  });
}

function lastCall() {
  const [path, init] = authorizedFetch.mock.calls[authorizedFetch.mock.calls.length - 1] as [
    string,
    RequestInit | undefined,
  ];
  return {
    path,
    method: init?.method ?? "GET",
    body: init?.body ? JSON.parse(String(init.body)) : null,
  };
}

describe("auroraStudioApi", () => {
  beforeEach(() => {
    authorizedFetch.mockReset();
    respond({});
  });

  it("cria a sessão com o corpo do contrato", async () => {
    await auroraStudioApi.createSession({
      input_text: "exportar CSV",
      input_mode: "voice",
      project_id: null,
      use_speckit: false,
    });
    expect(lastCall()).toEqual({
      path: "/aurora/studio/sessions",
      method: "POST",
      body: {
        input_text: "exportar CSV",
        input_mode: "voice",
        project_id: null,
        use_speckit: false,
      },
    });
  });

  it("rodadas, cancelamento e aprovação usam os sub-recursos da sessão", async () => {
    await auroraStudioApi.createRound("s 1", { instruction: "mais curto", prompt_text: "x" });
    expect(lastCall()).toEqual({
      path: "/aurora/studio/sessions/s%201/rounds",
      method: "POST",
      body: { instruction: "mais curto", prompt_text: "x" },
    });

    await auroraStudioApi.getRound("s1", "r1");
    expect(lastCall()).toMatchObject({
      path: "/aurora/studio/sessions/s1/rounds/r1",
      method: "GET",
    });

    await auroraStudioApi.cancelRound("s1", "r1");
    expect(lastCall()).toMatchObject({
      path: "/aurora/studio/sessions/s1/rounds/r1/cancel",
      method: "POST",
    });

    await auroraStudioApi.approve("s1", { round_id: "r1", prompt_text: "final" });
    expect(lastCall()).toEqual({
      path: "/aurora/studio/sessions/s1/approve",
      method: "POST",
      body: { round_id: "r1", prompt_text: "final" },
    });
  });

  it("lançamento: opções (GET), prévia e Orca (POST) com o corpo do contrato", async () => {
    await auroraStudioApi.launchOptions("s 1");
    expect(lastCall()).toMatchObject({
      path: "/aurora/studio/sessions/s%201/launch-options",
      method: "GET",
    });

    const body = { project_id: "p", ide: "orca", new_worktree: true, use_speckit: false } as const;
    await auroraStudioApi.launchPreview("s1", body);
    expect(lastCall()).toEqual({
      path: "/aurora/studio/sessions/s1/launch/preview",
      method: "POST",
      body,
    });

    await auroraStudioApi.launchOrca("s1", "hash123");
    expect(lastCall()).toEqual({
      path: "/aurora/studio/sessions/s1/launch/orca",
      method: "POST",
      body: { launch_hash: "hash123" },
    });
  });

  it("lança no VS Code com a confirmação humana explícita no corpo", async () => {
    await auroraStudioApi.launchVscode("s1", "hash123");
    expect(lastCall()).toEqual({
      path: "/aurora/studio/sessions/s1/launch/vscode",
      method: "POST",
      body: { launch_hash: "hash123", confirmed: true },
    });
  });

  it("expõe o caminho do SSE", () => {
    expect(auroraStudioApi.eventsPath("s1")).toBe("/aurora/studio/sessions/s1/events");
  });

  it("erro de domínio vira AuroraApiError com código", async () => {
    respond({ detail: { code: "round_in_progress", message: "ocupado" } }, 409);
    const error = await auroraStudioApi.createRound("s1", {}).catch((caught) => caught);
    expect(error).toBeInstanceOf(AuroraApiError);
    expect(error).toMatchObject({ status: 409, code: "round_in_progress" });
  });
});

describe("studioErrorMessage", () => {
  it("traduz códigos conhecidos e mantém a mensagem do backend no segredo", () => {
    expect(studioErrorMessage(new AuroraApiError("x", 409, "round_in_progress"))).toMatch(
      /rodada em andamento/
    );
    expect(
      studioErrorMessage(new AuroraApiError("posição 12 a 40", 422, "secret_detected"))
    ).toMatch(/segredo.*posição 12 a 40/);
    expect(studioErrorMessage(new AuroraApiError("x", 403))).toMatch(/permissão/);
    expect(studioErrorMessage(new Error("falhou"))).toBe("falhou");
  });
});

describe("mensagens do lançamento", () => {
  it("traduz os códigos de política do Orca", () => {
    const message = (code: string, status = 403) =>
      studioErrorMessage(new AuroraApiError("x", status, code));
    expect(message("project_restricted")).toMatch(/R3/);
    expect(message("execution_disabled")).toMatch(/desligada/);
    expect(message("no_acceptance_criteria", 422)).toMatch(/critério de aceite/);
    expect(message("launch_stale", 409)).toMatch(/Gere a prévia de novo/);
  });
});

describe("secretSpans", () => {
  const secret = (detail: unknown, code = "secret_detected") =>
    new AuroraApiError("x", 422, code, detail);

  it("lê só as posições e aplica o deslocamento dos espaços cortados", () => {
    const error = secret({
      positions: [
        { start: 3, end: 8 },
        { start: 10, end: 12 },
      ],
    });
    expect(secretSpans(error)).toEqual([
      { start: 3, end: 8 },
      { start: 10, end: 12 },
    ]);
    expect(secretSpans(error, 2)[0]).toEqual({ start: 5, end: 10 });
  });

  it("ignora erros de outro tipo e posições malformadas", () => {
    expect(secretSpans(secret({ positions: [{ start: 1, end: 5 }] }, "prompt_too_long"))).toEqual(
      []
    );
    expect(
      secretSpans(secret({ positions: [{ start: 5, end: 5 }, { start: "a" }, null] }))
    ).toEqual([]);
    expect(secretSpans(secret(null))).toEqual([]);
    expect(secretSpans(new Error("x"))).toEqual([]);
  });

  it("o AuroraApiError guarda o detail bruto vindo do backend", async () => {
    respond(
      { detail: { code: "secret_detected", message: "m", positions: [{ start: 0, end: 4 }] } },
      422
    );
    const error = await auroraStudioApi
      .approve("s1", { round_id: "r", prompt_text: "x" })
      .catch((e) => e);
    expect(secretSpans(error)).toEqual([{ start: 0, end: 4 }]);
  });
});
