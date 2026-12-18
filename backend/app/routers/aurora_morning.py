"""Aurora · Bom dia — configurações da rotina e testes de conexão (Azure DevOps, métricas de negócio, GitHub).

`GET/PUT /aurora/morning/settings`, `POST /aurora/morning/azure/test`, `POST /aurora/morning/metrics/test` e
`POST /aurora/morning/github/test`. Leitura exige `integrations.read`; escrita e teste exigem
`integrations.manage`; ambos restritos ao owner da agenda (como o resto do Bom dia).
Os segredos são write-only: PAT do Azure (`azure_pat`), token de cada fonte de métricas (`metrics_sources[].token`)
e token GitHub somente leitura (`github_token`). Entram como texto (string vazia limpa; ausente mantém), são
cifrados no cofre e nunca voltam em resposta nem em log (a API só informa `has_token`). Erros de validação não
ecoam o valor recebido.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import MorningSettings, User
from app.services import (
    agenda_sync,
    azure_devops,
    github_actions,
    meetbot_sync,
    metrics_sources,
    morning_settings,
    personal_data,
    weather_location,
)
from app.services import auth as auth_service
from app.services.integration_vault import IntegrationVaultError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/aurora/morning", tags=["aurora"])

MAX_PAT = 400
MAX_CITY = 160
VAULT_DETAIL = "Cofre de credenciais não configurado"


class WeatherIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    city_name: str | None = Field(default=None, max_length=MAX_CITY)


class AzureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    organization: str | None = Field(default=None, max_length=200)
    projects: list[str] | None = None


class MetricsSourceIn(BaseModel):
    """Fonte de métricas. `id` ausente é derivado do nome; `token` ausente mantém o salvo e "" o limpa."""

    model_config = ConfigDict(extra="forbid")
    id: str | None = Field(default=None, max_length=40)
    name: str = Field(max_length=metrics_sources.MAX_NAME)
    base_url: str = Field(max_length=metrics_sources.MAX_URL)
    enabled: bool = True
    token: Any = None


class SettingsIn(BaseModel):
    """Campos ausentes não mudam. `azure_pat` é validado à mão para o 422 não ecoar o segredo."""

    model_config = ConfigDict(extra="forbid")
    enabled: bool | None = None
    run_at: str | None = None
    weekdays: list[int] | None = None
    speak_on_greeting: bool | None = None
    weather: WeatherIn | None = None
    azure: AzureIn | None = None
    azure_pat: Any = None
    metrics_sources: list[MetricsSourceIn] | None = None
    github_token: Any = None


class MetricsTestIn(BaseModel):
    """Teste de uma fonte com os valores do formulário (opcionais); o que faltar vem da fonte salva."""

    model_config = ConfigDict(extra="forbid")
    source_id: str | None = Field(default=None, max_length=40)
    base_url: str | None = Field(default=None, max_length=metrics_sources.MAX_URL)
    token: Any = None


class GithubTestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: Any = None


class AzureTestIn(BaseModel):
    """Teste com os valores do formulário (opcionais); o que faltar vem do salvo."""

    model_config = ConfigDict(extra="forbid")
    organization: str | None = Field(default=None, max_length=200)
    projects: list[str] | None = None
    azure_pat: Any = None


async def _owner(user: User, session: AsyncSession) -> None:
    if user.id != await agenda_sync.owner_user_id(session):
        raise HTTPException(status_code=403, detail="Permissão negada")


def _clean_secret(value: Any, field: str) -> str | None:
    """`None` = não informado; string (possivelmente vazia) = valor. Nunca cita o valor em erro."""
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > MAX_PAT or any(ord(c) < 32 for c in value):
        raise HTTPException(status_code=422, detail=f"{field} inválido")
    return value.strip()


def _clean_pat(value: Any) -> str | None:
    return _clean_secret(value, "azure_pat")


def _validated(call: Any, *args: Any) -> Any:
    try:
        return call(*args)
    except (morning_settings.MorningSettingsError, metrics_sources.MetricsSourceInvalid) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


async def _weather_block(session: AsyncSession, user_id: str) -> dict[str, Any]:
    try:
        location = await weather_location.resolve(session, user_id)
    except Exception as exc:  # noqa: BLE001 - cai no ambiente, sem derrubar a tela de configurações
        logger.warning("morning_settings_weather_failed", extra={"error": exc.__class__.__name__})
        location = weather_location.env_location()
    return location.as_dict()


async def _view(session: AsyncSession, user: User) -> dict[str, Any]:
    row = await morning_settings.get_row(session, user.id)
    schedule = morning_settings.schedule_of(row)
    status = await asyncio.to_thread(meetbot_sync.get_status)
    return {
        "enabled": schedule.enabled,
        "run_at": schedule.run_at.strftime("%H:%M"),
        "weekdays": sorted(schedule.weekdays),
        "speak_on_greeting": row.speak_on_greeting if row else True,
        "weather": await _weather_block(session, user.id),
        "azure": {
            "organization": row.azure_organization if row else None,
            "projects": list(row.azure_projects or []) if row else [],
            "pat_configured": bool(row and row.azure_pat_ciphertext),
        },
        "metrics": {"sources": metrics_sources.public_view(row.metrics_sources if row else None)},
        "github": {"has_token": bool(row and row.github_token_ciphertext)},
        "meetbot": {
            "url": status["url"],
            "enabled": status["enabled"],
            "last_sent_at": status["last_sent_at"],
            "last_error": status["last_error"],
            "consecutive_failures": status["consecutive_failures"],
        },
    }


@router.get("/settings")
async def get_settings_view(
    user: User = Depends(auth_service.require_permission("integrations.read")),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _owner(user, session)
    return await _view(session, user)


def _apply_schedule(row: MorningSettings, body: SettingsIn) -> None:
    if body.enabled is not None:
        row.enabled = body.enabled
    if body.run_at is not None:
        _validated(morning_settings.parse_run_at, body.run_at)
        row.run_at = body.run_at.strip()
    if body.weekdays is not None:
        row.weekdays = _validated(morning_settings.parse_weekdays, body.weekdays)
    if body.speak_on_greeting is not None:
        row.speak_on_greeting = body.speak_on_greeting


def _apply_azure(row: MorningSettings, body: SettingsIn, pat: str | None) -> None:
    if body.azure is not None:
        if body.azure.organization is not None:
            raw = body.azure.organization.strip()
            organization = azure_devops.normalize_organization(raw) if raw else None
            if raw and organization is None:
                raise HTTPException(status_code=422, detail="Organização do Azure DevOps inválida")
            row.azure_organization = organization
        if body.azure.projects is not None:
            row.azure_projects = _validated(morning_settings.clean_projects, body.azure.projects)
    if pat is not None:
        try:
            morning_settings.set_pat(row, pat)
        except IntegrationVaultError as exc:
            raise HTTPException(status_code=503, detail=VAULT_DETAIL) from exc


def _source_updates(body: SettingsIn) -> list[metrics_sources.SourceUpdate]:
    """Itens da API para o serviço; os tokens são validados aqui (sem ecoar o valor)."""
    return [
        metrics_sources.SourceUpdate(
            name=item.name,
            base_url=item.base_url,
            enabled=item.enabled,
            id=item.id,
            token=_clean_secret(item.token, "token da fonte"),
        )
        for item in body.metrics_sources or []
    ]


def _apply_metrics(row: MorningSettings, updates: list[metrics_sources.SourceUpdate] | None) -> None:
    if updates is None:
        return
    try:
        _validated(morning_settings.set_metrics_sources, row, updates)
    except IntegrationVaultError as exc:
        raise HTTPException(status_code=503, detail=VAULT_DETAIL) from exc


def _apply_github(row: MorningSettings, token: str | None) -> None:
    if token is None:
        return
    try:
        morning_settings.set_github_token(row, token)
    except IntegrationVaultError as exc:
        raise HTTPException(status_code=503, detail=VAULT_DETAIL) from exc


async def _apply_weather(session: AsyncSession, user: User, body: SettingsIn) -> bool:
    """Grava a cidade do usuário em PersonalSettings (zera o cache de coordenadas se mudou)."""
    if body.weather is None or body.weather.city_name is None:
        return False
    city = body.weather.city_name.strip() or None
    personal = await personal_data.ensure_settings(session, user.id)
    if personal.weather_city == city:
        return False
    personal.weather_city = city
    personal.weather_latitude = None
    personal.weather_longitude = None
    return True


@router.put("/settings")
async def put_settings(
    body: SettingsIn,
    user: User = Depends(auth_service.require_permission("integrations.manage")),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _owner(user, session)
    pat = _clean_pat(body.azure_pat)
    github_token = _clean_secret(body.github_token, "github_token")
    source_updates = _source_updates(body) if body.metrics_sources is not None else None
    row = await morning_settings.ensure_row(session, user.id)
    _apply_schedule(row, body)
    _apply_azure(row, body, pat)
    _apply_metrics(row, source_updates)
    _apply_github(row, github_token)
    await _apply_weather(session, user, body)
    await session.commit()
    return await _view(session, user)


def _test_config(row: MorningSettings | None, body: AzureTestIn, pat: str | None) -> azure_devops.AzureConfig | None:
    saved = morning_settings.azure_config(row)
    raw_org = body.organization if body.organization is not None else (saved.organization if saved else "")
    organization = azure_devops.normalize_organization(raw_org)
    secret = pat if pat else (saved.pat if saved else "")
    if organization is None or not secret:
        return None
    if body.projects is not None:
        projects = tuple(_validated(morning_settings.clean_projects, body.projects))
    else:
        projects = saved.projects if saved else ()
    return azure_devops.AzureConfig(organization, secret, projects)


@router.post("/azure/test")
async def test_azure(
    body: AzureTestIn | None = None,
    user: User = Depends(auth_service.require_permission("integrations.manage")),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Valida organização e PAT (somente leitura): devolve quem é o dono do PAT e quantas atividades há."""
    await _owner(user, session)
    request = body or AzureTestIn()
    row = await morning_settings.get_row(session, user.id)
    config = _test_config(row, request, _clean_pat(request.azure_pat))
    if config is None:
        return {"ok": False, "error": "Informe a organização e o PAT do Azure DevOps"}
    try:
        display_name = await azure_devops.whoami(config)
        items = await azure_devops.fetch_my_items(config)
    except azure_devops.AzureError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "user_display_name": display_name, "count": len(items)}


def _saved_source(
    row: MorningSettings | None, source_id: str | None, user_id: str
) -> metrics_sources.SourceConfig | None:
    for source in (row.metrics_sources if row else None) or []:
        if isinstance(source, dict) and source_id and source.get(metrics_sources.K_ID) == source_id:
            return metrics_sources.config_of(source, user_id)
    return None


def _metrics_test_config(
    row: MorningSettings | None, body: MetricsTestIn, token: str | None, user_id: str
) -> metrics_sources.SourceConfig | None:
    """Config do teste. O token salvo só vale para a URL salva: outra URL exige token novo (422)."""
    saved = _saved_source(row, body.source_id, user_id)
    typed_url = (body.base_url or "").strip()
    base_url = metrics_sources.normalize_base_url(typed_url or (saved.base_url if saved else ""))
    if base_url is None:
        return None
    same_url = saved is not None and base_url == saved.base_url
    secret = token or (saved.token if same_url and saved else None)
    if not secret and saved is not None and not same_url:
        raise HTTPException(status_code=422, detail="Ao trocar a URL da fonte, informe o token novamente")
    if not secret:
        return None
    return metrics_sources.SourceConfig(
        saved.id if saved else "teste", saved.name if saved else "Teste", base_url, secret
    )


@router.post("/metrics/test")
async def test_metrics(
    body: MetricsTestIn | None = None,
    user: User = Depends(auth_service.require_permission("integrations.manage")),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Consulta uma fonte (somente GET) e informa se respondeu; não devolve os valores das métricas."""
    await _owner(user, session)
    request = body or MetricsTestIn()
    row = await morning_settings.get_row(session, user.id)
    config = _metrics_test_config(row, request, _clean_secret(request.token, "token da fonte"), user.id)
    if config is None:
        return {"ok": False, "error": "Informe a URL (http ou https) e o token da fonte"}
    try:
        item = await metrics_sources.fetch(config, user.id, use_cache=False)
    except metrics_sources.SourceError as exc:
        return {"ok": False, "error": str(exc)}
    return {
        "ok": True,
        "source_name": item[metrics_sources.K_NAME],
        "as_of": item[metrics_sources.K_AS_OF],
        "stale": item[metrics_sources.K_STALE],
        "count": len(item[metrics_sources.K_METRICS]),
        "warnings": len(item[metrics_sources.K_WARNINGS]),
    }


@router.post("/github/test")
async def test_github(
    body: GithubTestIn | None = None,
    user: User = Depends(auth_service.require_permission("integrations.manage")),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Valida o token GitHub somente leitura (`GET /user`): devolve o login do dono do token."""
    await _owner(user, session)
    request = body or GithubTestIn()
    token = _clean_secret(request.token, "github_token")
    saved = morning_settings.github_config(await morning_settings.get_row(session, user.id))
    config = github_actions.GithubConfig(token) if token else saved
    if config is None:
        return {"ok": False, "error": "Informe o token do GitHub"}
    try:
        login = await github_actions.whoami(config)
    except github_actions.GithubError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "login": login}
