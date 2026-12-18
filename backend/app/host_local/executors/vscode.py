"""Agente VS Code: abrir projeto/arquivo do catálogo (F1) e preparar o prompt no Claude Code (`claude.open`, Estúdio).

`claude.open` (R2, ADR 0027): abre o workspace (override `workspace` do catálogo, senão o detectado na raiz) ou a
pasta do projeto e abre a URI da extensão `vscode://anthropic.claude-code/open?prompt=<texto>`, que só PRÉ-PREENCHE o
painel do Claude Code (o humano revisa e aperta Enter). Sem shell (argv em lista); o prompt chega já codificado
(`prompt_enc`) e fica visível no `argv` por segundos, por isso o limite de caracteres e a recusa de segredos. Nunca é
logado.
"""

from __future__ import annotations

import asyncio
import re
import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import unquote

from app.host_local import models
from app.host_local.executors import git as git_executor
from app.host_local.executors.system import resolve_project
from app.host_local.manifest import AgentSpec
from app.schemas.aurora_studio import PROMPT_MAX_CHARS
from app.services import desktop_host, injection_guard, project_catalog

_LAUNCHER = "code-cli"
PARAM_PROJECT_ID = "project_id"
KEY_PROJECT = "project"
KEY_LAUNCHER = "launcher"
_SENSITIVE_NAME_RE = re.compile(
    r"^\.env|\.pem$|\.key$|^id_(rsa|ed25519)|^\.git$|^\.ssh$|credential|secret", re.IGNORECASE
)
CLAUDE_URI = "vscode://anthropic.claude-code/open?prompt="
WORKSPACE_SUFFIX = ".code-workspace"
WORKSPACE_GLOB = f"*{WORKSPACE_SUFFIX}"
# Tempo para a janela do projeto assumir o foco antes de a URI ser entregue (a URI vai à janela ativa).
SETTLE_SECONDS = 2.5
_BAD_PERCENT_RE = re.compile(r"%(?![0-9A-Fa-f]{2})")
TARGET_WORKSPACE, TARGET_FOLDER, TARGET_WORKTREE = "workspace", "folder", "worktree"
PARAM_WORKTREE = TARGET_WORKTREE


def _code_binary() -> str:
    code_path = shutil.which("code")
    if not code_path:
        raise models.LocalActionError(
            models.HOST_UNAVAILABLE,
            "VS Code CLI ('code') não encontrado no PATH do host agent.",
            status="unavailable",
        )
    return code_path


def _match_case(directory: Path, name: str) -> str:
    """A fala chega em minúsculas ("readme.md"): sem match exato, aceita o único nome que difere só na caixa."""
    if (directory / name).exists():
        return name
    try:
        hits = [entry.name for entry in directory.iterdir() if entry.name.casefold() == name.casefold()]
    except OSError:
        return name
    return hits[0] if len(hits) == 1 else name


def _real_case(project_root: Path, parts: tuple[str, ...]) -> Path:
    current = project_root
    for part in parts:
        current = current / _match_case(current, part)
    return current


def safe_file(project_root: Path, relative: str) -> Path:
    """Arquivo existente dentro do projeto, sem `..`, symlink para fora nem nome sensível."""
    parts = Path(relative).parts
    if Path(relative).is_absolute() or ".." in parts or any(_SENSITIVE_NAME_RE.search(part) for part in parts):
        raise models.LocalActionError(models.INVALID_PARAMS, "Arquivo não permitido.")
    target = _real_case(project_root, parts).resolve()
    if not target.is_relative_to(project_root) or not target.is_file():
        raise models.LocalActionError(models.INVALID_PARAMS, "Arquivo não encontrado no projeto.")
    return target


async def project_open(_spec: AgentSpec, params: dict) -> models.Outcome:
    project, path = await asyncio.to_thread(resolve_project, params[PARAM_PROJECT_ID])
    _code_binary()
    try:
        await desktop_host._open_vscode(cwd=str(path), prefer_wsl=False)
    except desktop_host.DesktopHostError as exc:
        raise models.LocalActionError(models.APP_NOT_FOUND, "Não consegui abrir o VS Code.") from exc
    return models.Outcome({KEY_PROJECT: project.name, KEY_LAUNCHER: _LAUNCHER}, f"Abri {project.name} no VS Code.")


async def file_open(_spec: AgentSpec, params: dict) -> models.Outcome:
    project, path = await asyncio.to_thread(resolve_project, params[PARAM_PROJECT_ID])
    target = safe_file(path, params["file"])
    await desktop_host._launch_detached(_code_binary(), "--reuse-window", str(path), str(target))
    name = target.name
    evidence = {KEY_PROJECT: project.name, "file": name, KEY_LAUNCHER: _LAUNCHER}
    return models.Outcome(evidence, f"Abri {name} no VS Code.")


def decode_prompt(encoded: str) -> str:
    """Texto do `prompt_enc` (percent-encoding UTF-8). Recusa codificação inválida, vazio, longo demais e segredo."""
    if _BAD_PERCENT_RE.search(encoded):
        raise models.LocalActionError(models.INVALID_PARAMS, "Prompt com codificação inválida.")
    try:
        text = unquote(encoded, errors="strict")
    except UnicodeDecodeError as exc:
        raise models.LocalActionError(models.INVALID_PARAMS, "Prompt com codificação inválida.") from exc
    if not text.strip():
        raise models.LocalActionError(models.INVALID_PARAMS, "Prompt vazio.")
    if len(text) > PROMPT_MAX_CHARS:
        raise models.LocalActionError(models.INVALID_PARAMS, f"Prompt acima de {PROMPT_MAX_CHARS} caracteres.")
    if injection_guard.secret_spans(text):
        raise models.LocalActionError(models.INVALID_PARAMS, "O prompt parece conter um segredo; não abri nada.")
    return text


def _workspaces_in(directory: Path) -> list[Path]:
    try:
        entries = sorted(directory.glob(WORKSPACE_GLOB))
    except OSError:
        return []
    return [
        entry
        for entry in entries
        if entry.is_file() and not entry.is_symlink() and not _SENSITIVE_NAME_RE.search(entry.name)
    ]


def find_workspace(project_root: Path, roots: list[Path]) -> Path | None:
    """`.code-workspace` na raiz do projeto (nunca nos ancestrais), desde que o projeto esteja numa raiz permitida.

    Mais de um na raiz é ambíguo: o chamador deve abrir a pasta (não escolhemos por ele).
    """
    if not any(project_root.is_relative_to(item) for item in roots):
        return None
    hits = _workspaces_in(project_root)
    if len(hits) > 1:
        raise models.LocalActionError(
            models.INVALID_PARAMS,
            "Há mais de um .code-workspace na raiz do projeto; desmarque o workspace para abrir só a pasta.",
        )
    return hits[0] if hits else None


def resolve_workspace_override(project_root: Path, relative: str, roots: list[Path]) -> Path:
    """`workspace` do catálogo (Estúdio v2, D-07): caminho relativo à raiz do projeto até um `.code-workspace`.

    Vence a detecção. Precisa ser arquivo regular (não symlink), de nome não sensível (no caminho informado e no
    resolvido), ficar DENTRO da raiz de `DESKTOP_ALLOWED_ROOTS` que contém o projeto e estar no próprio projeto ou
    num ANCESTRAL dele (p.ex. `../Produto.code-workspace`): o workspace de um projeto irmão nunca abre. Inválido
    não cai para a detecção: recusa, e o usuário desmarca o workspace.
    """
    relative_path = Path(relative)
    named = [part for part in relative_path.parts if part != ".."]
    if relative_path.is_absolute() or not relative.lower().endswith(WORKSPACE_SUFFIX):
        raise models.LocalActionError(models.INVALID_PARAMS, "Workspace do catálogo inválido.")
    if any(_SENSITIVE_NAME_RE.search(part) for part in named):
        raise models.LocalActionError(models.INVALID_PARAMS, "Workspace do catálogo inválido.")
    root = next((item for item in roots if project_root.is_relative_to(item)), None)
    candidate = project_root / relative_path
    target = candidate.resolve()
    if root is None or candidate.is_symlink() or not target.is_relative_to(root) or not target.is_file():
        raise models.LocalActionError(
            models.INVALID_PARAMS,
            "Workspace do catálogo não encontrado dentro das raízes permitidas; desmarque o workspace.",
        )
    # Symlink em diretório intermediário: o nome sensível pode só aparecer no caminho resolvido.
    if any(_SENSITIVE_NAME_RE.search(part) for part in target.relative_to(root).parts):
        raise models.LocalActionError(models.INVALID_PARAMS, "Workspace do catálogo inválido.")
    if not project_root.resolve().is_relative_to(target.parent):
        raise models.LocalActionError(
            models.INVALID_PARAMS,
            "O workspace do catálogo precisa estar no projeto ou num diretório acima dele; desmarque o workspace.",
        )
    return target


def _allowed_roots() -> list[Path]:
    try:
        return project_catalog.allowed_roots()
    except project_catalog.ProjectCatalogError as exc:
        raise models.LocalActionError(models.INVALID_PARAMS, str(exc)) from exc


def resolve_worktree(project_root: Path, slug: str) -> Path:
    """Worktree criada pela Aurora (`<projeto>/.claude/worktrees/<slug>`): só em projeto pessoal e já registrada.

    Revalida no host: projeto pessoal do catálogo (nunca restrito), caminho dentro de `.claude/worktrees`, pasta real
    (sem symlink) e com `.git` de arquivo (marca de worktree). Nada é criado aqui.
    """
    git_executor.personal_entry(project_root)
    target = git_executor.worktree_path(project_root, slug)
    marker = target / ".git"
    if not target.is_dir() or marker.is_symlink() or not marker.is_file():
        raise models.LocalActionError(models.INVALID_PARAMS, "A worktree pedida não existe neste projeto.")
    return target.resolve()


def _open_target(path: Path, params: dict) -> tuple[Path, Path | None, str]:
    """(alvo, workspace, tipo) a abrir: worktree vence; senão override do catálogo, detecção ou a pasta."""
    if params.get(PARAM_WORKTREE):
        return resolve_worktree(path, params[PARAM_WORKTREE]), None, TARGET_WORKTREE
    workspace = None
    if params.get("use_workspace"):
        override = params.get("workspace")
        if override:  # o override do catálogo vence a detecção
            workspace = resolve_workspace_override(path, override, _allowed_roots())
        else:
            workspace = find_workspace(path, _allowed_roots())
    return workspace or path, workspace, TARGET_WORKSPACE if workspace else TARGET_FOLDER


async def claude_open(_spec: AgentSpec, params: dict) -> models.Outcome:
    encoded = params["prompt_enc"]
    prompt = decode_prompt(encoded)
    project, path = await asyncio.to_thread(resolve_project, params[PARAM_PROJECT_ID])
    code_path = _code_binary()
    opened, workspace, target = await asyncio.to_thread(_open_target, path, params)
    await desktop_host._launch_detached(code_path, "--reuse-window", str(opened))
    await asyncio.sleep(SETTLE_SECONDS)
    await desktop_host._launch_detached(code_path, "--open-url", CLAUDE_URI + encoded)
    evidence = {
        KEY_PROJECT: project.name,
        KEY_LAUNCHER: _LAUNCHER,
        "target": target,
        "workspace": workspace.name if workspace else "",
        "prompt_chars": len(prompt),
    }
    speech = f"Abri {project.name} no VS Code e deixei o prompt pronto no Claude Code; revise e aperte Enter."
    return models.Outcome(evidence, speech)


HANDLERS: dict[str, Callable[[AgentSpec, dict], Awaitable[models.Outcome]]] = {
    "project.open": project_open,
    "file.open": file_open,
    "claude.open": claude_open,
}
