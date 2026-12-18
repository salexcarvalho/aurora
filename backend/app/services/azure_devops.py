"""Azure DevOps (somente leitura): atividades do usuário na iteração corrente.

Usa a REST API 7.1 com PAT (Basic). Só chamadas de leitura são permitidas:
`GET _apis/projects`, `GET _apis/connectionData`, `POST _apis/wit/wiql` e
`POST _apis/wit/workitemsbatch` (os dois POST apenas consultam). Qualquer outra
combinação método/caminho levanta `AzureReadOnlyViolation` antes de sair da máquina.

`@CurrentIteration` exige contexto de time, então a consulta WIQL roda por projeto
(time padrão do projeto). Sem filtro de projetos, lista os projetos da organização.

O PAT nunca é logado nem devolvido; erros viram rótulos curtos sem corpo de resposta.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)

API_VERSION = "7.1"
BASE_URL = "https://dev.azure.com"
REQUEST_TIMEOUT = httpx.Timeout(15.0, connect=8.0)
MAX_PROJECTS = 50
MAX_ITEMS = 100
BATCH_SIZE = 200
ORG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
CLOSED_STATES = ("Closed", "Done", "Removed")
K_CONFIGURED = "configured"

F_ID = "System.Id"
F_TITLE = "System.Title"
F_STATE = "System.State"
F_TYPE = "System.WorkItemType"
F_PROJECT = "System.TeamProject"
F_ITERATION = "System.IterationPath"
F_DUE = "Microsoft.VSTS.Scheduling.DueDate"
F_TARGET = "Microsoft.VSTS.Scheduling.TargetDate"
FIELDS = [F_ID, F_TITLE, F_STATE, F_TYPE, F_PROJECT, F_ITERATION, F_DUE, F_TARGET]

# (método, sufixo do caminho) permitidos: tudo é leitura.
ALLOWED_CALLS = frozenset(
    {
        ("GET", "/_apis/projects"),
        ("GET", "/_apis/connectionData"),
        ("POST", "/_apis/wit/wiql"),
        ("POST", "/_apis/wit/workitemsbatch"),
    }
)

# Transporte httpx injetável (testes); None usa o padrão.
_transport: httpx.AsyncBaseTransport | None = None


class AzureReadOnlyViolation(RuntimeError):
    """Tentativa de chamada fora da lista de leitura permitida."""


class AzureError(Exception):
    """Falha controlada; a mensagem é curta e nunca contém segredo nem corpo de resposta."""


@dataclass(frozen=True)
class AzureConfig:
    organization: str
    pat: str = field(repr=False)
    projects: tuple[str, ...] = ()


def normalize_organization(value: str | None) -> str | None:
    """Aceita `minhaorg` ou `https://dev.azure.com/minhaorg`; devolve o nome ou None se inválido."""
    raw = (value or "").strip()
    if raw.lower().startswith("https://"):
        try:
            url = httpx.URL(raw)
        except httpx.InvalidURL:
            return None
        if url.host != "dev.azure.com":
            return None
        raw = url.path.strip("/").split("/", 1)[0]
    return raw if ORG_RE.match(raw) else None


def _assert_read_only(method: str, url: str) -> None:
    path = httpx.URL(url).path
    if not any(method == allowed and path.endswith(suffix) for allowed, suffix in ALLOWED_CALLS):
        raise AzureReadOnlyViolation(f"{method} não permitido")


def _quote_wiql(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def build_wiql(project: str) -> str:
    states = ", ".join(_quote_wiql(s) for s in CLOSED_STATES)
    return (
        "SELECT [System.Id] FROM WorkItems "
        f"WHERE [System.TeamProject] = {_quote_wiql(project)} "
        "AND [System.AssignedTo] = @Me "
        "AND [System.IterationPath] = @CurrentIteration "
        f"AND [System.State] NOT IN ({states}) "
        "ORDER BY [Microsoft.VSTS.Common.Priority] ASC, [System.ChangedDate] DESC"
    )


def _base(config: AzureConfig) -> str:
    return f"{BASE_URL}/{quote(config.organization, safe='')}"


def _error_label(response: httpx.Response) -> str:
    code = response.status_code
    if code in {401, 403}:
        return "Azure DevOps recusou o PAT (verifique validade e escopo Work Items: leitura)"
    if code == 404:
        return "Organização ou projeto não encontrado no Azure DevOps"
    return f"Azure DevOps respondeu HTTP {code}"


async def _request(
    client: httpx.AsyncClient, config: AzureConfig, method: str, url: str, body: dict[str, Any] | None = None
) -> dict[str, Any]:
    _assert_read_only(method, url)
    try:
        response = await client.request(
            method,
            url,
            params={"api-version": API_VERSION},
            json=body,
            auth=httpx.BasicAuth("", config.pat),
            headers={"Accept": "application/json"},
        )
    except httpx.TimeoutException as exc:
        raise AzureError("Azure DevOps não respondeu a tempo") from exc
    except httpx.HTTPError as exc:
        raise AzureError("Azure DevOps inacessível") from exc
    if not response.is_success:
        raise AzureError(_error_label(response))
    try:
        data = response.json()
    except ValueError as exc:
        raise AzureError("Resposta inválida do Azure DevOps") from exc
    return data if isinstance(data, dict) else {}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=REQUEST_TIMEOUT, transport=_transport, follow_redirects=False)


async def whoami(config: AzureConfig, *, client: httpx.AsyncClient | None = None) -> str | None:
    """Nome de exibição do dono do PAT (`connectionData`). Valida credencial e organização."""
    async with _owned(client) as http:
        data = await _request(http, config, "GET", f"{_base(config)}/_apis/connectionData")
    user = data.get("authenticatedUser")
    name = user.get("providerDisplayName") if isinstance(user, dict) else None
    return name if isinstance(name, str) and name else None


class _owned:  # noqa: N801 - gerenciador de contexto mínimo
    """Usa o cliente recebido ou abre (e fecha) um próprio."""

    def __init__(self, client: httpx.AsyncClient | None) -> None:
        self._given = client
        self._own: httpx.AsyncClient | None = None

    async def __aenter__(self) -> httpx.AsyncClient:
        if self._given is not None:
            return self._given
        self._own = _client()
        return self._own

    async def __aexit__(self, *_exc: object) -> None:
        if self._own is not None:
            await self._own.aclose()


async def list_projects(http: httpx.AsyncClient, config: AzureConfig) -> list[str]:
    data = await _request(http, config, "GET", f"{_base(config)}/_apis/projects")
    names = [p.get("name") for p in data.get("value") or [] if isinstance(p, dict)]
    return [n for n in names if isinstance(n, str) and n][:MAX_PROJECTS]


async def _project_ids(http: httpx.AsyncClient, config: AzureConfig, project: str) -> list[int]:
    url = f"{_base(config)}/{quote(project, safe='')}/_apis/wit/wiql"
    data = await _request(http, config, "POST", url, {"query": build_wiql(project)})
    refs = data.get("workItems") or []
    return [ref["id"] for ref in refs if isinstance(ref, dict) and isinstance(ref.get("id"), int)]


async def _fetch_batch(http: httpx.AsyncClient, config: AzureConfig, ids: list[int]) -> list[dict[str, Any]]:
    url = f"{_base(config)}/_apis/wit/workitemsbatch"
    rows: list[dict[str, Any]] = []
    for start in range(0, len(ids), BATCH_SIZE):
        data = await _request(http, config, "POST", url, {"ids": ids[start : start + BATCH_SIZE], "fields": FIELDS})
        rows.extend(r for r in data.get("value") or [] if isinstance(r, dict))
    return rows


def _day(value: Any) -> str | None:
    return value[:10] if isinstance(value, str) and len(value) >= 10 else None


def web_url(config: AzureConfig, project: str, item_id: int) -> str:
    return f"{_base(config)}/{quote(project, safe='')}/_workitems/edit/{item_id}"


def to_item(config: AzureConfig, row: dict[str, Any]) -> dict[str, Any] | None:
    fields = row.get("fields")
    item_id = row.get("id")
    if not isinstance(fields, dict) or not isinstance(item_id, int):
        return None
    project = str(fields.get(F_PROJECT) or "")
    return {
        "id": item_id,
        "title": str(fields.get(F_TITLE) or "")[:300],
        "state": str(fields.get(F_STATE) or ""),
        "type": str(fields.get(F_TYPE) or ""),
        "project": project,
        "iteration": str(fields.get(F_ITERATION) or ""),
        "due": _day(fields.get(F_DUE)) or _day(fields.get(F_TARGET)),
        "url": web_url(config, project, item_id),
    }


def _sort_key(item: dict[str, Any]) -> tuple[int, str, int]:
    return (0 if item["due"] else 1, item["due"] or "", item["id"])


async def fetch_my_items(config: AzureConfig, *, client: httpx.AsyncClient | None = None) -> list[dict[str, Any]]:
    """Itens atribuídos ao dono do PAT na iteração corrente, não encerrados. Levanta `AzureError`.

    Falha em um projeto isolado não derruba os demais; só falha se todos falharem.
    """
    async with _owned(client) as http:
        projects = list(config.projects) or await list_projects(http, config)
        results = await asyncio.gather(*(_project_ids(http, config, p) for p in projects), return_exceptions=True)
        failures = [r for r in results if isinstance(r, Exception)]
        for failure in failures:
            if isinstance(failure, AzureReadOnlyViolation):
                raise failure
        if projects and len(failures) == len(projects):
            raise AzureError(str(failures[0]) if isinstance(failures[0], AzureError) else "Azure DevOps indisponível")
        ids = sorted({i for r in results if isinstance(r, list) for i in r})[:MAX_ITEMS]
        rows = await _fetch_batch(http, config, ids) if ids else []
    items = [item for item in (to_item(config, row) for row in rows) if item]
    return sorted(items, key=_sort_key)


async def section_for(config: AzureConfig | None, *, limit: int = 10) -> dict[str, Any]:
    """Contrato da seção do Bom dia: `{configured, items[], count, error?}`."""
    if config is None:
        return {K_CONFIGURED: False, "items": [], "count": 0}
    try:
        items = await fetch_my_items(config)
    except AzureReadOnlyViolation:
        raise
    except AzureError as exc:
        logger.info("azure_devops_unavailable")
        return {K_CONFIGURED: True, "items": [], "count": 0, "error": str(exc)}
    return {K_CONFIGURED: True, "items": items[:limit], "count": len(items)}
