"""Estúdio de Prompt (ADR 0027), fase 4: peças do lançamento no VS Code (mensagem, URI, host e candidatos de US).

O lançamento é o verbo R2 `vscode.claude.open` do agente local (host agent): abre o workspace ou a pasta do projeto e
PRÉ-PREENCHE o painel do Claude Code com a mensagem inicial; o humano revisa e aperta Enter. Aqui ficam só as peças
puras ou de borda (sem estado de sessão): `studio_launch` orquestra a prévia, os eventos e a idempotência.

Regras: o caminho do projeto nunca sai do servidor (o host recebe o `project_id` do catálogo do host, descoberto pelo
caminho do catálogo do servidor); o texto do prompt só trafega no corpo da chamada assinada ao host, codificado, e
nunca em log, evento ou `AuditLog`.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from sqlalchemy.ext.asyncio import AsyncSession

from app.host_local import models
from app.models import User
from app.schemas.aurora_studio import PROMPT_MAX_CHARS
from app.services import azure_devops, desktop_host, local_agents, morning_settings, orca_runs
from app.services.studio_sessions import StudioError

AGENT_VSCODE = "vscode"
VERB_CLAUDE_OPEN = "claude.open"
AGENT_GIT = "git"
VERB_WORKTREE_ADD = "worktree.add"
BRANCH_PREFIX = "aurora/estudio-"
VIA = "estudio"
LAUNCHER_URI = "vscode://anthropic.claude-code/open"
CORP_COMMAND = "/corp-work-item"
CORP_CONTEXT_HEADER = "Contexto do desenvolvedor (preparado pela Aurora, revisado e aprovado pelo usuário):"
SPECKIT_LINE = "Fluxo Spec Kit solicitado pelo usuário"
US_CANDIDATE_LIMIT = 15
SESSION_ID_CHARS = 8
US_TITLE_CHARS = 120
HTTP_UNPROCESSABLE = 422
HTTP_FORBIDDEN = 403
HTTP_CONFLICT = 409
HTTP_BAD_GATEWAY = 502
HTTP_UNAVAILABLE = 503
HTTP_TIMEOUT = 504
HOST_DOWN = "Não consegui falar com o host agent. Confira se ele está ligado e com o controle do desktop habilitado."
HOST_PROJECT_MISSING = "Projeto não encontrado nas raízes do host agent (DESKTOP_ALLOWED_ROOTS)."
PROHIBITIONS = (
    "A Aurora só abre o projeto e deixa a mensagem no campo do Claude Code: você revisa e aperta Enter.",
    "Sem escrita no repositório nem no Azure DevOps pela Aurora; sem worktree nova (marque a opção para criá-la).",
    "O Claude Code roda no modo de permissão padrão: cada ação sensível pede a sua permissão.",
)
WORKTREE_PROHIBITIONS = (
    "A Aurora cria uma worktree nova (git worktree add) em .claude/worktrees do projeto pessoal e abre o VS Code nela; "
    "só você revisa e aperta Enter no Claude Code.",
    "Sem push, PR, merge, deploy ou exclusão pela Aurora; a branch sai da branch padrão e fica só local.",
    "O Claude Code roda no modo de permissão padrão: cada ação sensível pede a sua permissão.",
)
CORP_PROHIBITION = "As etapas seguintes (exec, test, qa, pr) ficam com o plugin Corp e os gates dele."

# status do host -> (código de domínio, HTTP)
_FAILURES: dict[str, tuple[str, int]] = {
    "unavailable": ("host_unavailable", HTTP_UNAVAILABLE),
    "denied": ("policy_denied", HTTP_FORBIDDEN),
    "timeout": ("host_timeout", HTTP_TIMEOUT),
}
_DEFAULT_FAILURE = ("host_failed", HTTP_BAD_GATEWAY)


# --------------------------------------------------------------------------- mensagem


def corp_command(us_id: int | None) -> str:
    """Comando inicial da esteira: `/corp-work-item <ID>`; sem ID, a skill do plugin pergunta."""
    return CORP_COMMAND if us_id is None else f"{CORP_COMMAND} {us_id}"


def build_message(text: str, *, corp: bool, us_id: int | None, use_speckit: bool, speckit_sequence: str) -> str:
    """Primeira mensagem entregue ao Claude Code.

    Corp: `/corp-work-item <ID>` + linha em branco + contexto (o ID sozinho na 1ª linha, D-06).
    Fora do Corp: o prompt aprovado; Spec Kit só entra se marcado (e se o texto ainda não o cita).
    """
    if corp:
        return f"{corp_command(us_id)}\n\n{CORP_CONTEXT_HEADER}\n{text}"
    if use_speckit and "/speckit-" not in text:
        return f"{text}\n\n{SPECKIT_LINE}: {speckit_sequence}."
    return text


def worktree_branch(session_id: str, description: str) -> str:
    """Branch da worktree do Estúdio: `aurora/estudio-<resumo>-<id8>` (determinística por sessão, só `[a-z0-9-]`)."""
    return f"{BRANCH_PREFIX}{orca_runs.make_slug(description)}-{session_id[:SESSION_ID_CHARS].lower()}"


def worktree_slug(branch: str) -> str:
    """Nome da pasta da worktree (a branch sem o prefixo `aurora/`)."""
    return branch.removeprefix("aurora/")


def check_size(message: str) -> None:
    if len(message) > PROMPT_MAX_CHARS:
        raise StudioError(
            HTTP_UNPROCESSABLE,
            "prompt_too_long",
            f"A mensagem inicial tem {len(message)} caracteres e o limite do VS Code é {PROMPT_MAX_CHARS}. "
            "Encurte o prompt aprovado.",
        )


def encode_prompt(message: str) -> str:
    """Percent-encoding UTF-8 de tudo (`+` vira `%2B`, espaço `%20`) e também do `-`: nunca vira flag no host."""
    return quote(message, safe="").replace("-", "%2D")


# --------------------------------------------------------------------------- host


def match_host_project(catalog_path: str, items: list[dict[str, Any]]) -> str | None:
    """`project_id` do catálogo do host cujo `root/relative_path` fecha com o fim do caminho do catálogo do servidor."""
    normalized = catalog_path.replace("\\", "/").rstrip("/")
    hits: list[str] = []
    for item in items:
        root = str(item.get("root") or "")
        relative = str(item.get("relative_path") or "")
        tail = root if relative in {"", "."} else f"{root}/{relative}"
        if root and (normalized == tail or normalized.endswith(f"/{tail}")):
            hits.append(str(item.get("id") or ""))
    return hits[0] if len(hits) == 1 and hits[0] else None


async def host_project_id(catalog_path: str) -> str:
    try:
        data = await desktop_host.list_local_projects()
    except desktop_host.DesktopHostError as exc:
        raise StudioError(HTTP_UNAVAILABLE, "host_unavailable", HOST_DOWN) from exc
    items = [item for item in data.get("projects") or [] if isinstance(item, dict)]
    project_id = match_host_project(catalog_path, items)
    if project_id is None:
        raise StudioError(HTTP_CONFLICT, "host_project_not_found", HOST_PROJECT_MISSING)
    return project_id


async def _run_verb(
    db: AsyncSession, user: User, agent: str, verb: str, body: dict[str, Any]
) -> models.LocalActionResult:
    """Verbo R2 com aprovação assinada (`run_confirmed`); desfecho diferente de `ok` vira erro de domínio."""
    try:
        result = await local_agents.run_confirmed(db, user.id, agent, verb, body, via=VIA)
    except local_agents.LocalAgentsError as exc:
        code = "host_disabled" if exc.status_code == HTTP_UNAVAILABLE else "host_rejected"
        raise StudioError(exc.status_code, code, exc.detail) from exc
    if result.status != "ok":
        code, status_code = _FAILURES.get(result.status, _DEFAULT_FAILURE)
        raise StudioError(status_code, code, result.speech or HOST_DOWN, error_code=result.error_code)
    return result


async def add_worktree(db: AsyncSession, user: User, host_id: str, branch: str) -> models.LocalActionResult:
    """Chama `git.worktree.add` (R2): cria `<projeto>/.claude/worktrees/<slug>` em projeto PESSOAL, sem push.

    O host revalida projeto pessoal, branch e caminho; a recusa de projeto restrito sai como `policy_denied`.
    """
    body = {"project_id": host_id, "branch": branch}
    return await _run_verb(db, user, AGENT_GIT, VERB_WORKTREE_ADD, body)


async def open_claude(
    db: AsyncSession,
    user: User,
    host_id: str,
    *,
    use_workspace: bool,
    message: str,
    workspace: str | None = None,
    worktree: str | None = None,
) -> models.LocalActionResult:
    """Chama `vscode.claude.open` (R2) com aprovação assinada; desfecho diferente de `ok` vira erro de domínio.

    `workspace` é o override do catálogo (caminho relativo à raiz do projeto); só segue se o toggle estiver ligado, e
    o host revalida (raiz permitida, arquivo regular, extensão `.code-workspace`). `worktree` (v3) é o nome da pasta
    em `.claude/worktrees` criada por `add_worktree`: o host abre ela, no lugar do workspace/pasta do projeto.
    """
    body: dict[str, Any] = {"project_id": host_id, "use_workspace": use_workspace, "prompt_enc": encode_prompt(message)}
    if worktree:
        body.update(use_workspace=False, worktree=worktree)
    elif use_workspace and workspace:
        body["workspace"] = workspace
    return await _run_verb(db, user, AGENT_VSCODE, VERB_CLAUDE_OPEN, body)


# --------------------------------------------------------------------------- candidatos de US


def _candidate(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict) or not isinstance(item.get("id"), int) or isinstance(item.get("id"), bool):
        return None
    return {
        "id": item["id"],
        "title": str(item.get("title") or "")[:US_TITLE_CHARS],
        "type": str(item.get("type") or ""),
        "state": str(item.get("state") or ""),
    }


async def us_candidates(db: AsyncSession, user: User) -> list[dict[str, Any]]:
    """Atividades da iteração atual no Azure (somente leitura, R0, não confiáveis). Sem Azure ou com falha: vazio."""
    config = morning_settings.azure_config(await morning_settings.get_row(db, user.id))
    try:
        section = await azure_devops.section_for(config, limit=US_CANDIDATE_LIMIT)
    except azure_devops.AzureError:
        return []
    candidates = (_candidate(item) for item in section.get("items") or [])
    return [item for item in candidates if item is not None]
