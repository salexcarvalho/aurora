"""Estúdio de Prompt (ADR 0027): execução de uma rodada da squad em 2 estágios.

1. Revisão em paralelo: 3 revisores `claude-sonnet-5-5` (analista, arquiteto, QA), cada um com a rubrica
   Karpathy no `--system-prompt` (opção A da spec). Revisor com erro vira `skipped`; a rodada segue com os demais.
2. Consolidação: 1 chamada `claude-opus-5-5` que escreve o prompt final e o resumo dos apontamentos.

Garantias: só `claude_cli` (assinatura; ver `llm.studio_complete`), no máximo 3 chamadas simultâneas, teto da
rodada de 240 s e cancelamento que mata os subprocessos. Eventos (`aurora_session_events`), `AuditLog`, `llm_usage`
e logs carregam só ids, hashes, tamanhos, papéis e durações: nunca o texto da descrição, do prompt ou dos apontamentos.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as db_module
from app.models import AuditLog, AuroraSession, AuroraSessionContext, AuroraSessionEvent, AuroraStudioRound, Project
from app.services import injection_guard, llm, orca_runs, studio_stream
from app.services import studio_prompts as prompts

logger = logging.getLogger(__name__)

REVIEWER_TIMEOUT_SECONDS = 90.0
CHIEF_TIMEOUT_SECONDS = 150.0
ADAPT_TIMEOUT_SECONDS = 90.0
ROUND_TIMEOUT_SECONDS = 240.0
MAX_CONCURRENT_CALLS = 3
ACTOR = "studio"
STATUS_RUNNING = "running"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"
KIND_ERROR = "error"
KIND_QUOTA = "quota"
KIND_AUTH = "auth"
KIND_TIMEOUT = "timeout"
KIND_INVALID = "invalid_output"
LLM_REVIEWER = "studio_reviewer"
LLM_CHIEF = "studio_chief"
KEY_ROUND_ID = "round_id"
KEY_ROUND_NO = "round_no"
KEY_DURATION = "duration_ms"
KEY_MODEL = "model"
ROUND_ADAPT = "corp_adapt"
ERROR_RUBRIC = "rubric_unavailable"

EVT_STARTED = "studio.round_started"
EVT_REVIEWER_STARTED = "studio.reviewer_started"
EVT_REVIEWER_FINISHED = "studio.reviewer_finished"
EVT_CONSOLIDATION = "studio.consolidation_started"
EVT_COMPLETED = "studio.round_completed"
EVT_FAILED = "studio.round_failed"
EVT_CANCELLED = "studio.round_cancelled"

_KIND_BY_CLI_ERROR = {
    "auth": KIND_AUTH,
    "not_configured": KIND_AUTH,
    "quota": KIND_QUOTA,
    "timeout": KIND_TIMEOUT,
    "invalid_output": KIND_INVALID,
}
FAILURE_MESSAGES = {
    KIND_QUOTA: "Limite da assinatura Claude atingido. Tente de novo mais tarde; nada foi executado.",
    KIND_AUTH: "Assinatura Claude não conectada. Rode `claude setup-token` e configure CLAUDE_CODE_OAUTH_TOKEN.",
    KIND_TIMEOUT: "A rodada passou do tempo limite. Tente de novo; nada foi executado.",
    KIND_INVALID: "A squad devolveu uma resposta fora do formato. Tente de novo.",
    KIND_ERROR: "A rodada falhou. Tente de novo; nada foi executado.",
    ERROR_RUBRIC: "Rubrica indisponível. Rode scripts/sync-studio-skills.sh e reinicie o backend.",
}

_tasks: dict[str, asyncio.Task[None]] = {}
_emit_lock_state: dict[str, Any] = {"loop": None, "lock": None, "sem": None}


class RoundFailure(Exception):
    """Falha controlada da rodada: `kind` está no contrato (`quota|auth|timeout|invalid_output|error`)."""

    def __init__(self, kind: str, reason: str | None = None) -> None:
        super().__init__(kind)
        self.kind = kind
        self.reason = reason


@dataclass(frozen=True)
class RoundContext:
    round_id: str
    session_id: str
    user_id: str
    round_no: int
    input_block: str
    use_speckit: bool
    corp: bool
    injection: bool
    rubric: prompts.Rubric
    adapt: bool = False
    started: float = field(default_factory=time.perf_counter)


@dataclass(frozen=True)
class ReviewerOutcome:
    role: str
    model: str
    ok: bool
    kind: str | None = None
    duration_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    items: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            KEY_MODEL: self.model,
            "ok": self.ok,
            "kind": self.kind,
            KEY_DURATION: self.duration_ms,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
        }


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _primitives() -> tuple[asyncio.Lock, asyncio.Semaphore]:
    """Lock de eventos e semáforo de chamadas, recriados quando o laço de eventos muda (testes)."""
    loop = asyncio.get_running_loop()
    if _emit_lock_state["loop"] is not loop:
        _emit_lock_state.update(loop=loop, lock=asyncio.Lock(), sem=asyncio.Semaphore(MAX_CONCURRENT_CALLS))
    return _emit_lock_state["lock"], _emit_lock_state["sem"]


def active_round_ids() -> set[str]:
    return {round_id for round_id, task in _tasks.items() if not task.done()}


def failure_message(kind: str | None, reason: str | None = None) -> str:
    return FAILURE_MESSAGES.get(reason or "") or FAILURE_MESSAGES.get(kind or KIND_ERROR, FAILURE_MESSAGES[KIND_ERROR])


# --------------------------------------------------------------------------- eventos


def add_event(db: AsyncSession, session_id: str, etype: str, payload: dict[str, Any], actor: str = ACTOR) -> None:
    db.add(AuroraSessionEvent(session_id=session_id, type=etype, payload=payload, actor=actor))


async def _emit(ctx: RoundContext, etype: str, payload: dict[str, Any]) -> None:
    lock, _ = _primitives()
    async with lock, db_module.SessionLocal() as db:
        add_event(db, ctx.session_id, etype, {KEY_ROUND_ID: ctx.round_id, **payload}, ctx.user_id)
        await db.commit()


# --------------------------------------------------------------------------- contexto


async def _load_context(round_id: str, user_id: str) -> RoundContext:
    async with db_module.SessionLocal() as db:
        rnd = await db.get(AuroraStudioRound, round_id)
        sess = await db.get(AuroraSession, rnd.session_id) if rnd else None
        if rnd is None or sess is None:
            raise RoundFailure(KIND_ERROR)
        goal = await db.scalar(
            select(AuroraSessionContext.content)
            .where(AuroraSessionContext.session_id == sess.id, AuroraSessionContext.kind == "goal")
            .order_by(AuroraSessionContext.created_at)
            .limit(1)
        )
        project = await db.get(Project, sess.project_id) if sess.project_id else None
        description = goal or ""
        texts = [description, rnd.user_instruction or "", rnd.base_prompt or ""]
        findings = injection_guard.scan("\n".join(texts))
        if findings:
            await injection_guard.audit_findings(db, user_id, "studio", findings)
        try:
            rubric = prompts.load_rubric()
        except prompts.RubricUnavailable as exc:
            raise RoundFailure(KIND_ERROR, ERROR_RUBRIC) from exc
        rules = await asyncio.to_thread(orca_runs.read_repo_rules, project.path) if project and project.path else ""
        block = prompts.build_input_block(
            description=description,
            card=prompts.project_card(project),
            base_prompt=rnd.base_prompt,
            instruction=rnd.user_instruction,
            repo_rules=rules,
        )
        return RoundContext(
            round_id=rnd.id,
            session_id=sess.id,
            user_id=user_id,
            round_no=rnd.round_no,
            input_block=block,
            use_speckit=bool(rnd.use_speckit),
            corp=prompts.is_corp(project),
            injection=bool(findings),
            rubric=rubric,
            adapt=rnd.kind == ROUND_ADAPT,
        )


# --------------------------------------------------------------------------- estágio 1


def _cli_kind(exc: llm.SubscriptionError) -> str:
    return _KIND_BY_CLI_ERROR.get(exc.kind, KIND_ERROR)


async def _call_reviewer(ctx: RoundContext, role: str) -> ReviewerOutcome:
    model = llm.STUDIO_ROLE_MODELS[LLM_REVIEWER]
    started = time.perf_counter()
    try:
        _, semaphore = _primitives()
        async with semaphore:
            result = await llm.studio_complete(
                role=LLM_REVIEWER,
                system=prompts.reviewer_system(role, ctx.rubric, corp=ctx.corp, injection=ctx.injection),
                user=ctx.input_block,
                timeout=REVIEWER_TIMEOUT_SECONDS,
                schema=prompts.REVIEW_SCHEMA,
            )
    except llm.SubscriptionError as exc:
        return ReviewerOutcome(role, model, False, _cli_kind(exc), int((time.perf_counter() - started) * 1000))
    except Exception as exc:  # um revisor nunca derruba os outros; só o tipo vai ao log
        logger.warning("studio_reviewer_failed", extra={"error_type": type(exc).__name__, "role": role})
        return ReviewerOutcome(role, model, False, KIND_ERROR, int((time.perf_counter() - started) * 1000))
    return ReviewerOutcome(
        role=role,
        model=result.model,
        ok=True,
        duration_ms=result.latency_ms,
        tokens_in=result.usage.input_tokens or 0,
        tokens_out=result.usage.output_tokens or 0,
        items=prompts.normalize_review(result.data, role),
    )


async def _run_reviewer(ctx: RoundContext, role: str) -> ReviewerOutcome:
    await _emit(ctx, EVT_REVIEWER_STARTED, {"role": role, KEY_MODEL: llm.STUDIO_ROLE_MODELS[LLM_REVIEWER]})
    outcome = await _call_reviewer(ctx, role)
    payload: dict[str, Any] = {
        "role": role,
        "ok": outcome.ok,
        KEY_DURATION: outcome.duration_ms,
        "tokens_in": outcome.tokens_in,
        "tokens_out": outcome.tokens_out,
    }
    if not outcome.ok:
        payload["kind"] = outcome.kind
    await _emit(ctx, EVT_REVIEWER_FINISHED, payload)
    return outcome


async def _review_stage(ctx: RoundContext) -> list[ReviewerOutcome]:
    outcomes = await asyncio.gather(*(_run_reviewer(ctx, role) for role in prompts.REVIEWER_ROLES))
    return list(outcomes)


# --------------------------------------------------------------------------- estágio 2


def _skipped_notes(outcomes: list[ReviewerOutcome]) -> list[str]:
    return [f"Revisor {item.role} indisponível nesta rodada ({item.kind})." for item in outcomes if not item.ok]


async def _chief_call(ctx: RoundContext, *, system: str, user: str, timeout: float) -> prompts.ChiefOutput:
    """Chamada única do Opus (consolidação ou adaptação); falha de assinatura ou de formato vira `RoundFailure`.

    O texto parcial (v3) vai só ao buffer em memória do SSE (`studio_stream`), nunca ao banco; é apagado ao fim da
    chamada, qualquer que seja o desfecho (inclusive cancelamento).
    """
    await _emit(ctx, EVT_CONSOLIDATION, {KEY_MODEL: llm.STUDIO_ROLE_MODELS[LLM_CHIEF]})
    publisher = studio_stream.open_publisher(ctx.session_id, ctx.round_id)
    try:
        result = await llm.studio_complete(
            role=LLM_CHIEF,
            system=system,
            user=user,
            timeout=timeout,
            schema=prompts.CHIEF_SCHEMA,
            on_partial=publisher.feed if publisher else None,
        )
    except llm.SubscriptionError as exc:
        raise RoundFailure(_cli_kind(exc)) from exc
    finally:
        if publisher is not None:
            publisher.close()
    try:
        return prompts.normalize_chief(result.data, use_speckit=ctx.use_speckit, corp=ctx.corp)
    except prompts.InvalidStudioOutput as exc:
        raise RoundFailure(KIND_INVALID) from exc


async def _consolidate(ctx: RoundContext, outcomes: list[ReviewerOutcome]) -> prompts.ChiefOutput:
    reviews = {item.role: item.items for item in outcomes if item.ok}
    chief = await _chief_call(
        ctx,
        system=prompts.chief_system(
            ctx.rubric, use_speckit=ctx.use_speckit, corp=ctx.corp, injection=ctx.injection
        ),
        user=prompts.chief_input(ctx.input_block, reviews),
        timeout=CHIEF_TIMEOUT_SECONDS,
    )
    return prompts.ChiefOutput(chief.prompt, chief.findings, [*chief.assumptions, *_skipped_notes(outcomes)])


async def _adapt(ctx: RoundContext) -> prompts.ChiefOutput:
    """Rodada `corp_adapt` (D-08): só o Opus, sem revisores; converte o prompt atual ao formato Corp."""
    if not ctx.corp:
        raise RoundFailure(KIND_ERROR)
    return await _chief_call(
        ctx,
        system=prompts.adapt_system(ctx.rubric, injection=ctx.injection),
        user=ctx.input_block,
        timeout=ADAPT_TIMEOUT_SECONDS,
    )


# --------------------------------------------------------------------------- desfecho


def _elapsed_ms(ctx: RoundContext) -> int:
    return int((time.perf_counter() - ctx.started) * 1000)


async def _complete(ctx: RoundContext, chief: prompts.ChiefOutput, outcomes: list[ReviewerOutcome]) -> None:
    async with db_module.SessionLocal() as db:
        rnd = await db.get(AuroraStudioRound, ctx.round_id)
        if rnd is None or rnd.status != STATUS_RUNNING:
            return
        duration = _elapsed_ms(ctx)
        digest = prompts.text_hash(chief.prompt)
        rnd.status = STATUS_COMPLETED
        rnd.prompt_text = chief.prompt
        rnd.prompt_hash = digest
        rnd.findings = {**chief.findings, "assumptions": chief.assumptions}
        rnd.reviewers = [item.as_dict() for item in outcomes]
        rnd.duration_ms = duration
        rnd.finished_at = _now()
        add_event(
            db,
            ctx.session_id,
            EVT_COMPLETED,
            {KEY_ROUND_ID: ctx.round_id, "prompt_hash": digest, KEY_DURATION: duration},
            ctx.user_id,
        )
        db.add(
            AuditLog(
                actor_user_id=ctx.user_id,
                action="aurora.studio.round_completed",
                resource=ctx.round_id,
                status="ok",
                metadata_json={KEY_ROUND_NO: ctx.round_no, "prompt_hash": digest, "prompt_len": len(chief.prompt)},
            )
        )
        await db.commit()


async def _fail(ctx: RoundContext, failure: RoundFailure, outcomes: list[ReviewerOutcome] | None = None) -> None:
    async with db_module.SessionLocal() as db:
        rnd = await db.get(AuroraStudioRound, ctx.round_id)
        if rnd is None or rnd.status != STATUS_RUNNING:
            return
        rnd.status = STATUS_FAILED
        rnd.failure_kind = failure.kind
        rnd.reviewers = [item.as_dict() for item in outcomes or []]
        rnd.duration_ms = _elapsed_ms(ctx)
        rnd.finished_at = _now()
        if failure.reason:
            rnd.skill_meta = {**(rnd.skill_meta or {}), KIND_ERROR: failure.reason}
        add_event(db, ctx.session_id, EVT_FAILED, {KEY_ROUND_ID: ctx.round_id, "kind": failure.kind}, ctx.user_id)
        db.add(
            AuditLog(
                actor_user_id=ctx.user_id,
                action="aurora.studio.round_failed",
                resource=ctx.round_id,
                status=KIND_ERROR,
                metadata_json={KEY_ROUND_NO: ctx.round_no, "kind": failure.kind},
            )
        )
        await db.commit()


def _worst_kind(outcomes: list[ReviewerOutcome]) -> str:
    kinds = [item.kind or KIND_ERROR for item in outcomes]
    for preferred in (KIND_QUOTA, KIND_AUTH, KIND_TIMEOUT):
        if preferred in kinds:
            return preferred
    return kinds[0] if kinds else KIND_ERROR


async def _run_stages(ctx: RoundContext) -> None:
    await _emit(
        ctx,
        EVT_STARTED,
        {
            KEY_ROUND_NO: ctx.round_no,
            "skill": {"name": ctx.rubric.name, "version": ctx.rubric.version, "hash": ctx.rubric.hash},
        },
    )
    if ctx.adapt:
        await _run_adaptation(ctx)
        return
    outcomes = await _review_stage(ctx)
    if not any(item.ok for item in outcomes):
        await _fail(ctx, RoundFailure(_worst_kind(outcomes)), outcomes)
        return
    try:
        chief = await _consolidate(ctx, outcomes)
    except RoundFailure as failure:
        await _fail(ctx, failure, outcomes)
        return
    await _complete(ctx, chief, outcomes)


async def _run_adaptation(ctx: RoundContext) -> None:
    try:
        chief = await _adapt(ctx)
    except RoundFailure as failure:
        await _fail(ctx, failure)
        return
    await _complete(ctx, chief, [])


async def _record_skill(ctx: RoundContext) -> None:
    async with db_module.SessionLocal() as db:
        rnd = await db.get(AuroraStudioRound, ctx.round_id)
        if rnd is not None:
            rnd.skill_meta = {
                **(rnd.skill_meta or {}),
                "name": ctx.rubric.name,
                "version": ctx.rubric.version,
                "hash": ctx.rubric.hash,
                prompts.META_CORP: ctx.corp,
            }
            await db.commit()


async def run_round(round_id: str, user_id: str) -> None:
    """Executa a rodada até o fim (ou o teto de tempo). Falha de domínio vira `round_failed`, nunca exceção."""
    ctx: RoundContext | None = None
    try:
        ctx = await _load_context(round_id, user_id)
        await _record_skill(ctx)
        async with asyncio.timeout(ROUND_TIMEOUT_SECONDS):
            await _run_stages(ctx)
    except TimeoutError:
        await _fail_safely(ctx, RoundFailure(KIND_TIMEOUT), round_id, user_id)
    except RoundFailure as failure:
        await _fail_safely(ctx, failure, round_id, user_id)
    except Exception as exc:  # a tarefa de fundo nunca propaga; só o tipo vai ao log
        logger.error("studio_round_crashed", extra={"error_type": type(exc).__name__})
        await _fail_safely(ctx, RoundFailure(KIND_ERROR), round_id, user_id)


async def _fail_safely(ctx: RoundContext | None, failure: RoundFailure, round_id: str, user_id: str) -> None:
    if ctx is None:
        async with db_module.SessionLocal() as db:
            rnd = await db.get(AuroraStudioRound, round_id)
            if rnd is None or rnd.status != STATUS_RUNNING:
                return
            rnd.status = STATUS_FAILED
            rnd.failure_kind = failure.kind
            rnd.finished_at = _now()
            if failure.reason:
                rnd.skill_meta = {**(rnd.skill_meta or {}), KIND_ERROR: failure.reason}
            add_event(db, rnd.session_id, EVT_FAILED, {KEY_ROUND_ID: round_id, "kind": failure.kind}, user_id)
            await db.commit()
        return
    await _fail(ctx, failure)


# --------------------------------------------------------------------------- controle


def schedule_round(round_id: str, user_id: str) -> None:
    """Dispara a rodada em segundo plano (a requisição já respondeu 202)."""
    task = asyncio.create_task(run_round(round_id, user_id), name=f"studio-round-{round_id}")
    _tasks[round_id] = task
    task.add_done_callback(lambda done: _tasks.pop(round_id, None) if _tasks.get(round_id) is done else None)


async def cancel_task(round_id: str) -> bool:
    """Cancela a tarefa em andamento (o `_spawn` mata o subprocesso). Devolve se havia tarefa viva."""
    task = _tasks.get(round_id)
    if task is None or task.done():
        return False
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    return True


async def wait_for_round(round_id: str) -> None:
    """Aguarda o fim da tarefa de fundo (usado pelos testes)."""
    task = _tasks.get(round_id)
    if task is not None:
        await asyncio.gather(task, return_exceptions=True)
