import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuroraApiError, auroraApi } from "./auroraApi";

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
    ...(init?.headers ? { headers: init.headers as Record<string, string> } : {}),
  };
}

describe("auroraApi — sessões", () => {
  beforeEach(() => {
    authorizedFetch.mockReset();
    respond({});
  });

  it("decisão de aprovação usa o endpoint da tarefa", async () => {
    await auroraApi.decideSessionTask("t 1", "approved", "ok");
    expect(lastCall()).toEqual({
      path: "/aurora/sessions/tasks/t%201/decision",
      method: "POST",
      body: { decision: "approved", note: "ok" },
    });
  });

  it("dispatch e complete usam os endpoints da tarefa", async () => {
    await auroraApi.dispatchSessionTask("t1");
    expect(lastCall()).toMatchObject({
      path: "/aurora/sessions/tasks/t1/dispatch",
      method: "POST",
    });

    await auroraApi.completeSessionTask("t1", "failed");
    expect(lastCall()).toEqual({
      path: "/aurora/sessions/tasks/t1/complete",
      method: "POST",
      body: { outcome: "failed", note: "" },
    });
  });

  it("o filtro de sessões do Estúdio vira o parâmetro ?studio= (padrão sem parâmetro)", async () => {
    await auroraApi.listSessions("exclude");
    expect(lastCall()).toMatchObject({ path: "/aurora/sessions?studio=exclude", method: "GET" });

    await auroraApi.listSessions("only");
    expect(lastCall()).toMatchObject({ path: "/aurora/sessions?studio=only", method: "GET" });

    await auroraApi.listSessions("include");
    expect(lastCall()).toMatchObject({ path: "/aurora/sessions", method: "GET" });
  });

  it("listar, criar, obter e retomar usam os endpoints da sessão", async () => {
    await auroraApi.listSessions();
    expect(lastCall()).toMatchObject({ path: "/aurora/sessions", method: "GET" });

    await auroraApi.createSession({ title: "X" });
    expect(lastCall()).toEqual({ path: "/aurora/sessions", method: "POST", body: { title: "X" } });

    await auroraApi.getSession("s1");
    expect(lastCall()).toMatchObject({ path: "/aurora/sessions/s1", method: "GET" });

    await auroraApi.resumeSession("s1", true);
    expect(lastCall()).toEqual({
      path: "/aurora/sessions/s1/resume",
      method: "POST",
      body: { suggest: true },
    });
  });

  it("contexto, decisões e tarefas postam nos sub-recursos da sessão", async () => {
    await auroraApi.addSessionContext("s1", { kind: "note", content: "c" });
    expect(lastCall().path).toBe("/aurora/sessions/s1/context");

    await auroraApi.addSessionDecision("s1", { title: "t", rationale: "" });
    expect(lastCall().path).toBe("/aurora/sessions/s1/decisions");

    await auroraApi.addSessionTask("s1", {
      objective: "o",
      acceptance_criteria: ["a"],
      risk: "low",
      sensitive_actions: [],
    });
    expect(lastCall().path).toBe("/aurora/sessions/s1/tasks");
  });

  it("extrai a mensagem do erro de política (422) e o status", async () => {
    respond({ detail: { code: "approval_required", message: "Exige aprovação humana." } }, 422);
    const failure = await auroraApi.dispatchSessionTask("t1").catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(AuroraApiError);
    expect(failure).toMatchObject({ message: "Exige aprovação humana.", status: 422 });
  });

  it("usa o texto do detail em erros 409", async () => {
    respond({ detail: "Tarefa em 'done' não pode ser despachada." }, 409);
    await expect(auroraApi.dispatchSessionTask("t1")).rejects.toMatchObject({
      message: "Tarefa em 'done' não pode ser despachada.",
      status: 409,
    });
  });

  it("aprovação de execução e execução usam os endpoints da tarefa, com o token só no cabeçalho", async () => {
    await auroraApi.approveSessionTaskExecution("t1");
    expect(lastCall()).toMatchObject({
      path: "/aurora/sessions/tasks/t1/execute-approval",
      method: "POST",
    });

    await auroraApi.executeSessionTask("t1", "tok");
    expect(lastCall()).toEqual({
      path: "/aurora/sessions/tasks/t1/execute",
      method: "POST",
      body: {},
      headers: { "X-Aurora-Approval": "tok" },
    });
  });

  it("handoff, artefato e desativar contexto usam os endpoints certos", async () => {
    const handoff = {
      from_role: "executor",
      to_role: "orchestrator",
      summary: "s",
      next_steps: [],
    };
    await auroraApi.addSessionHandoff("t1", handoff);
    expect(lastCall()).toMatchObject({
      path: "/aurora/sessions/tasks/t1/handoff",
      method: "POST",
      body: handoff,
    });

    const artifact = { task_id: null, kind: "link" as const, label: "L", uri: "https://x.test" };
    await auroraApi.addSessionArtifact("s1", artifact);
    expect(lastCall()).toMatchObject({
      path: "/aurora/sessions/s1/artifacts",
      method: "POST",
      body: artifact,
    });

    await auroraApi.deactivateSessionContext("s 1", "c1");
    expect(lastCall()).toMatchObject({
      path: "/aurora/sessions/s%201/context/c1/deactivate",
      method: "POST",
    });
  });

  it("preserva o código de política (403) no erro", async () => {
    respond({ detail: { code: "execution_disabled", message: "desligada" } }, 403);
    await expect(auroraApi.executeSessionTask("t1", "tok")).rejects.toMatchObject({
      status: 403,
      code: "execution_disabled",
    });
  });
});
