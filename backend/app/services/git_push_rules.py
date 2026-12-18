"""Regras duras do push de branch aprovado (V5). Lógica pura, sem subprocess nem banco.

Usadas em dois lugares, de propósito: no backend (ao registrar o pedido) e no host agent
(`git_push.execute`, que é quem de fato roda o git). A checagem que vale é a do executor;
a do backend só evita pedir aprovação para algo que seria negado.

O que NUNCA passa, com ou sem aprovação: `main`/`master`/branch padrão do projeto, qualquer
branch fora de `aurora/*`, refspec com `:`/`+`/`refs/` (delete, force por refspec, tag),
remote diferente de `origin`, URL de push que não seja GitHub limpo (sem credencial, sem insteadOf) ou
que não bata com o remote do catálogo, projeto restrito (Corp/Cliente). Flags de force/delete/mirror/tags
não existem aqui: o argv do push é fixo e montado em lista (`git_push.push_argv`).
"""

from __future__ import annotations

import os
import re
from typing import Any

from app.config import get_settings
from app.services import injection_guard, orca_exec

REMOTE = "origin"
PROTECTED_BRANCHES = frozenset({"main", "master"})
RESTRICTED_GROUPS = frozenset({"corp"})
FLAG_ENV = "AURORA_GIT_PUSH_ENABLED"
_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_SHA_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
# URL de push aceita: só GitHub, sem usuário/senha/porta/query. `\w` com ASCII evita homógrafos.
_GITHUB_URL_RE = re.compile(r"(?:https://github\.com/|git@github\.com:)([\w.-]{1,100})/([\w.-]{1,100})", re.ASCII)
MAX_PATH_CHARS = 1000
OUTPUT_MAX_CHARS = 1500
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_URL_CREDENTIALS = re.compile(r"(://)[^/@\s]{1,200}@")

STATUS_BAD_REQUEST = 400
STATUS_FORBIDDEN = 403


class PushRuleError(Exception):
    """Violação de regra do push, com o status HTTP que o host agent devolve."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


def push_enabled() -> bool:
    """Flag `AURORA_GIT_PUSH_ENABLED` (padrão desligado). A variável de ambiente vence a configuração.

    O host agent carrega a chave do .env para o ambiente depois de o `Settings` já estar em cache,
    por isso a variável é consultada primeiro.
    """
    raw = os.environ.get(FLAG_ENV)
    if raw is not None:
        return raw.strip().lower() in _TRUE_VALUES
    return bool(get_settings().aurora_git_push_enabled)


def is_sha(value: object) -> bool:
    return isinstance(value, str) and _SHA_RE.fullmatch(value) is not None


def check_path(worktree_path: object) -> str:
    """Caminho absoluto, normalizado, sem NUL: é o que a aprovação amarra e o que vai ao `git -C`."""
    if not isinstance(worktree_path, str) or not worktree_path or len(worktree_path) > MAX_PATH_CHARS:
        raise PushRuleError(STATUS_BAD_REQUEST, "worktree_path inválido.")
    if "\x00" in worktree_path or not os.path.isabs(worktree_path) or os.path.normpath(worktree_path) != worktree_path:
        raise PushRuleError(STATUS_BAD_REQUEST, "worktree_path deve ser absoluto e normalizado.")
    return worktree_path


def check_branch(branch: object) -> str:
    """Só `aurora/<nome seguro>`. Isso já exclui main/master, refspecs (`:`/`+`), `refs/...` e flags."""
    if not isinstance(branch, str) or not branch:
        raise PushRuleError(STATUS_BAD_REQUEST, "branch inválida.")
    if branch in PROTECTED_BRANCHES:
        raise PushRuleError(STATUS_FORBIDDEN, "Push em main/master é proibido.")
    if not orca_exec.is_aurora_branch(branch):
        raise PushRuleError(STATUS_FORBIDDEN, f"Só é permitido push de branch '{orca_exec.BRANCH_PREFIX}*'.")
    return branch


def check_sha(sha: object) -> str:
    if not is_sha(sha):
        raise PushRuleError(STATUS_BAD_REQUEST, "sha deve ter 40 (ou 64) caracteres hexadecimais minúsculos.")
    return str(sha)


def check_request(worktree_path: object, branch: object, sha: object | None = None) -> None:
    """Forma do pedido: caminho, branch e (se informado) SHA. Não toca em disco."""
    check_path(worktree_path)
    check_branch(branch)
    if sha is not None:
        check_sha(sha)


def _group_of(project: Any) -> str:
    return str(getattr(project, "group", None) or getattr(project, "project_group", None) or "")


def is_restricted(project: Any) -> bool:
    """Projeto restrito (Corp/Cliente): `risk=restricted` ou grupo restrito."""
    return getattr(project, "risk", "normal") == "restricted" or _group_of(project) in RESTRICTED_GROUPS


def check_project(project: Any, branch: str) -> None:
    """Projeto conhecido, não restrito, e a branch não é a padrão dele."""
    if project is None:
        raise PushRuleError(STATUS_FORBIDDEN, "Caminho fora das worktrees do Orca e dos projetos cadastrados.")
    if is_restricted(project):
        raise PushRuleError(STATUS_FORBIDDEN, "Projeto restrito: push recusado.")
    if branch == getattr(project, "default_branch", None):
        raise PushRuleError(STATUS_FORBIDDEN, "Push na branch padrão do projeto é proibido.")


def canonical_github(url: object) -> str | None:
    """`owner/repo` (minúsculo, sem `.git`) de uma URL https/ssh do GitHub; None se a forma não é aceita.

    Qualquer credencial embutida (`https://user:token@...`), outro host, porta, query ou barra extra não casa.
    """
    match = _GITHUB_URL_RE.fullmatch(url.strip()) if isinstance(url, str) else None
    if match is None:
        return None
    owner, repo = match.group(1), match.group(2).removesuffix(".git")
    if not repo or {owner, repo} & {".", ".."}:
        return None
    return f"{owner}/{repo}".lower()


def check_push_url(url: object, project: Any) -> str:
    """URL de push confiável: GitHub limpo e, se o catálogo tem `remote`, o mesmo repositório dele."""
    canonical = canonical_github(url)
    if canonical is None:
        raise PushRuleError(STATUS_FORBIDDEN, "URL de push recusada: só GitHub, sem credencial embutida.")
    registered = getattr(project, "remote", None)
    if registered and canonical_github(registered) != canonical:
        raise PushRuleError(STATUS_FORBIDDEN, "URL de push diferente do remote cadastrado do projeto.")
    return str(url).strip()


def clean_output(text: str) -> str:
    """Saída do git como dado não confiável: sem controle, sem credencial em URL, segredos redigidos, truncada."""
    flat = _CONTROL_CHARS.sub("", str(text))
    flat = _URL_CREDENTIALS.sub(r"\1[REDACTED]@", flat)
    return injection_guard.redact_secrets(flat).strip()[:OUTPUT_MAX_CHARS]


# --- Config do git: escopos não confiáveis (local/worktree/incluídos) só podem ter chaves da allowlist ---------
# Escopos que o dono controla (ou o próprio executor, via GIT_CONFIG_*). Qualquer outro escopo é tratado como
# não confiável. Arquivos incluídos herdam o escopo de quem inclui, então `include.*` local cai na allowlist.
TRUSTED_CONFIG_SCOPES = frozenset({"system", "global", "command"})
_CONFIG_ALLOWLIST = re.compile(
    r"^(?:"
    r"core\.(?:repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|symlinks|autocrlf)"
    r"|extensions\.(?:worktreeconfig|objectformat)"
    r"|remote\.origin\.(?:url|fetch|pushurl)"
    r"|branch\..+\.(?:remote|merge|base|vscode-merge-base)"
    r"|user\.(?:name|email)"
    r"|push\.autosetupremote"
    r"|merge\.[^.]+\.(?:name|driver)"
    r")$"
)
_INSTEADOF_KEY = re.compile(r"^url\..*\.(?:push)?insteadof$")


def parse_config_list(raw: str) -> list[tuple[str, str]]:
    """Saída de `git config --show-scope --list -z` -> [(escopo, chave)]. Valores são descartados de propósito."""
    fields = raw.split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    pairs = zip(fields[0::2], fields[1::2], strict=False)
    return [(scope, entry.split("\n", 1)[0]) for scope, entry in pairs]


def check_config_entries(entries: list[tuple[str, str]]) -> None:
    """Nega `insteadOf` em qualquer escopo e qualquer chave fora da allowlist em escopo não confiável."""
    if any(_INSTEADOF_KEY.match(key) for _, key in entries):
        raise PushRuleError(STATUS_FORBIDDEN, "Config url.*.insteadOf/pushInsteadOf presente: push recusado.")
    rejected = sum(
        1 for scope, key in entries if scope not in TRUSTED_CONFIG_SCOPES and not _CONFIG_ALLOWLIST.match(key)
    )
    if rejected:
        raise PushRuleError(
            STATUS_FORBIDDEN, f"Config do repositório fora da allowlist ({rejected} chave(s)): push recusado."
        )
