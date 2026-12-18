import { describe, expect, it } from "vitest";
import {
  applyStudioEvent,
  EMPTY_PROGRESS,
  ensureRound,
  failureText,
  findingGroups,
  latestCompletedRound,
  lengthProblem,
  markRoundCancelled,
  normalizeFinding,
  parseStudioEvent,
  PARTIAL_EVENT,
  planRetry,
  promptProblem,
  reviewerLine,
  roleLabel,
  type StudioEvent,
  type StudioProgress,
} from "./studioModel";

function event(name: string, data: Record<string, unknown>, id: number | null = null): StudioEvent {
  return { name, id, data };
}

function run(events: StudioEvent[]): StudioProgress {
  return events.reduce(applyStudioEvent, EMPTY_PROGRESS);
}

describe("applyStudioEvent", () => {
  it("acompanha revisores, consolidação e conclusão de uma rodada", () => {
    const state = run([
      event("studio.round_started", { round_id: "r1", round_no: 1 }, 1),
      event("studio.reviewer_started", { round_id: "r1", role: "arquiteto" }, 2),
      event("studio.reviewer_started", { round_id: "r1", role: "qa" }, 3),
      event(
        "studio.reviewer_finished",
        { round_id: "r1", role: "arquiteto", ok: true, duration_ms: 28000 },
        4
      ),
      event(
        "studio.reviewer_finished",
        { round_id: "r1", role: "qa", ok: false, kind: "timeout" },
        5
      ),
      event("studio.consolidation_started", { round_id: "r1" }, 6),
    ]);
    const round = state.rounds[0];
    expect(round.status).toBe("running");
    expect(round.consolidating).toBe(true);
    expect(round.reviewers.map(reviewerLine)).toEqual([
      "arquiteto concluído em 28 s",
      "QA indisponível",
    ]);

    const done = applyStudioEvent(
      state,
      event("studio.round_completed", { round_id: "r1", prompt_hash: "abc", duration_ms: 48000 }, 7)
    );
    expect(done.rounds[0]).toMatchObject({
      status: "completed",
      consolidating: false,
      promptHash: "abc",
    });
    expect(latestCompletedRound(done)?.roundId).toBe("r1");
    expect(done.lastEventId).toBe(7);
  });

  it("ignora eventos já vistos (replay) e não regride revisor concluído", () => {
    const base = run([
      event("studio.round_started", { round_id: "r1", round_no: 1 }, 1),
      event(
        "studio.reviewer_finished",
        { round_id: "r1", role: "qa", ok: true, duration_ms: 1000 },
        2
      ),
    ]);
    const replay = applyStudioEvent(
      base,
      event("studio.round_started", { round_id: "r2", round_no: 2 }, 1)
    );
    expect(replay).toBe(base);
    const late = applyStudioEvent(
      base,
      event("studio.reviewer_started", { round_id: "r1", role: "qa" })
    );
    expect(late.rounds[0].reviewers[0].status).toBe("done");
  });

  it("falha e cancelamento fecham a rodada com o motivo", () => {
    const failed = run([
      event("studio.round_started", { round_id: "r1", round_no: 1 }),
      event("studio.round_failed", { round_id: "r1", kind: "quota" }),
    ]);
    expect(failed.rounds[0]).toMatchObject({ status: "failed", failureKind: "quota" });
    expect(failureText("quota")).toMatch(/cota/);

    const unknown = run([event("studio.round_failed", { round_id: "r9", kind: "estranho" })]);
    expect(unknown.rounds[0].failureKind).toBe("error");

    const cancelled = markRoundCancelled(ensureRound(EMPTY_PROGRESS, "r1"), "r1");
    expect(cancelled.rounds[0].status).toBe("cancelled");
  });

  it("guarda o hash da aprovação e ignora eventos sem round_id", () => {
    const state = run([
      event("studio.prompt_approved", { prompt_hash: "h1" }, 3),
      event("studio.launch_previewed", { ide: "orca" }, 4),
    ]);
    expect(state.approvedHash).toBe("h1");
    expect(state.rounds).toEqual([]);
    expect(state.lastEventId).toBe(4);
  });
});

describe("texto parcial do Opus (v3)", () => {
  const started = [
    event("studio.round_started", { round_id: "r1", round_no: 1 }, 1),
    event("studio.consolidation_started", { round_id: "r1" }, 2),
  ];
  const partial = (seq: number, text: string, id: number | null = 2) =>
    event(PARTIAL_EVENT, { round_id: "r1", seq, text }, id);

  it("guarda o texto mais novo da rodada em andamento sem mexer em lastEventId", () => {
    const progress = run([...started, partial(1, "Objetivo"), partial(2, "Objetivo: exportar")]);
    expect(progress.rounds[0].partialText).toBe("Objetivo: exportar");
    expect(progress.rounds[0].partialSeq).toBe(2);
    expect(progress.lastEventId).toBe(2);
  });

  it("vale mesmo com o id herdado do parser SSE (igual ao último evento durável)", () => {
    const progress = run([...started, partial(1, "a", 2), partial(2, "ab", 2)]);
    expect(progress.rounds[0].partialText).toBe("ab");
  });

  it("ignora seq velho, rodada desconhecida e carga inválida", () => {
    const base = run([...started, partial(3, "tres")]);
    expect(applyStudioEvent(base, partial(2, "dois")).rounds[0].partialText).toBe("tres");
    expect(applyStudioEvent(base, event(PARTIAL_EVENT, { round_id: "x", seq: 9, text: "z" }))).toBe(
      base
    );
    expect(applyStudioEvent(base, event(PARTIAL_EVENT, { round_id: "r1", seq: 9 }))).toBe(base);
    expect(applyStudioEvent(base, event(PARTIAL_EVENT, { round_id: "r1", text: "t" }))).toBe(base);
  });

  it.each([
    ["conclusão", event("studio.round_completed", { round_id: "r1", prompt_hash: "h" }, 3)],
    ["falha", event("studio.round_failed", { round_id: "r1", kind: "quota" }, 3)],
    ["cancelamento", event("studio.round_cancelled", { round_id: "r1" }, 3)],
  ])("%s apaga o parcial e rodada encerrada não aceita parcial atrasado", (_name, closing) => {
    const closed = run([...started, partial(1, "texto"), closing]);
    expect(closed.rounds[0].partialText).toBeNull();
    expect(applyStudioEvent(closed, partial(5, "atrasado")).rounds[0].partialText).toBeNull();
  });

  it("marcar a rodada como cancelada localmente também apaga o parcial", () => {
    const progress = markRoundCancelled(run([...started, partial(1, "texto")]), "r1");
    expect(progress.rounds[0].partialText).toBeNull();
  });
});

describe("parseStudioEvent", () => {
  it("converte a mensagem SSE e rejeita JSON inválido", () => {
    expect(
      parseStudioEvent({ event: "studio.round_started", id: "5", data: '{"round_id":"r"}' })
    ).toEqual({
      name: "studio.round_started",
      id: 5,
      data: { round_id: "r" },
    });
    expect(parseStudioEvent({ event: "x", id: null, data: "{quebrado" })).toBeNull();
    expect(parseStudioEvent({ event: "x", id: null, data: "[1]" })).toBeNull();
  });
});

describe("apontamentos e rótulos", () => {
  it("normaliza itens em texto e em objeto (papel e regra da rubrica)", () => {
    expect(normalizeFinding("  falta critério  ")).toEqual({
      text: "falta critério",
      role: null,
      rule: null,
    });
    expect(
      normalizeFinding({ text: "risco X", role: "arquiteto", rubric_rule: "simplicidade" })
    ).toEqual({
      text: "risco X",
      role: "arquiteto",
      rule: "simplicidade",
    });
    expect(normalizeFinding({ outra: 1 })).toBeNull();
  });

  it("agrupa lacunas, riscos, perguntas e premissas", () => {
    const groups = findingGroups({
      round_no: 1,
      status: "completed",
      prompt_text: "p",
      prompt_hash: "h",
      findings: { gaps: ["g"], risks: [{ description: "r", source: "qa" }], open_questions: ["q"] },
      reviewers: [],
      assumptions: ["a"],
      duration_ms: 1,
    });
    expect(groups.gaps).toHaveLength(1);
    expect(groups.risks[0]).toMatchObject({ text: "r", role: "QA" });
    expect(groups.openQuestions[0].text).toBe("q");
    expect(groups.assumptions[0].text).toBe("a");
  });

  it("rótulos fixos em pt-BR", () => {
    expect(roleLabel("analista_requisitos")).toBe("analista de requisitos");
    expect(roleLabel("desconhecido_x")).toBe("desconhecido x");
    expect(
      reviewerLine({ role: "arquiteto", status: "running", durationMs: null, kind: null })
    ).toBe("arquiteto revisando...");
  });
});

describe("planRetry e validação do prompt", () => {
  it("escolhe a ação de 'Tentar de novo' conforme o que falhou", () => {
    const base = { roundCount: 1, hasView: false, hasStart: true, hasRevision: false };
    expect(planRetry(base)).toBe("restart");
    expect(planRetry({ ...base, hasStart: false })).toBe("reset");
    expect(planRetry({ ...base, roundCount: 2, hasView: true, hasRevision: true })).toBe("revise");
    expect(planRetry({ ...base, roundCount: 2, hasView: true })).toBe("redraft");
  });

  it("valida vazio e acima de 7000 caracteres", () => {
    expect(promptProblem("  ")).toMatch(/vazio/);
    expect(promptProblem("x".repeat(7001))).toMatch(/7000/);
    expect(promptProblem("ok")).toBeNull();
    expect(lengthProblem("")).toBeNull();
  });
});
