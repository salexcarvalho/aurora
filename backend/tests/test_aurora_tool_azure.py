"""Ferramenta `azure_atividades` da Aurora: R0, leitura, conteúdo externo marcado como não confiável."""

from __future__ import annotations

import httpx
import pytest
import pytest_asyncio

from app.services import aurora_policy, aurora_tools, auth, azure_devops, integration_vault, morning_settings
from app.services.aurora_tools import Risk, ToolContext

PAT = "pat-da-ferramenta-0123456789"


@pytest.fixture(autouse=True)
def _vault(monkeypatch):
    monkeypatch.setattr(
        integration_vault._settings, "integration_credential_master_key", "chave-mestra-de-teste-com-mais-de-32-chars"
    )
    yield
    monkeypatch.setattr(azure_devops, "_transport", None)


@pytest_asyncio.fixture
async def ctx(session_factory):
    async with session_factory() as session:
        user = await auth.create_owner(session, "owner@example.com", "strong-password", "Owner")
        yield ToolContext(session=session, actor_id=user.id, channel="voz")


async def _configure(ctx: ToolContext) -> None:
    row = await morning_settings.ensure_row(ctx.session, ctx.actor_id)
    row.azure_organization = "minhaorg"
    row.azure_projects = ["Alfa"]
    morning_settings.set_pat(row, PAT)
    await ctx.session.commit()


def test_registro_e_politica():
    tool = aurora_tools.REGISTRY["azure_atividades"]
    assert tool.risk is Risk.R0 and tool.untrusted is True and tool.approval_gate is False
    assert aurora_policy.TOOL_RISK["azure_atividades"].value == Risk.R0.value


async def test_sem_azure_configurado(ctx):
    result = await aurora_tools.execute(ctx, "azure_atividades", {})
    assert result["ok"] is True
    assert result["data"] == {"configurado": False, "total": 0, "itens": [], "erro": None}


async def test_lista_atividades_e_nunca_o_pat(ctx, monkeypatch):
    await _configure(ctx)
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path.endswith("/wiql"):
            return httpx.Response(200, json={"workItems": [{"id": 5}, {"id": 6}, {"id": 7}]})
        fields = {"System.TeamProject": "Alfa", "System.State": "Active", "System.WorkItemType": "Task"}
        rows = [{"id": i, "fields": {**fields, "System.Title": f"Atividade {i}"}} for i in (5, 6, 7)]
        return httpx.Response(200, json={"value": rows})

    monkeypatch.setattr(azure_devops, "_transport", httpx.MockTransport(handler))

    result = await aurora_tools.execute(ctx, "azure_atividades", {"limite": 2})

    assert result["ok"] is True and result["untrusted"] is True
    assert result["data"]["configurado"] is True and result["data"]["total"] == 3
    assert [i["title"] for i in result["data"]["itens"]] == ["Atividade 5", "Atividade 6"]
    assert PAT not in str(result)
    assert {c.method for c in calls} <= {"GET", "POST"} and not any(
        c.method in {"PUT", "PATCH", "DELETE"} for c in calls
    )


async def test_erro_do_azure_volta_como_texto_curto(ctx, monkeypatch):
    await _configure(ctx)
    monkeypatch.setattr(azure_devops, "_transport", httpx.MockTransport(lambda _r: httpx.Response(401)))

    result = await aurora_tools.execute(ctx, "azure_atividades", {})

    assert result["ok"] is True and "PAT" in result["data"]["erro"] and PAT not in str(result)


async def test_argumento_invalido_e_rejeitado(ctx):
    assert (await aurora_tools.execute(ctx, "azure_atividades", {"limite": 99}))["ok"] is False
    assert (await aurora_tools.execute(ctx, "azure_atividades", {"x": 1}))["ok"] is False
