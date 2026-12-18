"""Estúdio de Prompt (ADR 0027), fase 3: opções, prévia e lançamento do prompt aprovado no Orca.

O Estúdio só empacota o prompt aprovado como tarefa da sessão e delega ao caminho que já existe
(`aurora_session` -> `aurora_session_exec` -> `orca_runs.dispatch_prepared`): sem subprocesso novo, sem verbo novo no
host agent. Este módulo cria a tarefa e faz o `dispatch` (registro do pacote); quem executa é o gesto humano seguinte
(`execute-approval` + `execute`, token HMAC de uso único), nunca aqui.

Prévia e lançamento se ligam por `launch_hash`: a prévia grava o evento `studio.launch_previewed` com as escolhas e o
hash; o lançamento relê o evento e recusa (`launch_stale`) se o texto aprovado mudou desde então. Eventos, `AuditLog` e
logs levam só ids, hashes, tamanhos e códigos, nunca o texto do prompt. A tarefa guarda o prompt (pacote do executor).
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import PurePosixPath
from typing import Any, Final, TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    AuroraSession,
    AuroraSessionArtifact,
    AuroraSessionContext,
    AuroraSessionEvent,
    AuroraSessionTask,
    AuroraStudioRound,
    Project,
    User,
)
from app.schemas.aurora_orchestrator import MODEL_SUBAGENT
from app.schemas.aurora_session import TaskCreate
from app.schemas.aurora_studio import (
    Delivery,
    IdeOption,
    LaunchIdes,
    LaunchOptions,
    LaunchOrcaOut,
    LaunchPreview,
    LaunchPreviewBody,
    LaunchPreviewRequest,
    LaunchProject,
    LaunchVscodeOut,
    StudioSessionDetail,
)
from app.services import aurora_session as session_svc
from app.services import aurora_session_exec as exec_svc
from app.services import auth, orca_runs, project_aliases, studio_guards, studio_sessions, studio_vscode
from app.services import studio_prompts as prompts
from app.services.project_visibility import is_curated
from app.services.studio_sessions import StudioError

KEY_PROJECT = "project_id"
KEY_HASH = "launch_hash"
KEY_TASK_ID = "task_id"
KEY_IDE = "ide"
KEY_PACKET = "packet_hash"
KEY_REASON = "reason"
CODE_NOT_EXECUTABLE = "project_not_executable"
CODE_RESTRICTED = "project_restricted"
KEY_NEW_WORKTREE = "new_worktree"
KEY_DELIVERY = "delivery"
DELIVERY_HOST: Final[Delivery] = "host"
DELIVERY_EXTENSION: Final[Delivery] = "extension"
EXTENSION_LAUNCHER = "extension"
EXTENSION_TARGET = "current_window"
IDE_ORCA = "orca"
IDE_VSCODE = "vscode"
EVT_PREVIEWED = "studio.launch_previewed"
EVT_CONFIRMED = "studio.launch_confirmed"
EVT_DENIED = "studio.launch_denied"
EVT_FAILED = "studio.launch_failed"
HTTP_FORBIDDEN = 403
HTTP_CONFLICT = 409
HTTP_UNPROCESSABLE = 422
HTTP_BAD_GATEWAY = 502
SUGGESTION_LIMIT = 5
ALIAS_MIN_CHARS = 3
EVENT_LOOKBACK = 50
CONTEXT_MAX_CHARS = 6000
FINDING_PREVIEW_ITEMS = 10
HASH_CHARS = 32
BRANCH_PATTERN = "aurora/session-<resumo>-<id>"
ORCA_RESTRICTED = "projeto restrito (R3)"
ORCA_NOT_EXECUTABLE = "projeto sem path ou branch base no catálogo"
ORCA_NO_REPO = "projeto sem repositório no Orca"
VSCODE_NO_PATH = "projeto sem path no catálogo"
VSCODE_WRONG_IDE = "Esta prévia é do VS Code; confirme em launch/vscode."
ORCA_WRONG_IDE = "Esta prévia é do Orca; confirme em launch/orca."
APPROVAL_REQUIRED = "O lançamento no VS Code exige a confirmação humana explícita (Aprovar e executar)."
WORKTREE_RESTRICTED = "Projeto restrito (R3): a Aurora não cria worktree aqui. Abra o projeto existente."
WORKTREE_NO_BASE = "projeto sem branch base no catálogo"
VSCODE_SUMMARY = (
    "Abrir {name} no VS Code{workspace} e deixar {size} caracteres no campo do Claude Code. "
    "Nada é enviado: você revisa e aperta Enter."
)
WORKTREE_SUMMARY = (
    "Criar a worktree {branch} de {name} (base {base}, sem push) e abrir o VS Code nela, deixando {size} caracteres "
    "no campo do Claude Code. Nada é enviado: você revisa e aperta Enter."
)
EXTENSION_NO_WORKTREE = (
    "A entrega pela extensão ainda não cria worktree nova. Use o painel web (Aprovar e executar) para worktree."
)
ARTIFACT_LABEL = "VS Code: {name}"
KEY_TARGET = "target"
PROHIBITIONS = (
    "Sem push, PR, merge, deploy ou exclusão.",
    "Não ler nem alterar .env, segredos, chaves ou credenciais.",
    "Worktree nova e branch própria; commits pequenos, sem tocar na branch base.",
)
EXECUTION_OFF = (
    "Execução de sessão desligada (AURORA_SESSION_EXECUTION_ENABLED). O prompt aprovado continua disponível."
)
SPECKIT_CONTEXT = f"Fluxo Spec Kit solicitado pelo usuário: {prompts.SPECKIT_SEQUENCE}."
SPECKIT_WARNING = "O prompt aprovado cita etapas Spec Kit, mas a opção não está marcada."
CORP_WARNING = (
    'O prompt aprovado não foi escrito no modo Corp. Use "Adaptar ao formato Corp" e aprove o texto '
    "adaptado, ou confirme assim mesmo."
)
FINDING_LABELS = {"gaps": "Lacunas", "risks": "Riscos", "open_questions": "Perguntas abertas"}


@dataclass(frozen=True)
class LaunchParams:
    """Escolhas do usuário que a prévia congela (vão no evento e entram no `launch_hash`)."""

    project_id: str
    ide: str
    new_worktree: bool
    use_speckit: bool
    us_id: int | None
    use_workspace: bool


@dataclass(frozen=True)
class Approved:
    sess: AuroraSession
    rnd: AuroraStudioRound

    @property
    def text(self) -> str:
        return self.rnd.approved_text or ""

    @property
    def prompt_hash(self) -> str:
        return self.rnd.approved_hash or ""


def _launch_hash(approved: Approved, params: LaunchParams) -> str:
    payload = {"session_id": approved.sess.id, "approved_hash": approved.prompt_hash, **asdict(params)}
    return prompts.text_hash(json.dumps(payload, sort_keys=True))[:HASH_CHARS]


# --------------------------------------------------------------------------- catálogo e regras


def default_ide(project: Project) -> str:
    """Regra única da spec: grupo corp -> VS Code; demais com repositório no Orca -> Orca; sem -> VS Code."""
    if prompts.is_corp(project) or not project.orca_repo:
        return IDE_VSCODE
    return IDE_ORCA


def orca_block(project: Project) -> tuple[str, str] | None:
    """`(code, motivo)` se o Orca não pode lançar este projeto; `None` se pode."""
    if orca_runs.project_is_restricted(project):
        return CODE_RESTRICTED, ORCA_RESTRICTED
    if not project.path or not project.default_branch:
        return CODE_NOT_EXECUTABLE, ORCA_NOT_EXECUTABLE
    if not project.orca_repo:
        return CODE_NOT_EXECUTABLE, ORCA_NO_REPO
    return None


def _launch_project(project: Project) -> LaunchProject:
    block = orca_block(project)
    return LaunchProject(
        id=project.id,
        name=project.name,
        group=project.project_group,
        restricted=orca_runs.project_is_restricted(project),
        default_ide=default_ide(project),  # type: ignore[arg-type]
        orca_available=block is None,
        orca_reason=block[1] if block else None,
    )


def _mentions(norm_text: str, term: str) -> bool:
    normalized = project_aliases.normalize(term)
    if len(normalized) < ALIAS_MIN_CHARS:
        return False
    return re.search(rf"(?<!\w){re.escape(normalized)}(?!\w)", norm_text) is not None


def suggest_projects(description: str, projects: list[Project]) -> list[Project]:
    """Projetos cujo nome ou alias aparece na descrição (sem acento nem caixa), os mais específicos primeiro."""
    norm_text = project_aliases.normalize(description)
    scored: list[tuple[int, Project]] = []
    for project in projects:
        terms = [project.name, *(project.aliases or [])]
        hits = [len(project_aliases.normalize(term)) for term in terms if _mentions(norm_text, term)]
        if hits:
            scored.append((max(hits), project))
    scored.sort(key=lambda pair: (-pair[0], pair[1].name))
    return [project for _, project in scored[:SUGGESTION_LIMIT]]


# --------------------------------------------------------------------------- acesso


async def _approved(db: AsyncSession, user: User, session_id: str) -> Approved:
    sess = await studio_sessions.owned_session(db, user, session_id)
    rnd = studio_sessions.latest_approved(await studio_sessions.rounds_of(db, sess.id))
    if rnd is None or not rnd.approved_text:
        raise StudioError(HTTP_CONFLICT, "not_approved", "Aprove o prompt antes de escolher o lançamento.")
    return Approved(sess=sess, rnd=rnd)


async def _goal_text(db: AsyncSession, session_id: str) -> str:
    query = select(AuroraSessionContext.content).where(
        AuroraSessionContext.session_id == session_id, AuroraSessionContext.kind == "goal"
    )
    return (await db.scalar(query.order_by(AuroraSessionContext.created_at).limit(1))) or ""


async def _project(db: AsyncSession, project_id: str) -> Project:
    project = await db.get(Project, project_id)
    if project is None:
        raise StudioError(HTTP_UNPROCESSABLE, "project_not_found", "Projeto não encontrado no catálogo.")
    return project


def _ides(project: Project | None) -> LaunchIdes:
    orca = IdeOption(available=True) if project is None else _orca_option(project)
    vscode = IdeOption(available=True) if project is None else _vscode_option(project)
    return LaunchIdes(orca=orca, vscode=vscode)


def _vscode_option(project: Project) -> IdeOption:
    """Sem override no catálogo o workspace só é detectado no host na hora de abrir (`workspace` nulo aqui)."""
    name = PurePosixPath(project.workspace).name if project.workspace else None
    return IdeOption(available=bool(project.path), reason=None if project.path else VSCODE_NO_PATH, workspace=name)


def _orca_option(project: Project) -> IdeOption:
    block = orca_block(project)
    return IdeOption(available=block is None, reason=block[1] if block else None)


async def launch_options(db: AsyncSession, user: User, session_id: str) -> LaunchOptions:
    approved = await _approved(db, user, session_id)
    everything = list((await db.execute(select(Project).order_by(Project.name))).scalars())
    # Descobertos pelo disco (D-03) e ausentes ficam fora do catálogo e das sugestões; o projeto da sessão não.
    catalog = [item for item in everything if is_curated(item)]
    current = next((item for item in everything if item.id == approved.sess.project_id), None)
    suggested = suggest_projects(await _goal_text(db, approved.sess.id), catalog)
    corp = prompts.is_corp(current)
    return LaunchOptions(
        project=_launch_project(current) if current else None,
        suggested_projects=[_launch_project(item) for item in suggested],
        projects=[_launch_project(item) for item in catalog],
        default_ide=default_ide(current) if current else None,  # type: ignore[arg-type]
        ides=_ides(current),
        requires_us_id=corp,
        us_candidates=await studio_vscode.us_candidates(db, user) if corp else [],
        execution_enabled=get_settings().aurora_session_execution_enabled,
        use_speckit=bool(approved.rnd.use_speckit) and not corp,
        approved_corp=approved_in_corp_mode(approved),
        prompt_hash=approved.prompt_hash,
    )


# --------------------------------------------------------------------------- eventos


def _event_payload(params: LaunchParams, project: Project, launch_hash: str, **extra: Any) -> dict[str, Any]:
    return {
        KEY_IDE: params.ide,
        KEY_PROJECT: project.id,
        "corp": prompts.is_corp(project),
        KEY_HASH: launch_hash,
        KEY_NEW_WORKTREE: params.new_worktree,
        "use_speckit": params.use_speckit,
        "us_id": params.us_id,
        "use_workspace": params.use_workspace,
        **extra,
    }


async def _deny(
    db: AsyncSession, user: User, approved: Approved, project: Project, code: str, message: str, status_code: int
) -> None:
    """Recusa de política: evento `studio.launch_denied` + AuditLog `denied`, depois o erro de domínio."""
    payload = {KEY_PROJECT: project.id, "corp": prompts.is_corp(project), KEY_REASON: code}
    session_svc.emit_event(db, approved.sess, EVT_DENIED, payload, user.id)
    await db.commit()
    await auth.audit(
        db,
        "aurora.studio.launch_denied",
        user,
        resource=approved.sess.id,
        status_value="denied",
        metadata=payload,
    )
    raise StudioError(status_code, code, message)


async def _find_event(db: AsyncSession, session_id: str, etype: str, launch_hash: str) -> AuroraSessionEvent | None:
    query = (
        select(AuroraSessionEvent)
        .where(AuroraSessionEvent.session_id == session_id, AuroraSessionEvent.type == etype)
        .order_by(AuroraSessionEvent.id.desc())
        .limit(EVENT_LOOKBACK)
    )
    for event in (await db.execute(query)).scalars():
        if (event.payload or {}).get(KEY_HASH) == launch_hash:
            return event
    return None


def _params_from(payload: dict[str, Any]) -> LaunchParams:
    return LaunchParams(
        project_id=str(payload.get(KEY_PROJECT) or ""),
        ide=str(payload.get(KEY_IDE) or ""),
        new_worktree=bool(payload.get(KEY_NEW_WORKTREE)),
        use_speckit=bool(payload.get("use_speckit")),
        us_id=payload.get("us_id"),
        use_workspace=bool(payload.get("use_workspace")),
    )


# --------------------------------------------------------------------------- validação comum


async def _validate_orca(db: AsyncSession, user: User, approved: Approved, params: LaunchParams) -> Project:
    """Barreiras do lançamento no Orca (spec: US-6/US-7). Qualquer recusa de política vira `launch_denied`."""
    project = await _project(db, params.project_id)
    if params.ide != IDE_ORCA:
        await _deny(db, user, approved, project, "ide_unavailable", ORCA_WRONG_IDE, HTTP_CONFLICT)
    block = orca_block(project)
    if block is not None:
        status_code = HTTP_FORBIDDEN if block[0] == CODE_RESTRICTED else HTTP_CONFLICT
        await _deny(db, user, approved, project, block[0], f"Orca indisponível: {block[1]}.", status_code)
    if not params.new_worktree:
        raise StudioError(
            HTTP_UNPROCESSABLE, "new_worktree_required", "No Orca o lançamento sempre usa uma worktree nova."
        )
    if not prompts.extract_acceptance_criteria(approved.text):
        raise StudioError(
            HTTP_UNPROCESSABLE,
            "no_acceptance_criteria",
            "O prompt aprovado precisa de ao menos um critério de aceite (lista sob 'Critérios de aceite').",
        )
    return project


async def _validate_vscode(db: AsyncSession, user: User, approved: Approved, params: LaunchParams) -> Project:
    """Barreiras do lançamento no VS Code (spec: US-8/US-9). A mensagem inicial é conferida em `_vscode_message`."""
    project = await _project(db, params.project_id)
    if params.ide != IDE_VSCODE:
        await _deny(db, user, approved, project, "ide_unavailable", VSCODE_WRONG_IDE, HTTP_CONFLICT)
    if not project.path:
        raise StudioError(HTTP_CONFLICT, CODE_NOT_EXECUTABLE, f"VS Code indisponível: {VSCODE_NO_PATH}.")
    if params.new_worktree:
        await _validate_worktree(db, user, approved, project)
    return project


async def _validate_worktree(db: AsyncSession, user: User, approved: Approved, project: Project) -> None:
    """Worktree nova no VS Code (v3): só projeto PESSOAL e com branch base. O host revalida (não confiamos só aqui)."""
    if orca_runs.project_is_restricted(project):
        await _deny(db, user, approved, project, CODE_RESTRICTED, WORKTREE_RESTRICTED, HTTP_FORBIDDEN)
    if not project.default_branch:
        raise StudioError(HTTP_CONFLICT, CODE_NOT_EXECUTABLE, f"Worktree indisponível: {WORKTREE_NO_BASE}.")


async def _worktree_branch(db: AsyncSession, approved: Approved) -> str:
    """Branch determinística da sessão (`aurora/estudio-<resumo>-<id8>`): repetir o lançamento reaproveita."""
    return studio_vscode.worktree_branch(approved.sess.id, await _goal_text(db, approved.sess.id))


def _vscode_message(approved: Approved, project: Project, params: LaunchParams) -> str:
    """Primeira mensagem do Claude Code (Corp: `/corp-work-item <ID>` + contexto); confere o tamanho."""
    message = studio_vscode.build_message(
        approved.text,
        corp=prompts.is_corp(project),
        us_id=params.us_id,
        use_speckit=params.use_speckit,
        speckit_sequence=prompts.SPECKIT_SEQUENCE,
    )
    studio_vscode.check_size(message)
    return message


async def _validate_launch(db: AsyncSession, user: User, approved: Approved, params: LaunchParams) -> Project:
    if params.ide == IDE_VSCODE:
        project = await _validate_vscode(db, user, approved, params)
        _vscode_message(approved, project, params)
        return project
    return await _validate_orca(db, user, approved, params)


def _params_of(request: LaunchPreviewRequest, corp: bool) -> LaunchParams:
    return LaunchParams(
        project_id=request.project_id,
        ide=request.ide,
        new_worktree=request.new_worktree,
        use_speckit=request.use_speckit and not corp,
        us_id=request.us_id if corp else None,
        use_workspace=request.use_workspace and request.ide == IDE_VSCODE,
    )


# --------------------------------------------------------------------------- prévia


def approved_in_corp_mode(approved: Approved) -> bool:
    """A rodada aprovada rodou com projeto Corp (rodada normal ou `corp_adapt`)."""
    return bool((approved.rnd.skill_meta or {}).get(prompts.META_CORP))


def _warnings(approved: Approved, params: LaunchParams, project: Project | None = None) -> list[str]:
    warnings: list[str] = []
    if not params.use_speckit and prompts.mentions_speckit(approved.text):
        warnings.append(SPECKIT_WARNING)
    if prompts.is_corp(project) and not approved_in_corp_mode(approved):
        warnings.append(CORP_WARNING)
    return warnings


def _workspace_hint(project: Project) -> str:
    if project.workspace:
        return f" (workspace do catálogo: {PurePosixPath(project.workspace).name})"
    return " (workspace, se houver)"


def _vscode_summary(project: Project, params: LaunchParams, size: int, branch: str) -> str:
    if params.new_worktree:
        return WORKTREE_SUMMARY.format(branch=branch, name=project.name, base=project.default_branch or "", size=size)
    workspace = _workspace_hint(project) if params.use_workspace else ""
    return VSCODE_SUMMARY.format(name=project.name, workspace=workspace, size=size)


def _vscode_prohibitions(params: LaunchParams, corp: bool) -> list[str]:
    base = studio_vscode.WORKTREE_PROHIBITIONS if params.new_worktree else studio_vscode.PROHIBITIONS
    return [*base, *([studio_vscode.CORP_PROHIBITION] if corp else [])]


def _vscode_preview_body(approved: Approved, project: Project, params: LaunchParams, branch: str) -> LaunchPreviewBody:
    corp = prompts.is_corp(project)
    message = _vscode_message(approved, project, params)
    return LaunchPreviewBody(
        summary=_vscode_summary(project, params, len(message), branch),
        project=_launch_project(project),
        ide=params.ide,  # type: ignore[arg-type]
        prompt_hash=approved.prompt_hash,
        prompt_len=len(message),
        acceptance_criteria=[],
        prohibitions=_vscode_prohibitions(params, corp),
        use_speckit=params.use_speckit,
        warnings=_warnings(approved, params, project),
        execution_enabled=get_settings().aurora_session_execution_enabled,
        command=studio_vscode.corp_command(params.us_id) if corp else None,
        use_workspace=params.use_workspace,
        us_id=params.us_id,
        base_branch=(project.default_branch or "") if params.new_worktree else "",
        branch_pattern=branch,
        new_worktree=params.new_worktree,
    )


def _preview_body(approved: Approved, project: Project, params: LaunchParams, branch: str = "") -> LaunchPreviewBody:
    if params.ide == IDE_VSCODE:
        return _vscode_preview_body(approved, project, params, branch)
    criteria = prompts.extract_acceptance_criteria(approved.text)
    base = project.default_branch or ""
    summary = (
        f"Criar uma worktree nova de {project.name} (base {base}) no Orca e rodar {MODEL_SUBAGENT} com o prompt "
        f"aprovado ({len(approved.text)} caracteres). Nada executa antes da sua confirmação."
    )
    return LaunchPreviewBody(
        summary=summary,
        project=_launch_project(project),
        ide=params.ide,  # type: ignore[arg-type]
        base_branch=base,
        branch_pattern=BRANCH_PATTERN,
        executor_model=MODEL_SUBAGENT,
        prompt_hash=approved.prompt_hash,
        prompt_len=len(approved.text),
        acceptance_criteria=criteria,
        prohibitions=list(PROHIBITIONS),
        use_speckit=params.use_speckit,
        warnings=_warnings(approved, params, project),
        execution_enabled=get_settings().aurora_session_execution_enabled,
    )


async def preview(db: AsyncSession, user: User, session_id: str, request: LaunchPreviewRequest) -> LaunchPreview:
    """Prévia sem efeito colateral sobre projeto/IDE: só grava o evento `studio.launch_previewed` (auditoria)."""
    approved = await _approved(db, user, session_id)
    project = await _project(db, request.project_id)
    params = _params_of(request, prompts.is_corp(project))
    await _validate_launch(db, user, approved, params)
    launch_hash = _launch_hash(approved, params)
    session_svc.emit_event(db, approved.sess, EVT_PREVIEWED, _event_payload(params, project, launch_hash), user.id)
    await db.commit()
    await auth.audit(
        db,
        "aurora.studio.launch_preview",
        user,
        resource=approved.sess.id,
        metadata={KEY_HASH: launch_hash, KEY_IDE: params.ide, KEY_PROJECT: project.id},
    )
    branch = await _worktree_branch(db, approved) if params.ide == IDE_VSCODE and params.new_worktree else ""
    return LaunchPreview(preview=_preview_body(approved, project, params, branch), launch_hash=launch_hash)


# --------------------------------------------------------------------------- lançamento Orca


def _findings_context(rnd: AuroraStudioRound, params: LaunchParams) -> str:
    """Resumo dos apontamentos abertos da squad (contexto mínimo do executor)."""
    stored = rnd.findings or {}
    lines: list[str] = []
    for key in prompts.FINDING_LISTS:
        items = [str(item.get("text", "")) for item in stored.get(key, []) if isinstance(item, dict)]
        if items:
            lines.append(f"{FINDING_LABELS[key]}:")
            lines.extend(f"- {text}" for text in items[:FINDING_PREVIEW_ITEMS] if text)
    if params.use_speckit:
        lines.append(SPECKIT_CONTEXT)
    return "\n".join(lines)[:CONTEXT_MAX_CHARS]


def _task_input(approved: Approved, params: LaunchParams) -> TaskCreate:
    return TaskCreate(
        objective=approved.text,
        minimal_context=_findings_context(approved.rnd, params),
        limits=prompts.extract_limits(approved.text),
        acceptance_criteria=prompts.extract_acceptance_criteria(approved.text),
        executor_model=MODEL_SUBAGENT,  # type: ignore[arg-type]
        risk="medium",
    )


async def _existing_launch(
    db: AsyncSession, approved: Approved, launch_hash: str
) -> tuple[AuroraSessionTask, str] | None:
    """Tarefa já criada para este `launch_hash` (e o hash do pacote), para repetir o lançamento sem duplicar."""
    event = await _find_event(db, approved.sess.id, EVT_CONFIRMED, launch_hash)
    payload = (event.payload or {}) if event else {}
    task = await db.get(AuroraSessionTask, payload[KEY_TASK_ID]) if payload.get(KEY_TASK_ID) else None
    return (task, str(payload.get(KEY_PACKET) or "")) if task is not None else None


async def _load_params(db: AsyncSession, approved: Approved, launch_hash: str) -> LaunchParams:
    event = await _find_event(db, approved.sess.id, EVT_PREVIEWED, launch_hash)
    if event is None:
        raise StudioError(HTTP_CONFLICT, "launch_not_previewed", "Gere a prévia do lançamento antes de confirmar.")
    params = _params_from(event.payload or {})
    if _launch_hash(approved, params) != launch_hash:
        raise StudioError(
            HTTP_CONFLICT, "launch_stale", "O prompt aprovado mudou desde a prévia. Gere a prévia de novo."
        )
    return params


async def _create_and_dispatch(
    db: AsyncSession, user: User, approved: Approved, params: LaunchParams
) -> tuple[AuroraSessionTask, dict[str, Any]]:
    """Cria a tarefa na sessão do Estúdio e despacha o pacote (só registra); falha vira `studio.launch_failed`."""
    try:
        task = await session_svc.create_task(db, user, approved.sess.id, _task_input(approved, params))
        task.worktree = exec_svc.planned_names(task)[0]
        await db.commit()
        packet = await session_svc.dispatch_task(db, user, task.id)
    except (session_svc.InvalidState, session_svc.PolicyViolation) as exc:
        code = getattr(exc, "code", "session_closed")
        session_svc.emit_event(db, approved.sess, EVT_FAILED, {KEY_REASON: code}, user.id)
        await db.commit()
        status_code = HTTP_UNPROCESSABLE if isinstance(exc, session_svc.PolicyViolation) else HTTP_CONFLICT
        raise StudioError(status_code, code, str(exc)) from exc
    return task, packet


_T = TypeVar("_T")


async def _serialized(db: AsyncSession, user: User, session_id: str, call: Callable[[], Awaitable[_T]]) -> _T:
    """Checa o dono ANTES do lock (quem não é dono nunca ocupa nem espera a fila) e serializa por sessão.

    Depois de esperar, `refresh` traz o que o lançamento anterior gravou (o objeto já estava no mapa de identidade).
    """
    sess = await studio_sessions.owned_session(db, user, session_id)
    async with studio_guards.key_lock(f"studio-launch:{session_id}"):
        await db.refresh(sess)
        return await call()


async def launch_orca(db: AsyncSession, user: User, session_id: str, launch_hash: str) -> LaunchOrcaOut:
    """Cria a tarefa e faz o `dispatch` (não executa). Idempotente por `launch_hash`: repetir devolve a tarefa.

    Lançamentos da mesma sessão são serializados (`studio_guards.key_lock`): o pedido concorrente espera o primeiro
    gravar o evento de confirmação e então cai no caminho idempotente (`reused=true`), sem criar segunda tarefa.
    """
    return await _serialized(db, user, session_id, lambda: _launch_orca(db, user, session_id, launch_hash))


async def _launch_orca(db: AsyncSession, user: User, session_id: str, launch_hash: str) -> LaunchOrcaOut:
    approved = await _approved(db, user, session_id)
    params = await _load_params(db, approved, launch_hash)
    project = await _validate_orca(db, user, approved, params)
    existing = await _existing_launch(db, approved, launch_hash)
    if existing is not None:
        return _out(existing[0], project, existing[1], reused=True)
    if not get_settings().aurora_session_execution_enabled:
        await _deny(db, user, approved, project, "execution_disabled", EXECUTION_OFF, HTTP_FORBIDDEN)
    session_svc.set_project(db, approved.sess, project.id, user.id)
    task, packet = await _create_and_dispatch(db, user, approved, params)
    payload = _event_payload(params, project, launch_hash, task_id=task.id, packet_hash=packet[KEY_PACKET])
    session_svc.emit_event(db, approved.sess, EVT_CONFIRMED, payload, user.id)
    await db.commit()
    await auth.audit(
        db,
        "aurora.studio.launch_orca",
        user,
        resource=approved.sess.id,
        metadata={KEY_TASK_ID: task.id, KEY_HASH: launch_hash, KEY_PROJECT: project.id},
    )
    return _out(task, project, packet[KEY_PACKET])


def _out(task: AuroraSessionTask, project: Project, packet_hash: str, *, reused: bool = False) -> LaunchOrcaOut:
    return LaunchOrcaOut(
        task_id=task.id,
        packet_hash=packet_hash,
        project_id=project.id,
        branch=exec_svc.planned_names(task)[1],
        reused=reused,
    )


# --------------------------------------------------------------------------- lançamento VS Code


async def _vscode_already_launched(
    db: AsyncSession, approved: Approved, launch_hash: str, delivery: Delivery
) -> dict[str, Any] | None:
    """Payload do lançamento já confirmado para este `launch_hash`, se for posterior à última prévia (duplo clique).

    Só vale evento da MESMA entrega: eventos antigos sem `delivery` são de `host`. Assim, entregar pela extensão e
    depois aprovar pelo host com o mesmo hash não devolve `reused` sem abrir o VS Code (e vice-versa).
    """
    confirmed = await _find_event(db, approved.sess.id, EVT_CONFIRMED, launch_hash)
    if confirmed is None or (confirmed.payload or {}).get(KEY_DELIVERY, DELIVERY_HOST) != delivery:
        return None
    previewed = await _find_event(db, approved.sess.id, EVT_PREVIEWED, launch_hash)
    if previewed is not None and previewed.id > confirmed.id:
        return None
    return confirmed.payload or {}


async def _record_vscode_failure(db: AsyncSession, approved: Approved, user: User, exc: StudioError) -> None:
    payload = {KEY_REASON: exc.code, "error_code": exc.extra.get("error_code")}
    session_svc.emit_event(db, approved.sess, EVT_FAILED, payload, user.id)
    await db.commit()


async def _host_open(
    db: AsyncSession, user: User, project: Project, params: LaunchParams, message: str, branch: str | None
) -> dict[str, Any]:
    """Cria a worktree (v3, só com `new_worktree`) e chama `vscode.claude.open`; devolve a evidência do último passo."""
    host_id = await studio_vscode.host_project_id(project.path or "")
    worktree: str | None = None
    if branch:
        created = await studio_vscode.add_worktree(db, user, host_id, branch)
        worktree = studio_vscode.worktree_slug(branch)
        if created.evidence.get("worktree") != worktree:
            raise StudioError(HTTP_BAD_GATEWAY, "host_failed", "O host não confirmou a worktree pedida.")
    result = await studio_vscode.open_claude(
        db,
        user,
        host_id,
        use_workspace=params.use_workspace,
        message=message,
        workspace=project.workspace,
        worktree=worktree,
    )
    return result.evidence


async def _open_in_vscode(
    db: AsyncSession, user: User, approved: Approved, project: Project, params: LaunchParams, branch: str | None
) -> dict[str, Any]:
    """Resolve o projeto no host, cria a worktree (se pedida) e abre o VS Code; falha vira `studio.launch_failed`."""
    message = _vscode_message(approved, project, params)
    try:
        return await _host_open(db, user, project, params, message, branch)
    except StudioError as exc:
        await _record_vscode_failure(db, approved, user, exc)
        raise


async def launch_vscode(
    db: AsyncSession,
    user: User,
    session_id: str,
    launch_hash: str,
    *,
    confirmed: bool,
    delivery: Delivery = DELIVERY_HOST,
) -> LaunchVscodeOut:
    """Abre o projeto no VS Code e pré-preenche o prompt (R2, aprovação assinada). Nunca envia a mensagem.

    Exige prévia (`launch_hash`), confirmação humana explícita e `AURORA_SESSION_EXECUTION_ENABLED`. Com `new_worktree`
    (v3, só projeto pessoal) cria antes a worktree `aurora/estudio-*` (`git.worktree.add`, R2) e abre o VS Code nela.
    Idempotente: repetir a confirmação sem nova prévia devolve o resultado anterior (`reused=true`) sem abrir de novo.
    Pedidos concorrentes da mesma sessão são serializados (`studio_guards.key_lock`), então o segundo vê o primeiro.

    `delivery="extension"` (spec da extensão, D-06): mesmas barreiras, mas o host agent NÃO é chamado; a resposta traz
    `launch_text` para a extensão da IDE entregar na janela atual (a confirmação humana é o modal dela).
    """
    return await _serialized(
        db,
        user,
        session_id,
        lambda: _launch_vscode(db, user, session_id, launch_hash, confirmed=confirmed, delivery=delivery),
    )


async def _launch_vscode(
    db: AsyncSession, user: User, session_id: str, launch_hash: str, *, confirmed: bool, delivery: Delivery
) -> LaunchVscodeOut:
    approved = await _approved(db, user, session_id)
    params = await _load_params(db, approved, launch_hash)
    project = await _validate_vscode(db, user, approved, params)
    message = _vscode_message(approved, project, params)
    if delivery == DELIVERY_EXTENSION:
        return await _launch_via_extension(db, user, approved, project, params, launch_hash, message, confirmed)
    return await _launch_via_host(db, user, approved, project, params, launch_hash, confirmed)


async def _require_confirmation(
    db: AsyncSession, user: User, approved: Approved, project: Project, confirmed: bool
) -> None:
    if not confirmed:
        await _deny(db, user, approved, project, "approval_required", APPROVAL_REQUIRED, HTTP_FORBIDDEN)


async def _require_execution(db: AsyncSession, user: User, approved: Approved, project: Project) -> None:
    if not get_settings().aurora_session_execution_enabled:
        await _deny(db, user, approved, project, "execution_disabled", EXECUTION_OFF, HTTP_FORBIDDEN)


async def _launch_via_host(
    db: AsyncSession,
    user: User,
    approved: Approved,
    project: Project,
    params: LaunchParams,
    launch_hash: str,
    confirmed: bool,
) -> LaunchVscodeOut:
    branch = await _worktree_branch(db, approved) if params.new_worktree else None
    await _require_confirmation(db, user, approved, project, confirmed)
    previous = await _vscode_already_launched(db, approved, launch_hash, DELIVERY_HOST)
    if previous is not None:
        return _vscode_out(project, {KEY_TARGET: previous.get(KEY_TARGET)}, branch, reused=True)
    await _require_execution(db, user, approved, project)
    evidence = await _open_in_vscode(db, user, approved, project, params, branch)
    extra = {KEY_NEW_WORKTREE: params.new_worktree}
    await _record_vscode_launch(
        db,
        user,
        approved,
        project,
        params,
        launch_hash,
        target=evidence.get(KEY_TARGET),
        delivery=DELIVERY_HOST,
        extra=extra,
    )
    return _vscode_out(project, evidence, branch)


async def _launch_via_extension(
    db: AsyncSession,
    user: User,
    approved: Approved,
    project: Project,
    params: LaunchParams,
    launch_hash: str,
    message: str,
    confirmed: bool,
) -> LaunchVscodeOut:
    """Entrega pela extensão: nada de host agent. O texto só sai com confirmação, execução ligada e prévia válida."""
    if params.new_worktree:
        raise StudioError(HTTP_UNPROCESSABLE, "extension_worktree_unsupported", EXTENSION_NO_WORKTREE)
    await _require_confirmation(db, user, approved, project, confirmed)
    await _require_execution(db, user, approved, project)
    reused = await _vscode_already_launched(db, approved, launch_hash, DELIVERY_EXTENSION) is not None
    extra = {"prompt_len": len(message)}
    if reused:
        # Reentrega do texto (ex.: a primeira falhou na IDE): sem novo evento de lançamento, mas auditada.
        await _audit_vscode(
            db, user, approved, project, launch_hash, delivery=DELIVERY_EXTENSION, extra={**extra, "reused": True}
        )
    else:
        await _record_vscode_launch(
            db,
            user,
            approved,
            project,
            params,
            launch_hash,
            target=EXTENSION_TARGET,
            delivery=DELIVERY_EXTENSION,
            extra=extra,
        )
    return LaunchVscodeOut(
        status="ok",
        launcher=EXTENSION_LAUNCHER,
        project_id=project.id,
        target=EXTENSION_TARGET,
        reused=reused,
        delivery=DELIVERY_EXTENSION,
        launch_text=message,
    )


async def _audit_vscode(
    db: AsyncSession,
    user: User,
    approved: Approved,
    project: Project,
    launch_hash: str,
    *,
    delivery: Delivery,
    extra: dict[str, Any],
    target: Any = None,
) -> None:
    """AuditLog do lançamento VS Code: só ids, hashes, tamanhos e códigos (nunca o texto)."""
    metadata = {KEY_HASH: launch_hash, KEY_PROJECT: project.id, KEY_TARGET: target, KEY_DELIVERY: delivery, **extra}
    await auth.audit(db, "aurora.studio.launch_vscode", user, resource=approved.sess.id, metadata=metadata)


async def _record_vscode_launch(
    db: AsyncSession,
    user: User,
    approved: Approved,
    project: Project,
    params: LaunchParams,
    launch_hash: str,
    *,
    target: Any,
    delivery: Delivery,
    extra: dict[str, Any],
) -> None:
    """Grava projeto da sessão, link, evento `studio.launch_confirmed` e AuditLog (comum a `host` e `extension`)."""
    session_svc.set_project(db, approved.sess, project.id, user.id)
    db.add(
        AuroraSessionArtifact(
            session_id=approved.sess.id,
            kind="link",
            label=ARTIFACT_LABEL.format(name=project.name)[:200],
            uri=studio_vscode.LAUNCHER_URI,
        )
    )
    payload = _event_payload(params, project, launch_hash, **{KEY_TARGET: target, KEY_DELIVERY: delivery})
    session_svc.emit_event(db, approved.sess, EVT_CONFIRMED, payload, user.id)
    await db.commit()
    await _audit_vscode(db, user, approved, project, launch_hash, delivery=delivery, extra=extra, target=target)


def _vscode_out(
    project: Project, evidence: dict[str, Any], branch: str | None = None, *, reused: bool = False
) -> LaunchVscodeOut:
    return LaunchVscodeOut(
        branch=branch,
        status="ok",
        launcher=str(evidence.get("launcher") or "code-cli"),
        project_id=project.id,
        target=str(evidence.get(KEY_TARGET) or "folder"),
        workspace=str(evidence["workspace"]) if evidence.get("workspace") else None,
        reused=reused,
    )


# --------------------------------------------------------------------------- leitura do estado


async def last_launch(db: AsyncSession, session_id: str) -> dict[str, Any] | None:
    query = (
        select(AuroraSessionEvent)
        .where(AuroraSessionEvent.session_id == session_id, AuroraSessionEvent.type == EVT_CONFIRMED)
        .order_by(AuroraSessionEvent.id.desc())
        .limit(1)
    )
    event = await db.scalar(query)
    if event is None:
        return None
    payload = event.payload or {}
    keys = (KEY_IDE, KEY_PROJECT, KEY_TASK_ID, KEY_HASH)
    return {**{key: payload.get(key) for key in keys}, "confirmed_at": event.created_at.isoformat()}


async def detail_with_launch(db: AsyncSession, user: User, session_id: str) -> StudioSessionDetail:
    detail = await studio_sessions.get_detail(db, user, session_id)
    detail.launch = await last_launch(db, session_id)
    return detail
