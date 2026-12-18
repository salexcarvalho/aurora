"""Estúdio de Prompt (ADR 0027), v2 (D-09): filtro `?studio=` na listagem de sessões de `/sessoes`."""

from __future__ import annotations

import pytest

from tests.test_studio_launch import SESSIONS, _other_client, _seed

ORCHESTRATOR_TITLE = "Sessão orquestradora comum"


async def _orchestrator(client) -> str:
    response = await client.post(SESSIONS, json={"title": ORCHESTRATOR_TITLE})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _ids(client, query: str = "") -> dict[str, bool]:
    response = await client.get(f"{SESSIONS}{query}")
    assert response.status_code == 200, response.text
    return {item["id"]: item["studio"] for item in response.json()}


@pytest.mark.asyncio
async def test_padrao_inclui_as_do_estudio_com_o_selo(client, session_factory):
    plain = await _orchestrator(client)
    studio = await _seed(session_factory)
    assert await _ids(client) == {plain: False, studio: True}
    assert await _ids(client, "?studio=include") == {plain: False, studio: True}


@pytest.mark.asyncio
async def test_exclude_oculta_e_only_mostra_so_o_estudio(client, session_factory):
    plain = await _orchestrator(client)
    studio = await _seed(session_factory)
    assert await _ids(client, "?studio=exclude") == {plain: False}
    assert await _ids(client, "?studio=only") == {studio: True}


@pytest.mark.asyncio
async def test_valor_invalido_e_422_e_filtro_nao_vaza_sessao_de_outro_dono(client, session_factory):
    studio = await _seed(session_factory)
    assert (await client.get(f"{SESSIONS}?studio=todas")).status_code == 422
    async with await _other_client(session_factory, "owner", "other@example.com") as other:
        assert await _ids(other, "?studio=only") == {}
    assert await _ids(client, "?studio=only") == {studio: True}


@pytest.mark.asyncio
async def test_listas_vazias(client, session_factory):
    assert await _ids(client, "?studio=only") == {} and await _ids(client, "?studio=exclude") == {}
