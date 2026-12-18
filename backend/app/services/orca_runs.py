"""Aurora V3: execução de planos aprovados via Orca (worktree + agente) e acompanhamento.

Fluxo:
  1. `dispatch_on_approval` roda logo após a aprovação humana do plano. Se o plano tem
     passo executável (ver `blocked_reason`), monta o prompt, despacha pelo host agent
     (`desktop_host.orca_dispatch`, dentro de `approval_token.user_confirmed`: a aprovação
     humana do plano é a confirmação) e grava um `OrcaRun`. Falha do host vira run "error";
     a aprovação nunca é desfeita.
  2. `RunsDispatcher` consulta o host (`desktop_host.orca_status`, somente leitura) a cada
     `AURORA_RUNS_POLL_SECONDS` para os runs ativos e atualiza estado/snapshot/PR.

Runs de tarefa da sessão orquestradora (`aurora_session_exec`) reusam `dispatch_prepared` e o
mesmo polling; têm `session_task_id` e `plan_id` nulo (sem aviso no chat).

Passo executável (critério): plano aprovado, sem fallback humano, com `project_id` de um
projeto do catálogo que tenha `path` e `default_branch`, projeto NÃO restrito (risk
restricted / grupo corp / plano marcado restrito) e ao menos um passo de trabalho do
squad (`kind` analysis ou architecture, com `squad_id`).

Alertas (`aurora_alerts.emit`), uma linha por transição: "importante" para asking/error,
"info" para done. Dedupe por `alerted_state`: só alerta se o estado novo difere do último
estado alertado; ao voltar para "running" o campo é zerado, então asking -> running ->
asking alerta de novo. done/error são terminais. Erro do host no polling é só log
(classe da exceção), sem mudar estado nem alertar e sem registrar conteúdo do terminal.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app import db as db_module
from app.config import get_settings
from app.models import AuroraPlan, OrcaRun, Project, User
from app.services import (
    approval_token,
    aurora_alerts,
    aurora_chat_orca,
    aurora_gates,
    aurora_session,
    auth,
    desktop_host,
)

logger = logging.getLogger(__name__)

ACTIVE_STATES = ("dispatched", "running", "asking")
TERMINAL_STATES = ("done", "error")
ALERT_LEVEL = {"asking": "importante", "error": "importante", "done": "info"}
ALERT_HEADLINE = {
    "asking": "aguardando sua resposta no Orca",
    "error": "terminou com erro",
    "done": "concluído",
}
# Estado reportado pelo host -> estado do run. "unknown" (ou ausente) mantém o atual.
HOST_STATE_MAP = {
    "running": "running",
    "idle_done": "done",
    "done": "done",
    "asking": "asking",
    "error": "error",
}
WORK_KINDS = frozenset({"analysis", "architecture"})
RESTRICTED_GROUPS = frozenset({"corp"})
REPO_RULE_FILES = ("CLAUDE.md", "AGENTS.md")
REPO_RULE_MAX_CHARS = 3000
SLUG_MAX_WORDS = 5
SLUG_MAX_CHARS = 40
ERROR_REASON_MAX = 200
SNAPSHOT_TAIL_MAX = 30

FORBIDDEN_FILES = (
    "arquivos .env* e qualquer segredo, token, chave ou credencial",
    "arquivos de autenticação/segurança (ex.: services/auth.py, security_guard) sem análise prévia",
    "migrations já aplicadas, lockfiles gerados à mão e arquivos fora do escopo do objetivo",
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ critério e prompt


def is_restricted_group(group: str | None) -> bool:
    """Grupo restrito (Corp), sem diferenciar caixa nem espaços nas pontas, dos dois lados da comparação."""
    normalized = {item.lower().strip() for item in RESTRICTED_GROUPS}
    return (group or "").lower().strip() in normalized


def project_is_restricted(project: Project) -> bool:
    """Projeto restrito (risk restricted ou grupo Corp): nunca é despachado."""
    return project.risk == "restricted" or is_restricted_group(project.project_group)


class DispatchDenied(PermissionError):
    """A política negou o despacho (projeto restrito ou gate negado). Nada foi criado nem chamado."""


def policy_denial(plan: AuroraPlan, project: Project | None) -> tuple[str, list[str]] | None:
    """(motivo, gates negados) se a política nega o despacho do plano; None se não nega.

    Prevalece sobre a aprovação humana: o plano pode estar `approved` e ainda assim ser negado.
    """
    restricted = plan.project_restricted or (project is not None and project_is_restricted(project))
    gates = aurora_gates.denied_gates(plan.selection_json, restricted)
    if gates:
        return aurora_gates.denial_message(gates), gates
    if restricted:
        return "projeto restrito não é despachado", gates
    return None


def blocked_reason(plan: AuroraPlan, project: Project | None) -> str | None:
    """Motivo pelo qual o plano NÃO é executável via Orca (None = executável)."""
    if plan.status != "approved" or plan.human_fallback:
        return "plano não aprovado ou com fallback humano"
    if project is None or not project.path or not project.default_branch:
        return "plano sem projeto do catálogo (path/default_branch)"
    denial = policy_denial(plan, project)
    if denial:
        return denial[0]
    if not any(step.kind in WORK_KINDS and step.squad_id for step in plan.steps):
        return "plano sem passo de trabalho do squad"
    return None


def make_slug(text: str) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", _ascii(text).lower()).split()[:SLUG_MAX_WORDS]
    return "-".join(words)[:SLUG_MAX_CHARS].strip("-") or "tarefa"


def _ascii(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


def worktree_names(plan: AuroraPlan) -> tuple[str, str]:
    """(name, branch): nome sem barra (vira pasta) e branch `aurora/<slug>-<plan_id curto>`."""
    suffix = f"{make_slug(plan.request_text)}-{plan.id[:8]}"
    return f"aurora-{suffix}", f"aurora/{suffix}"


def read_repo_rules(repo_path: str) -> str:
    """Trechos de CLAUDE.md/AGENTS.md do repo alvo, se legíveis neste ambiente."""
    parts: list[str] = []
    for filename in REPO_RULE_FILES:
        try:
            text = (Path(repo_path) / filename).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        parts.append(f"--- {filename} ---\n{text[:REPO_RULE_MAX_CHARS].strip()}")
    return "\n\n".join(parts)


def _validation_lines(project: Project) -> list[str]:
    cmds = [cmd for cmd in (project.test_cmd, project.lint_cmd) if cmd]
    if cmds:
        return [f"- rode `{cmd}` e só entregue com tudo verde" for cmd in cmds]
    return ["- rode os testes e o lint do repositório (descubra pelos arquivos de config) e só entregue com tudo verde"]


def _execucao_lines(plan: AuroraPlan) -> tuple[list[str], list[str]]:
    """(critérios, arquivos prováveis) do `selection_json["execucao"]` criado pelo chat, se houver.

    A validação não entra aqui: `_validation_lines` já usa os comandos do projeto.
    """
    execucao = (plan.selection_json or {}).get("execucao")
    if not isinstance(execucao, dict):
        return [], []

    def items(key: str) -> list[str]:
        raw = execucao.get(key)
        return [str(item) for item in raw if str(item).strip()] if isinstance(raw, list) else []

    return items("criterios_aceite"), items("arquivos_provaveis")


def build_prompt(
    plan: AuroraPlan, project: Project, base_branch: str, branch: str, repo_rules: str | None = None
) -> str:
    """Prompt de execução enviado ao agente no Orca."""
    work_steps = [step.title for step in plan.steps if step.kind in WORK_KINDS and step.squad_id]
    sensitive = sorted({step.action_type for step in plan.steps if step.sensitive and step.action_type})
    rules = read_repo_rules(project.path or "") if repo_rules is None else repo_rules
    criteria, files = _execucao_lines(plan)
    lines = [
        f"# Tarefa aprovada pela Aurora (plano {plan.id[:8]})",
        "",
        "## Objetivo",
        plan.request_text.strip(),
        "",
        "Passos de trabalho do plano:",
        *[f"- {title}" for title in work_steps],
        "",
        "## Critérios de aceite",
        "- O objetivo acima está cumprido, restrito ao escopo pedido.",
        "- Validação obrigatória (abaixo) passa, sem regressão.",
        "- Mudanças pequenas, rastreáveis e com mensagens de commit claras.",
        *[f"- {item}" for item in criteria],
        *(["", "## Arquivos prováveis (pistas, não limite)", *[f"- {item}" for item in files]] if files else []),
        "",
        "## Arquivos proibidos (não leia o conteúdo nem altere)",
        *[f"- {item}" for item in FORBIDDEN_FILES],
        "",
        "## Validação obrigatória",
        *_validation_lines(project),
        "",
        "## Entrega",
        f"- Trabalhe na branch `{branch}` (base `{base_branch}`); commits pequenos.",
        "- Faça push da branch e abra o PR contra a base. NÃO faça merge. NÃO faça force push nem push na base.",
        "- Não publique, envie mensagens externas, faça deploy nem apague dados.",
    ]
    if sensitive:
        lines.append(f"- Ações sensíveis NÃO autorizadas nesta execução: {', '.join(sensitive)}.")
    lines += [
        "- Se precisar de decisão minha, pergunte e aguarde em vez de supor.",
        "",
        "## Regras do repositório",
        "Leia o CLAUDE.md e o AGENTS.md da raiz antes de começar e siga-os.",
    ]
    if rules:
        lines += ["", rules]
    return "\n".join(lines)


# ------------------------------------------------------------------ despacho na aprovação


def _run_snapshot_error(reason: str) -> dict:
    return {"tail": [], "ahead": None, "dirty_count": None, "checked_at": _now().isoformat(), "error": reason}


async def _call_dispatch(project: Project, name: str, branch: str, prompt: str, model: str | None = None) -> dict:
    settings = get_settings()
    with approval_token.user_confirmed("orca-dispatch"):
        return await desktop_host.orca_dispatch(
            repo_path=project.path or "",
            name=name,
            base_branch=project.default_branch or "",
            branch=branch,
            prompt=prompt,
            model=model or settings.aurora_runs_model,
            effort=settings.aurora_runs_effort,
        )


async def dispatch_on_approval(session: AsyncSession, plan_id: str, user: User | None = None) -> OrcaRun | None:
    """Despacha o plano recém-aprovado. Devolve o run, ou None se o plano não é executável.

    Nunca levanta por falha do host: registra run "error" com o motivo no snapshot.
    """
    query = (
        select(AuroraPlan)
        .where(AuroraPlan.id == plan_id)
        .options(selectinload(AuroraPlan.steps))
        .execution_options(populate_existing=True)
    )
    plan = (await session.execute(query)).scalar_one_or_none()
    if plan is None:
        return None
    project = await session.get(Project, plan.project_id) if plan.project_id else None
    denial = policy_denial(plan, project)
    if denial:  # deny vence a aprovação humana: nada de run nem de chamada ao host
        await _audit_denied(session, plan, user, denial)
        return None
    if blocked_reason(plan, project) or project is None:
        return None
    name, branch = worktree_names(plan)
    prompt = build_prompt(plan, project, project.default_branch or "", branch)
    return await dispatch_prepared(
        session, project=project, name=name, branch=branch, prompt=prompt, user=user, plan_id=plan.id
    )


async def _audit_denied(
    session: AsyncSession, plan: AuroraPlan, user: User | None, denial: tuple[str, list[str]]
) -> None:
    reason, gates = denial
    await auth.audit(
        session,
        "aurora.run.dispatch_denied",
        user,
        resource=plan.id,
        status_value="denied",
        metadata={"reason": reason, "gates": gates, "project_id": plan.project_id},
    )


async def dispatch_prepared(
    session: AsyncSession,
    *,
    project: Project,
    name: str,
    branch: str,
    prompt: str,
    user: User | None = None,
    plan_id: str | None = None,
    session_task_id: str | None = None,
    model: str | None = None,
) -> OrcaRun:
    """Único caminho de despacho ao Orca: cria a worktree/agente pelo host e grava o `OrcaRun`.

    O chamador já validou a aprovação humana e o projeto (não restrito, com path/branch base).
    `model` omitido usa `AURORA_RUNS_MODEL`. Nunca levanta por falha do host: run "error".
    Projeto restrito é a última barreira: levanta `DispatchDenied` ANTES de criar run ou chamar o host.
    """
    if project_is_restricted(project):
        raise DispatchDenied("projeto restrito não é despachado")
    run = OrcaRun(
        plan_id=plan_id, session_task_id=session_task_id, project_id=project.id, branch=branch, state="dispatched"
    )
    try:
        result = await _call_dispatch(project, name, branch, prompt, model)
        run.worktree_path = str(result["worktree_path"])
        run.branch = str(result.get("branch") or branch)
    except (desktop_host.DesktopHostError, KeyError, TypeError, OSError) as exc:
        logger.warning("orca_dispatch_failed", extra={"plan_id": plan_id, "error": exc.__class__.__name__})
        run.state = "error"
        run.finished_at = _now()
        run.alerted_state = "error"
        run.last_snapshot = _run_snapshot_error(_short_reason(exc))
    session.add(run)
    await session.commit()
    if run.state == "error":
        _emit_alert(run, project.name)
        await _notify_conversation(session, run)
    await auth.audit(
        session,
        "aurora.run.dispatch",
        user,
        resource=run.id,
        status_value="error" if run.state == "error" else "ok",
        metadata={"plan_id": run.plan_id, "session_task_id": run.session_task_id, "branch": run.branch},
    )
    return run


def _short_reason(exc: Exception) -> str:
    detail = str(exc).strip() or exc.__class__.__name__
    return detail[:ERROR_REASON_MAX]


# ------------------------------------------------------------------ alertas e polling


def _emit_alert(run: OrcaRun, project_name: str | None) -> None:
    state = run.state
    title = f"Aurora · run {project_name or run.project_id or '?'}: {ALERT_HEADLINE[state]}"
    body = f"Branch {run.branch}."
    if state == "done" and run.pr_url:
        body += f" PR: {run.pr_url}"
    if state == "error" and run.last_snapshot and run.last_snapshot.get("error"):
        body += f" Motivo: {run.last_snapshot['error']}"
    aurora_alerts.emit(ALERT_LEVEL[state], title, body)


def _snapshot_from_host(raw: dict) -> dict:
    tail = [str(line) for line in (raw.get("tail") or [])][-SNAPSHOT_TAIL_MAX:]
    return {
        "tail": tail,
        "ahead": raw.get("ahead"),
        "dirty_count": raw.get("dirty_count"),
        "checked_at": raw.get("checked_at") or _now().isoformat(),
        "agent_state": raw.get("agent_state"),
    }


def _apply_status(run: OrcaRun, raw: dict) -> bool:
    """Aplica o status do host ao run. Devolve True se deve alertar a transição."""
    run.last_snapshot = _snapshot_from_host(raw)
    run.pr_url = raw.get("pr_url") or run.pr_url
    run.state = HOST_STATE_MAP.get(str(raw.get("state")), run.state)
    if run.state in TERMINAL_STATES:
        run.finished_at = run.finished_at or _now()
    if run.state == "running":
        run.alerted_state = None
        return False
    if run.state in ALERT_LEVEL and run.alerted_state != run.state:
        run.alerted_state = run.state
        return True
    return False


async def poll_run(session: AsyncSession, run: OrcaRun) -> None:
    if not run.worktree_path:
        return
    try:
        raw = await desktop_host.orca_status(run.worktree_path)
    except (desktop_host.DesktopHostError, OSError) as exc:
        logger.warning("orca_status_failed", extra={"run_id": run.id, "error": exc.__class__.__name__})
        return
    should_alert = _apply_status(run, raw)
    await session.commit()
    if should_alert:
        linked_to_session = run.session_task_id is not None
        project = await session.get(Project, run.project_id) if run.project_id else None
        _emit_alert(run, project.name if project else None)
        await _notify_conversation(session, run)
        if linked_to_session:
            await _notify_session_task(session, run)


async def _notify_conversation(session: AsyncSession, run: OrcaRun) -> None:
    """Avisa na conversa do chat que originou o plano (best-effort: falha só vira log)."""
    run_id = run.id  # o rollback expira o objeto; guarde o id antes
    try:
        await aurora_chat_orca.post_run_update(session, run)
    except Exception:  # noqa: BLE001 - o aviso no chat nunca derruba o worker nem a aprovação
        await session.rollback()
        logger.exception("orca_run_chat_update_failed", extra={"run_id": run_id})


async def _notify_session_task(session: AsyncSession, run: OrcaRun) -> None:
    """Registra o retorno do run na sessão orquestradora (best-effort, como o aviso do chat)."""
    run_id = run.id
    try:
        await session.refresh(run)  # o aviso do chat pode ter feito rollback e expirado o objeto
        await aurora_session.record_run_update(session, run)
    except Exception:  # noqa: BLE001 - o registro na sessão nunca derruba o worker
        await session.rollback()
        logger.exception("orca_run_session_update_failed", extra={"run_id": run_id})


async def poll_active_runs() -> int:
    """Um tick do worker. Devolve quantos runs ativos foram consultados."""
    async with db_module.SessionLocal() as session:
        runs = (await session.execute(select(OrcaRun).where(OrcaRun.state.in_(ACTIVE_STATES)))).scalars().all()
        for run in runs:
            try:
                await poll_run(session, run)
            except Exception:  # noqa: BLE001 - um run com problema não derruba os demais
                await session.rollback()
                logger.exception("orca_run_poll_failed", extra={"run_id": run.id})
        return len(runs)


class RunsDispatcher:
    """Laço leve que consulta os runs ativos a cada `aurora_runs_poll_seconds`."""

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        if not get_settings().aurora_runs_enabled:
            return
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="orca-runs-dispatcher")

    def is_alive(self) -> bool:
        return self._task is not None and not self._task.done()

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def tick(self) -> int:
        return await poll_active_runs()

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("orca_runs_tick_failed")
            interval = max(1.0, get_settings().aurora_runs_poll_seconds)
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=interval)


dispatcher = RunsDispatcher()
