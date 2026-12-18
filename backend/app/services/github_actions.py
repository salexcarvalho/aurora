"""GitHub Actions (somente leitura): avisa deploy/CI com falhas seguidas nos projetos do Bom dia.

Só `GET https://api.github.com/user` e `GET /repos/{dono}/{repo}/actions/runs` saem daqui, com token de acesso
somente leitura (fine-grained: Actions = Read) cifrado no cofre. O token nunca é logado nem devolvido; erros viram
rótulos curtos sem corpo de resposta. Sem token configurado nada é consultado (o container não tem `gh`).

Regra: por workflow (de deploy ou de CI, pelo nome/arquivo), conta as execuções concluídas com falha desde a mais
recente (cancelada/pulada é ignorada; sucesso encerra a contagem). Alerta quando há pelo menos 2 falhas seguidas e a
última falha é recente (até 7 dias).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)

API_BASE = "https://api.github.com"
API_VERSION = "2022-11-28"
REQUEST_TIMEOUT = httpx.Timeout(8.0, connect=4.0)
RUNS_PER_PAGE = 50
MIN_FAILURES = 2
RECENT_DAYS = 7
MAX_ALERTS = 5
NAME_MAX = 80
PART_RE = re.compile(r"^[\w.-]{1,100}$", re.ASCII)
DEPLOY_RE = re.compile(r"deploy|release|publish|delivery|\bcd\b", re.IGNORECASE)
CI_RE = re.compile(r"\bci\b|build|test|lint|check|quality|sonar", re.IGNORECASE)
FAILED = frozenset({"failure", "timed_out", "startup_failure"})
IGNORED = frozenset({"cancelled", "skipped", "neutral", "stale", "action_required"})
GITHUB_PREFIXES = ("https://github.com/", "git@github.com:")
K_RUNS = "workflow_runs"
KIND_DEPLOY, KIND_CI = "deploy", "ci"

# Transporte httpx injetável (testes); None usa o padrão.
_transport: httpx.AsyncBaseTransport | None = None


class GithubError(Exception):
    """Falha controlada; mensagem curta, sem segredo nem corpo de resposta."""


@dataclass(frozen=True)
class GithubConfig:
    token: str = field(repr=False)


def parse_repo(remote: str | None) -> tuple[str, str] | None:
    """`(dono, repo)` de um remote GitHub (https ou ssh); `None` para qualquer outra coisa."""
    raw = (remote or "").strip()
    prefix = next((p for p in GITHUB_PREFIXES if raw.startswith(p)), None)
    if prefix is None:
        return None
    parts = raw[len(prefix) :].removesuffix("/").removesuffix(".git").split("/")
    if len(parts) != 2 or not all(PART_RE.match(p) and p.strip(".") for p in parts):
        return None
    return parts[0], parts[1]


def _error_label(response: httpx.Response) -> str:
    code = response.status_code
    if code in {401, 403}:
        return "GitHub recusou o token (precisa de leitura em Actions) ou limitou as consultas"
    if code == 404:
        return "Repositório não encontrado ou sem acesso para o token do GitHub"
    return f"GitHub respondeu HTTP {code}"


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=REQUEST_TIMEOUT, transport=_transport, follow_redirects=False)


async def _get(http: httpx.AsyncClient, config: GithubConfig, path: str, params: dict[str, Any] | None = None) -> Any:
    """Único ponto de saída: sempre `GET` em `api.github.com`."""
    headers = {
        "Authorization": f"Bearer {config.token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": API_VERSION,
    }
    try:
        response = await http.get(f"{API_BASE}{path}", params=params, headers=headers)
    except httpx.TimeoutException as exc:
        raise GithubError("GitHub não respondeu a tempo") from exc
    except httpx.HTTPError as exc:
        raise GithubError("GitHub inacessível") from exc
    if not response.is_success:
        raise GithubError(_error_label(response))
    try:
        return response.json()
    except ValueError as exc:
        raise GithubError("Resposta inválida do GitHub") from exc


async def whoami(config: GithubConfig, *, client: httpx.AsyncClient | None = None) -> str | None:
    """Login do dono do token (`GET /user`): valida a credencial."""
    if client is not None:
        data = await _get(client, config, "/user")
    else:
        async with _client() as http:
            data = await _get(http, config, "/user")
    login = data.get("login") if isinstance(data, dict) else None
    return login if isinstance(login, str) and login else None


def _kind(run: dict[str, Any]) -> str | None:
    name = str(run.get("name") or "")
    file = str(run.get("path") or "").rsplit("/", 1)[-1]
    text = f"{name} {file}"
    if DEPLOY_RE.search(text):
        return KIND_DEPLOY
    return KIND_CI if CI_RE.search(text) else None


def _moment(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _consecutive_failures(runs: Iterable[dict[str, Any]]) -> tuple[int, dict[str, Any] | None]:
    """Falhas seguidas desde a execução mais recente e a mais recente delas."""
    count, latest = 0, None
    for run in runs:
        conclusion = run.get("conclusion")
        if conclusion in FAILED:
            count += 1
            latest = latest or run
        elif conclusion not in IGNORED:
            break
    return count, latest


def _run_url(run: dict[str, Any]) -> str | None:
    url = run.get("html_url")
    return url if isinstance(url, str) and url.startswith("https://github.com/") else None


def _group_by_workflow(rows: list[Any]) -> dict[Any, list[dict[str, Any]]]:
    groups: dict[Any, list[dict[str, Any]]] = {}
    for run in rows:
        if isinstance(run, dict) and run.get("workflow_id") is not None:
            groups.setdefault(run["workflow_id"], []).append(run)
    return groups


def analyze(data: Any, now: datetime) -> list[dict[str, Any]]:
    """Alertas `{kind, workflow, failures, url}` a partir da resposta de `actions/runs` (mais recentes primeiro)."""
    rows = data.get(K_RUNS) if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    limit = now - timedelta(days=RECENT_DAYS)
    alerts: list[dict[str, Any]] = []
    for runs in _group_by_workflow(rows).values():
        kind = _kind(runs[0])
        count, latest = _consecutive_failures(runs)
        when = _moment(latest.get("updated_at")) if latest else None
        if kind is None or latest is None or count < MIN_FAILURES or when is None or when < limit:
            continue
        name = str(latest.get("name") or "workflow")[:NAME_MAX]
        alerts.append({"kind": kind, "workflow": name, "failures": count, "url": _run_url(latest)})
    alerts.sort(key=lambda a: (a["kind"] != KIND_DEPLOY, -a["failures"], a["workflow"]))
    return alerts[:MAX_ALERTS]


async def ci_alerts(
    config: GithubConfig,
    owner: str,
    repo: str,
    branch: str | None,
    http: httpx.AsyncClient,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Deploy/CI com falhas seguidas num repositório (branch padrão quando conhecida). Levanta `GithubError`."""
    params: dict[str, Any] = {"per_page": RUNS_PER_PAGE, "status": "completed", "exclude_pull_requests": "true"}
    if branch:
        params["branch"] = branch
    path = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/actions/runs"
    data = await _get(http, config, path, params)
    return analyze(data, now or datetime.now(timezone.utc))


def open_client() -> httpx.AsyncClient:
    """Cliente httpx compartilhável entre os repositórios do mesmo briefing (o chamador fecha)."""
    return _client()
