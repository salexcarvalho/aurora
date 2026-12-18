"""Aurora · ponte chat -> plano -> aprovação -> Orca (Tarefa B).

Reúne o que o chat precisa saber do ciclo de execução, sem tocar no LLM nem no host:

- expiração da decisão (30 min a partir do pedido de aprovação), usada pelo cartão do plano,
  pela ferramenta `executar_plano` e pelo endpoint de decisão;
- plano de execução determinístico (`build_execucao`), guardado em `selection_json["execucao"]`;
- cartão do plano (`plan_card`) devolvido pelo `POST /api/aurora/chat`;
- consulta de runs do usuário (ferramenta `acompanhar_execucoes` e linha do check-in);
- mensagem de sistema na conversa quando um run muda de estado (`post_run_update`) e a
  listagem delas (`GET /api/aurora/chat/{session_id}/updates`).

Nada aqui despacha execução: quem despacha é `orca_runs.dispatch_on_approval`, só após a
decisão humana. Este módulo só importa modelos (sem ciclo com `orca_runs`/`aurora_tools`).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import AuroraConversation, AuroraMessage, AuroraPlan, OrcaRun, Project
from app.services.orca_exec import is_aurora_branch

PLAN_DECISION_TTL_MINUTES = 30
DECISION_EXPIRED_DETAIL = "decisao_expirada"
STATUS_PENDING = "pending_approval"

STATE_DONE, STATE_ASKING, STATE_ERROR = "done", "asking", "error"
ACTIVE_STATES = ("dispatched", "running", STATE_ASKING)  # espelha orca_runs.ACTIVE_STATES (há teste de paridade)
UPDATE_STATES = (STATE_DONE, STATE_ASKING, STATE_ERROR)
RUN_UPDATE_KIND = "run_update"
K_KIND, K_RUN_ID, K_RUN_STATE, K_PR_URL = "kind", "run_id", "run_state", "pr_url"
UPDATES_MAX = 50

TITLE_MAX_CHARS = 80
STEP_MAX_CHARS = 160
OBJECTIVE_MAX_CHARS = 300
FILES_MAX = 6
CARD_STEPS_MIN = 3
CARD_STEPS_MAX = 5
TAIL_LINES_ACTIVE = 5
TAIL_LINES_TERMINAL = 2
TAIL_LINE_MAX_CHARS = 90
RUNS_LIMIT = 10
PR_URL_MAX_CHARS = 200
FILE_SUFFIXES = (".py", ".ts", ".tsx", ".js", ".jsx", ".md", ".json", ".yml", ".yaml", ".toml", ".sql", ".css", ".html")
TOKEN_STRIP = "`'\",;:()[]{}<>"

STATE_HEADLINE = {
    STATE_DONE: "concluída",
    STATE_ASKING: "aguarda a sua resposta no Orca",
    STATE_ERROR: "terminou com erro — veja em Execuções",
}
DEFAULT_CRITERIA = (
    "O pedido está cumprido, restrito ao escopo pedido.",
    "Testes e lint do projeto passam, sem regressão.",
    "Entrega em branch própria com PR aberto, sem merge.",
)
GENERIC_VALIDATION = "Rodar os testes e o lint do repositório e só entregar com tudo verde."
DELIVERY_STEP = "Entrega em branch própria, com PR aberto e sem merge."
PAD_STEPS = ("Aguardar a sua aprovação antes de executar.", "Acompanhar o resultado e avisar no chat.")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _clip(text: Any, limit: int) -> str:
    flat = " ".join(str(text).replace("\x00", " ").split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def iso_z(value: datetime) -> str:
    return _aware(value).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ expiração


def decision_deadline(plan: AuroraPlan) -> datetime:
    """Limite: `AuroraApproval.requested_at` (ou `created_at`) + 30 min. Exige `plan.approval` carregado."""
    approval = plan.approval
    base = approval.requested_at if approval is not None and approval.requested_at else plan.created_at
    return _aware(base) + timedelta(minutes=PLAN_DECISION_TTL_MINUTES)


def is_expired(plan: AuroraPlan, now: datetime | None = None) -> bool:
    return (now or _now()) > decision_deadline(plan)


# ------------------------------------------------------------ plano de execução


def _safe_path(token: str) -> str | None:
    path = token.strip(TOKEN_STRIP)
    if path.rpartition(":")[2].isdigit():
        path = path.rpartition(":")[0]
    lowered = path.lower()
    if not path or len(path) > 100 or not lowered.endswith(FILE_SUFFIXES):
        return None
    if path.startswith(("/", "~")) or ".." in path or ".env" in lowered:
        return None
    return path


def likely_files(pedido: str, fontes: list[str | None]) -> list[str]:
    """Caminhos citados no pedido e arquivos-fonte das pendências (sem :linha), únicos e seguros."""
    found: list[str] = []
    for token in [*pedido.split(), *(fonte or "" for fonte in fontes)]:
        path = _safe_path(token)
        if path and path not in found:
            found.append(path)
    return found[:FILES_MAX]


def build_execucao(pedido: str, fontes: list[str | None], project: Project | None) -> dict:
    """Plano de execução sem LLM: objetivo, critérios de aceite, arquivos prováveis e validação."""
    commands = [cmd for cmd in (getattr(project, "test_cmd", None), getattr(project, "lint_cmd", None)) if cmd]
    return {
        "objetivo": _clip(pedido, OBJECTIVE_MAX_CHARS),
        "criterios_aceite": list(DEFAULT_CRITERIA),
        "arquivos_provaveis": likely_files(pedido, fontes),
        "validacao": [_clip(cmd, STEP_MAX_CHARS) for cmd in commands] or [GENERIC_VALIDATION],
    }


# ---------------------------------------------------------------------- cartão


def _fit_steps(steps: list[str]) -> list[str]:
    cleaned = [_clip(step, STEP_MAX_CHARS) for step in steps if step and step.strip()]
    for pad in PAD_STEPS:
        if len(cleaned) >= CARD_STEPS_MIN:
            break
        cleaned.append(pad)
    return cleaned[:CARD_STEPS_MAX]


def _push_steps(push: dict) -> list[str]:
    """Passos do cartão de um plano de push (V5): exatamente o que o usuário está aprovando."""
    sha = str(push.get("sha", ""))[:8]
    return _fit_steps(
        [
            f"Publicar a branch {push.get('branch', '?')} (commit {sha}) em origin.",
            "Só essa branch: sem force, sem apagar, sem tags, nunca main/master.",
            "O host reconfere o commit e as regras antes de publicar.",
        ]
    )


def _card_steps(plan: AuroraPlan) -> list[str]:
    push = (plan.selection_json or {}).get("push")
    if isinstance(push, dict):
        return _push_steps(push)
    execucao = (plan.selection_json or {}).get("execucao")
    if not isinstance(execucao, dict):
        return _fit_steps([step.title for step in plan.steps])
    criteria = execucao.get("criterios_aceite") or []
    files = execucao.get("arquivos_provaveis") or []
    validation = execucao.get("validacao") or []
    steps = [f"Objetivo: {execucao.get('objetivo', '')}", criteria[0] if criteria else ""]
    if files:
        steps.append("Arquivos prováveis: " + ", ".join(files[:3]))
    if validation:
        steps.append("Validação: " + "; ".join(validation[:2]))
    steps.append(DELIVERY_STEP)
    return _fit_steps(steps)


def _card(plan: AuroraPlan) -> dict:
    pending = plan.status == STATUS_PENDING
    return {
        "id": plan.id,
        "titulo": _clip(plan.request_text, TITLE_MAX_CHARS),
        "projeto": plan.project_id,
        "status": plan.status,
        "restricted": bool(plan.project_restricted),
        "passos": _card_steps(plan),
        "expires_at": iso_z(decision_deadline(plan)),
        "expired": pending and is_expired(plan),
    }


async def load_plan(session: AsyncSession, plan_id: str) -> AuroraPlan | None:
    query = (
        select(AuroraPlan)
        .where(AuroraPlan.id == plan_id)
        .options(selectinload(AuroraPlan.steps), selectinload(AuroraPlan.approval))
        .execution_options(populate_existing=True)
    )
    return (await session.execute(query)).scalar_one_or_none()


async def plan_card(session: AsyncSession, plan_id: str | None, user_id: str | None) -> dict | None:
    """Cartão do plano (contrato `plan` do chat). None se não existe ou não é do usuário."""
    if not plan_id:
        return None
    plan = await load_plan(session, plan_id)
    if plan is None or plan.requester_user_id != user_id:
        return None
    return _card(plan)


# ------------------------------------------------------------------------ runs


def _runs_query(user_id: str | None):
    return (
        select(OrcaRun)
        .join(AuroraPlan, AuroraPlan.id == OrcaRun.plan_id)
        .where(AuroraPlan.requester_user_id == user_id)
    )


async def count_active_runs(session: AsyncSession, user_id: str | None) -> int:
    query = (
        select(func.count(OrcaRun.id))
        .join(AuroraPlan, AuroraPlan.id == OrcaRun.plan_id)
        .where(AuroraPlan.requester_user_id == user_id, OrcaRun.state.in_(ACTIVE_STATES))
    )
    return int((await session.execute(query)).scalar_one())


def _tail(run: OrcaRun) -> list[str]:
    limit = TAIL_LINES_ACTIVE if run.state in ACTIVE_STATES else TAIL_LINES_TERMINAL
    raw = (run.last_snapshot or {}).get("tail") or []
    lines = [_clip(line, TAIL_LINE_MAX_CHARS) for line in raw if str(line).strip()]
    return lines[-limit:]


def _run_view(run: OrcaRun, names: dict[str, str]) -> dict:
    return {
        K_RUN_ID: run.id,
        "estado": run.state,
        "projeto": names.get(run.project_id or "", run.project_id),
        "branch": run.branch,
        K_PR_URL: safe_pr_url(run.pr_url),
        "ultimas_linhas": _tail(run),
    }


async def list_user_runs(session: AsyncSession, user_id: str | None, limit: int = RUNS_LIMIT) -> list[dict]:
    """Runs ativos do usuário primeiro, completados com os mais recentes (total <= `limit`)."""
    active = (
        (
            await session.execute(
                _runs_query(user_id).where(OrcaRun.state.in_(ACTIVE_STATES)).order_by(OrcaRun.created_at.desc())
            )
        )
        .scalars()
        .all()
    )[:limit]
    recent = []
    if len(active) < limit:
        recent_query = (
            _runs_query(user_id)
            .where(OrcaRun.state.not_in(ACTIVE_STATES))
            .order_by(OrcaRun.created_at.desc())
            .limit(limit - len(active))
        )
        recent = list((await session.execute(recent_query)).scalars().all())
    runs = [*active, *recent]
    ids = {run.project_id for run in runs if run.project_id}
    names: dict[str, str] = {}
    if ids:
        rows = await session.execute(select(Project.id, Project.name).where(Project.id.in_(ids)))
        names = dict(rows.all())
    return [_run_view(run, names) for run in runs]


# Estrita e linear (sem quantificadores aninhados): só PR do GitHub, owner/repo com charset restrito.
_GITHUB_PR_RE = re.compile(
    r"https://github\.com/[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9._-]{0,99}/pull/[0-9]{1,9}"
)


def safe_pr_url(url: str | None) -> str | None:
    """URL de PR do GitHub no formato estrito; qualquer outra coisa (vinda do host) é descartada."""
    if not isinstance(url, str) or len(url) > PR_URL_MAX_CHARS or not _GITHUB_PR_RE.fullmatch(url):
        return None
    return url


# --------------------------------------------------------------- run -> conversa


def _update_text(run: OrcaRun, project_name: str | None) -> str:
    where = f" do projeto {project_name}" if project_name else ""
    # Texto 100% determinístico: nenhum texto livre do host (erro, tail) entra aqui.
    text = f"Execução {run.id[:8]}{where} {STATE_HEADLINE[run.state]}."
    if is_aurora_branch(run.branch):
        text += f" Branch: {run.branch}."
    pr_url = safe_pr_url(run.pr_url)
    if run.state == STATE_DONE and pr_url:
        text += f" PR: {pr_url}"
    return text


def is_run_update(message: AuroraMessage) -> bool:
    """Mensagem de sistema `run_update` (nunca vai ao LLM como fala da Aurora)."""
    meta = message.tool_calls_json
    return isinstance(meta, dict) and meta.get(K_KIND) == RUN_UPDATE_KIND


def _is_update(message: AuroraMessage, run: OrcaRun) -> bool:
    meta = message.tool_calls_json
    return (
        isinstance(meta, dict)
        and meta.get(K_KIND) == RUN_UPDATE_KIND
        and meta.get(K_RUN_ID) == run.id
        and meta.get(K_RUN_STATE) == run.state
    )


async def post_run_update(session: AsyncSession, run: OrcaRun) -> AuroraMessage | None:
    """Mensagem de sistema (assistant) na conversa que originou o plano do run.

    Só para done/asking/error. Idempotente por (run_id, estado). None se o plano não veio de uma conversa.
    """
    if run.state not in UPDATE_STATES or run.plan_id is None:
        return None
    rows = (
        (
            await session.execute(
                select(AuroraMessage).where(AuroraMessage.plan_id == run.plan_id).order_by(AuroraMessage.id)
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return None
    conversation_id = rows[-1].conversation_id
    if any(_is_update(row, run) for row in rows if row.conversation_id == conversation_id):
        return None
    project = await session.get(Project, run.project_id) if run.project_id else None
    text = _update_text(run, project.name if project else None)
    message = AuroraMessage(
        conversation_id=conversation_id,
        role="assistant",
        content=text,
        tool_calls_json={
            K_KIND: RUN_UPDATE_KIND,
            K_RUN_ID: run.id,
            K_RUN_STATE: run.state,
            K_PR_URL: safe_pr_url(run.pr_url),
        },
        plan_id=run.plan_id,
        tokens_est=len(text) // 4 + 1,
    )
    session.add(message)
    conversation = await session.get(AuroraConversation, conversation_id)
    if conversation is not None:
        conversation.updated_at = _now()
    await session.commit()
    return message


async def list_updates(session: AsyncSession, conversation: AuroraConversation, after_id: int) -> list[dict]:
    """Mensagens `run_update` da conversa com id > `after_id` (contrato do endpoint /updates)."""
    query = (
        select(AuroraMessage)
        .where(
            AuroraMessage.conversation_id == conversation.id,
            AuroraMessage.id > after_id,
            AuroraMessage.plan_id.is_not(None),
        )
        .order_by(AuroraMessage.id)
    )
    out: list[dict] = []
    for message in (await session.execute(query)).scalars():
        meta = message.tool_calls_json
        if not isinstance(meta, dict) or meta.get(K_KIND) != RUN_UPDATE_KIND:
            continue
        out.append(
            {
                "id": message.id,
                "text": message.content,
                K_RUN_ID: meta.get(K_RUN_ID),
                K_RUN_STATE: meta.get(K_RUN_STATE),
                K_PR_URL: meta.get(K_PR_URL),
                "created_at": iso_z(message.created_at),
            }
        )
        if len(out) >= UPDATES_MAX:
            break
    return out
