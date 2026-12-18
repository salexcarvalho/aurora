"""Estúdio de Prompt (ADR 0027): sessões, rodadas e aprovação sobre as tabelas `aurora_session*`.

Reuso máximo da sessão orquestradora: a sessão é um `AuroraSession` (isolamento por dono, 404 em sessão alheia), a
descrição é um `AuroraSessionContext(kind=goal)`, a aprovação é um `AuroraSessionDecision(status=accepted)` e a trilha
é `aurora_session_events` (append-only). Nada aqui executa projeto, worktree nem IDE (ver `studio_launch`).

Nenhum evento, `AuditLog` ou log leva texto de descrição, prompt ou apontamentos: só ids, hashes, tamanhos e modos.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as db_module
from app.models import (
    AuroraSession,
    AuroraSessionContext,
    AuroraSessionDecision,
    AuroraSessionEvent,
    AuroraStudioRound,
    Project,
    User,
)
from app.schemas.aurora_orchestrator import MODEL_ORCHESTRATOR
from app.schemas.aurora_studio import (
    PROMPT_MAX_CHARS,
    ApprovedOut,
    Findings,
    ReviewerOut,
    RoundOut,
    RoundSummary,
    SkillMeta,
    StudioApprove,
    StudioRoundCreate,
    StudioSessionCreate,
    StudioSessionDetail,
    StudioSessionSummary,
)
from app.services import auth, injection_guard, studio_retention, studio_squad
from app.services import studio_prompts as prompts
from app.services.aurora_session import SessionNotFound, emit_event, set_project

MAX_ROUNDS = 8
TITLE_PREFIX = "Estúdio: "
TITLE_MAX_CHARS = 60
SESSION_CLOSED = "closed"
STUDIO_EVENT_PREFIX = "studio."
EVT_SESSION_CREATED = "studio.session_created"
EVT_ROUND_REQUESTED = "studio.round_requested"
# Só trilha de auditoria: o SSE publica os eventos do contrato (progresso, aprovação, lançamento).
AUDIT_ONLY_EVENTS = (EVT_SESSION_CREATED, EVT_ROUND_REQUESTED)
EVENT_PAGE = 100
ORPHAN_AFTER_SECONDS = 300
ACCEPTED = "accepted"
KEY_ROUND_ID = "round_id"
HTTP_CONFLICT = 409
HTTP_UNPROCESSABLE = 422


class StudioError(Exception):
    """Erro de domínio do Estúdio, traduzido para `{code, message}` no roteador."""

    def __init__(self, status_code: int, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.extra = extra


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# --------------------------------------------------------------------------- acesso


async def owned_session(db: AsyncSession, user: User, session_id: str) -> AuroraSession:
    sess = await db.scalar(
        select(AuroraSession).where(AuroraSession.id == session_id, AuroraSession.owner_user_id == user.id)
    )
    has_rounds = sess is not None and await db.scalar(
        select(func.count()).select_from(AuroraStudioRound).where(AuroraStudioRound.session_id == sess.id)
    )
    if sess is None or not has_rounds:
        raise SessionNotFound(session_id)
    return sess


async def rounds_of(db: AsyncSession, session_id: str) -> list[AuroraStudioRound]:
    query = (
        select(AuroraStudioRound).where(AuroraStudioRound.session_id == session_id).order_by(AuroraStudioRound.round_no)
    )
    return list((await db.execute(query)).scalars())


async def _get_round(db: AsyncSession, session_id: str, round_id: str) -> AuroraStudioRound:
    rnd = await db.scalar(
        select(AuroraStudioRound).where(AuroraStudioRound.id == round_id, AuroraStudioRound.session_id == session_id)
    )
    if rnd is None:
        raise SessionNotFound(round_id)
    return rnd


async def _release_orphans(db: AsyncSession, user: User) -> None:
    """Rodadas `running` sem tarefa viva (ex.: backend reiniciado) viram `failed` em vez de travar o usuário."""
    alive = studio_squad.active_round_ids()
    query = (
        select(AuroraStudioRound, AuroraSession)
        .join(AuroraSession, AuroraSession.id == AuroraStudioRound.session_id)
        .where(AuroraSession.owner_user_id == user.id, AuroraStudioRound.status == studio_squad.STATUS_RUNNING)
    )
    for rnd, sess in (await db.execute(query)).all():
        if rnd.id in alive:
            continue
        rnd.status = studio_squad.STATUS_FAILED
        rnd.failure_kind = studio_squad.KIND_ERROR
        rnd.finished_at = _now()
        studio_squad.add_event(
            db, sess.id, studio_squad.EVT_FAILED, {KEY_ROUND_ID: rnd.id, "kind": studio_squad.KIND_ERROR}, user.id
        )
    await db.commit()


async def _ensure_idle(db: AsyncSession, user: User) -> None:
    await _release_orphans(db, user)
    running = await db.scalar(
        select(AuroraStudioRound.id)
        .join(AuroraSession, AuroraSession.id == AuroraStudioRound.session_id)
        .where(AuroraSession.owner_user_id == user.id, AuroraStudioRound.status == studio_squad.STATUS_RUNNING)
        .limit(1)
    )
    if running is not None:
        raise StudioError(HTTP_CONFLICT, "round_in_progress", "Já existe uma rodada em andamento. Aguarde ou cancele.")


# --------------------------------------------------------------------------- criação


def _new_round(
    sess: AuroraSession,
    number: int,
    *,
    instruction: str | None,
    base_prompt: str | None,
    use_speckit: bool,
    kind: str | None = None,
) -> AuroraStudioRound:
    return AuroraStudioRound(
        session_id=sess.id,
        round_no=number,
        kind=kind or ("initial" if number == 1 else "revision"),
        user_instruction=(instruction or "").strip() or None,
        base_prompt=base_prompt,
        use_speckit=use_speckit,
        status=studio_squad.STATUS_RUNNING,
        findings={},
        reviewers=[],
        skill_meta={},
    )


async def _check_project(db: AsyncSession, project_id: str | None) -> None:
    if project_id and await db.get(Project, project_id) is None:
        raise StudioError(HTTP_UNPROCESSABLE, "project_not_found", "Projeto não encontrado no catálogo.")


async def create_session(
    db: AsyncSession, user: User, data: StudioSessionCreate
) -> tuple[AuroraSession, AuroraStudioRound]:
    await _check_project(db, data.project_id)
    await _ensure_idle(db, user)
    text = data.input_text.strip()
    title = TITLE_PREFIX + injection_guard.redact_secrets(" ".join(text.split()))[:TITLE_MAX_CHARS]
    sess = AuroraSession(
        title=title,
        project_id=data.project_id,
        orchestrator_model=MODEL_ORCHESTRATOR,
        status="active",
        owner_user_id=user.id,
    )
    db.add(sess)
    await db.flush()
    db.add(AuroraSessionContext(session_id=sess.id, kind=studio_retention.GOAL_KIND, content=text, active=True))
    rnd = _new_round(sess, 1, instruction=None, base_prompt=None, use_speckit=data.use_speckit)
    db.add(rnd)
    await db.flush()
    created = {
        "project_id": data.project_id,
        "input_mode": data.input_mode,
        "input_len": len(text),
        "input_hash": _digest(text),
        "use_speckit": data.use_speckit,
    }
    emit_event(db, sess, EVT_SESSION_CREATED, created, user.id)
    await db.commit()
    await auth.audit(
        db, "aurora.studio.session_create", user, resource=sess.id, metadata={KEY_ROUND_ID: rnd.id, **created}
    )
    studio_squad.schedule_round(rnd.id, user.id)
    return sess, rnd


async def start_round(db: AsyncSession, user: User, session_id: str, data: StudioRoundCreate) -> AuroraStudioRound:
    sess = await owned_session(db, user, session_id)
    if sess.status == SESSION_CLOSED:
        raise StudioError(HTTP_CONFLICT, "session_closed", "Sessão encerrada.")
    await _ensure_idle(db, user)
    rounds = await rounds_of(db, sess.id)
    if len(rounds) >= MAX_ROUNDS:
        raise StudioError(HTTP_CONFLICT, "round_limit", f"Limite de {MAX_ROUNDS} rodadas por sessão atingido.")
    await _ensure_not_purged(db, sess.id)
    adapt = data.kind == studio_squad.ROUND_ADAPT
    if adapt:
        base, project = await _adapt_inputs(db, rounds, data)
    else:
        base, project = data.prompt_text if data.prompt_text is not None else _last_prompt(rounds), None
    rnd = _new_round(
        sess,
        len(rounds) + 1,
        instruction=data.instruction,
        base_prompt=(base or "").strip() or None,
        use_speckit=rounds[-1].use_speckit and not adapt,
        kind=studio_squad.ROUND_ADAPT if adapt else None,
    )
    db.add(rnd)
    if project is not None:
        set_project(db, sess, project.id, user.id)  # vale daqui em diante (evento session.project_set)
    await db.flush()
    sizes = {
        "round_no": rnd.round_no,
        "kind": rnd.kind,
        "instruction_len": len(rnd.user_instruction or ""),
        "base_prompt_len": len(rnd.base_prompt or ""),
    }
    emit_event(db, sess, EVT_ROUND_REQUESTED, {KEY_ROUND_ID: rnd.id, **sizes}, user.id)
    await db.commit()
    await auth.audit(db, "aurora.studio.round_start", user, resource=sess.id, metadata={KEY_ROUND_ID: rnd.id, **sizes})
    studio_squad.schedule_round(rnd.id, user.id)
    return rnd


async def _ensure_not_purged(db: AsyncSession, session_id: str) -> None:
    """Sessão cuja descrição foi removida pela retenção não gera rodada nova (faltaria o pedido original)."""
    goal = await db.scalar(
        select(AuroraSessionContext.content)
        .where(AuroraSessionContext.session_id == session_id, AuroraSessionContext.kind == studio_retention.GOAL_KIND)
        .order_by(AuroraSessionContext.created_at)
        .limit(1)
    )
    if goal == studio_retention.PURGED_MARK:
        raise StudioError(
            HTTP_CONFLICT, "session_expired", "A descrição desta sessão foi removida pela retenção. Crie uma nova."
        )


async def _adapt_inputs(
    db: AsyncSession, rounds: list[AuroraStudioRound], data: StudioRoundCreate
) -> tuple[str, Project]:
    """Projeto Corp e prompt de base da rodada `corp_adapt` (D-08)."""
    if not data.project_id:
        raise StudioError(HTTP_UNPROCESSABLE, "project_required", "Informe o projeto Corp para adaptar o prompt.")
    project = await db.get(Project, data.project_id)
    if project is None:
        raise StudioError(HTTP_UNPROCESSABLE, "project_not_found", "Projeto não encontrado no catálogo.")
    if not prompts.is_corp(project):
        raise StudioError(HTTP_UNPROCESSABLE, "project_not_corp", "A adaptação só vale para projetos Corp.")
    reference = latest_approved(rounds) or next(
        (rnd for rnd in reversed(rounds) if rnd.status == studio_squad.STATUS_COMPLETED and rnd.prompt_text), None
    )
    base = (data.prompt_text or "").strip() or (reference.approved_text or reference.prompt_text if reference else None)
    if not base:
        raise StudioError(HTTP_CONFLICT, "no_prompt_to_adapt", "Não há prompt para adaptar. Conclua uma rodada antes.")
    if reference is not None and (reference.skill_meta or {}).get(prompts.META_CORP):
        raise StudioError(HTTP_CONFLICT, "already_corp", "O prompt já foi escrito no modo Corp.")
    return base, project


def _last_prompt(rounds: list[AuroraStudioRound]) -> str | None:
    for rnd in reversed(rounds):
        if rnd.status == studio_squad.STATUS_COMPLETED and rnd.prompt_text:
            return rnd.prompt_text
    return None


# --------------------------------------------------------------------------- cancelar e aprovar


async def cancel_round(db: AsyncSession, user: User, session_id: str, round_id: str) -> AuroraStudioRound:
    sess = await owned_session(db, user, session_id)
    rnd = await _get_round(db, sess.id, round_id)
    if rnd.status != studio_squad.STATUS_RUNNING:
        raise StudioError(HTTP_CONFLICT, "round_not_running", "A rodada não está em andamento.")
    await studio_squad.cancel_task(rnd.id)
    await db.refresh(rnd)
    if rnd.status == studio_squad.STATUS_RUNNING:
        rnd.status = studio_squad.STATUS_CANCELLED
        rnd.finished_at = _now()
        rnd.duration_ms = int((_now() - _aware(rnd.created_at)).total_seconds() * 1000)
        studio_squad.add_event(
            db, sess.id, studio_squad.EVT_CANCELLED, {KEY_ROUND_ID: rnd.id, "kind": "cancelled"}, user.id
        )
        await db.commit()
    await auth.audit(db, "aurora.studio.round_cancel", user, resource=sess.id, metadata={KEY_ROUND_ID: rnd.id})
    return rnd


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def approve(db: AsyncSession, user: User, session_id: str, data: StudioApprove) -> str:
    sess = await owned_session(db, user, session_id)
    rnd = await _get_round(db, sess.id, data.round_id)
    if rnd.status != studio_squad.STATUS_COMPLETED:
        raise StudioError(
            HTTP_CONFLICT, "round_not_completed", "Só é possível aprovar o prompt de uma rodada concluída."
        )
    text = data.prompt_text.strip()
    if len(text) > PROMPT_MAX_CHARS:
        raise StudioError(
            HTTP_UNPROCESSABLE,
            "prompt_too_long",
            f"O prompt passa de {PROMPT_MAX_CHARS} caracteres.",
            limit=PROMPT_MAX_CHARS,
        )
    spans = prompts.find_secret_spans(text)
    if spans:
        positions = [{"start": start, "end": end} for start, end in spans]
        raise StudioError(
            HTTP_UNPROCESSABLE,
            "secret_detected",
            "O prompt parece conter segredo, IP ou credencial. Troque por um placeholder.",
            positions=positions,
        )
    digest = prompts.text_hash(text)
    rnd.approved_text = text
    rnd.approved_hash = digest
    rnd.approved_at = _now()
    db.add(
        AuroraSessionDecision(
            session_id=sess.id,
            title=f"Prompt v{rnd.round_no} aprovado ({digest[:12]})",
            rationale="",
            alternatives=[],
            status=ACCEPTED,
        )
    )
    emit_event(db, sess, "studio.prompt_approved", {KEY_ROUND_ID: rnd.id, "prompt_hash": digest}, user.id)
    await db.commit()
    await auth.audit(
        db,
        "aurora.studio.approve",
        user,
        resource=sess.id,
        metadata={KEY_ROUND_ID: rnd.id, "prompt_hash": digest, "prompt_len": len(text)},
    )
    return digest


# --------------------------------------------------------------------------- leitura


def _summary(rnd: AuroraStudioRound) -> RoundSummary:
    return RoundSummary(
        id=rnd.id,
        round_no=rnd.round_no,
        kind=rnd.kind,
        status=rnd.status,
        failure_kind=rnd.failure_kind,
        prompt_hash=rnd.prompt_hash,
        duration_ms=rnd.duration_ms,
        created_at=rnd.created_at,
        finished_at=rnd.finished_at,
    )


def round_out(rnd: AuroraStudioRound) -> RoundOut:
    stored = dict(rnd.findings or {})
    meta = rnd.skill_meta or {}
    skill = SkillMeta(name=meta["name"], version=meta["version"], hash=meta["hash"]) if "hash" in meta else None
    message = studio_squad.failure_message(rnd.failure_kind, meta.get("error")) if rnd.status == "failed" else None
    return RoundOut(
        **_summary(rnd).model_dump(),
        session_id=rnd.session_id,
        instruction=rnd.user_instruction,
        prompt_text=rnd.prompt_text,
        findings=Findings.model_validate({key: stored.get(key, []) for key in prompts.FINDING_LISTS}),
        reviewers=[ReviewerOut.model_validate(item) for item in rnd.reviewers or []],
        assumptions=[str(item) for item in stored.get("assumptions", [])],
        skill=skill,
        use_speckit=bool(rnd.use_speckit),
        failure_message=message,
    )


async def get_round(db: AsyncSession, user: User, session_id: str, round_id: str) -> RoundOut:
    sess = await owned_session(db, user, session_id)
    return round_out(await _get_round(db, sess.id, round_id))


def latest_approved(rounds: list[AuroraStudioRound]) -> AuroraStudioRound | None:
    """Rodada com a aprovação mais recente (o texto aprovado é o que pode ser lançado)."""
    approved_rounds = [rnd for rnd in rounds if rnd.approved_at is not None]
    return max(approved_rounds, key=lambda rnd: _aware(rnd.approved_at), default=None)


async def get_detail(db: AsyncSession, user: User, session_id: str) -> StudioSessionDetail:
    sess = await owned_session(db, user, session_id)
    rounds = await rounds_of(db, sess.id)
    latest = latest_approved(rounds)
    approved = (
        ApprovedOut(
            round_id=latest.id,
            round_no=latest.round_no,
            prompt_hash=latest.approved_hash or "",
            approved_at=latest.approved_at,
        )
        if latest is not None
        else None
    )
    return StudioSessionDetail(
        id=sess.id,
        title=sess.title,
        status=sess.status,
        project_id=sess.project_id,
        created_at=sess.created_at,
        updated_at=sess.updated_at,
        rounds=[_summary(rnd) for rnd in rounds],
        approved=approved,
    )


async def list_sessions(db: AsyncSession, user: User) -> list[StudioSessionSummary]:
    query = (
        select(AuroraSession)
        .where(
            AuroraSession.owner_user_id == user.id,
            select(AuroraStudioRound.id).where(AuroraStudioRound.session_id == AuroraSession.id).exists(),
        )
        .order_by(AuroraSession.updated_at.desc(), AuroraSession.id)
    )
    items: list[StudioSessionSummary] = []
    for sess in (await db.execute(query)).scalars():
        rounds = await rounds_of(db, sess.id)
        items.append(
            StudioSessionSummary(
                id=sess.id,
                title=sess.title,
                status=sess.status,
                project_id=sess.project_id,
                rounds=len(rounds),
                last_round_status=rounds[-1].status if rounds else None,
                approved=any(rnd.approved_at is not None for rnd in rounds),
                created_at=sess.created_at,
                updated_at=sess.updated_at,
            )
        )
    return items


# --------------------------------------------------------------------------- SSE


@dataclass(frozen=True)
class EventPage:
    events: list[AuroraSessionEvent]
    running: bool


async def events_after(session_id: str, cursor: int) -> EventPage:
    """Eventos `studio.*` com id > cursor. `running` é lido ANTES da página: desfecho e evento são atômicos."""
    async with db_module.SessionLocal() as db:
        running = bool(
            await db.scalar(
                select(AuroraStudioRound.id)
                .where(
                    AuroraStudioRound.session_id == session_id, AuroraStudioRound.status == studio_squad.STATUS_RUNNING
                )
                .limit(1)
            )
        )
        rows = await db.execute(
            select(AuroraSessionEvent)
            .where(
                AuroraSessionEvent.session_id == session_id,
                AuroraSessionEvent.id > cursor,
                AuroraSessionEvent.type.like(f"{STUDIO_EVENT_PREFIX}%"),
                AuroraSessionEvent.type.not_in(AUDIT_ONLY_EVENTS),
            )
            .order_by(AuroraSessionEvent.id)
            .limit(EVENT_PAGE)
        )
        return EventPage(events=list(rows.scalars()), running=running)


async def authorize_stream(db: AsyncSession, user: User, session_id: str) -> None:
    await owned_session(db, user, session_id)
