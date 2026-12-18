"""Estúdio de Prompt: entrega pela extensão do VS Code (`delivery="extension"`, spec da extensão, D-06, T2.3).

O backend valida tudo igual ao fluxo do host (prévia, `launch_hash`, `confirmed`, execução ligada, projeto), mas NÃO
chama o host agent: devolve `launch_text` para a extensão entregar. Aqui o host agent é uma armadilha: qualquer chamada
falha o teste. Também se prova que o texto do prompt nunca vai a evento, `AuditLog` ou log (AC6, AC12).
"""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import AuditLog, AuroraSessionEvent
from app.services import approval_token, desktop_host
from tests.test_studio_launch import (
    APPROVED,
    GOAL,
    SECRET,
    SENTINEL,
    _add_project,
    _code,
    _events,
    _other_client,
    _seed,
)
from tests.test_studio_vscode import BASE, _hash, _corp, _ok_result, _preview

TRAP = "O host agent não pode ser chamado na entrega pela extensão."


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(get_settings(), "aurora_session_execution_enabled", True)
    monkeypatch.setenv(approval_token.SECRET_ENV, SECRET)
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_VSCODE_ENABLED", "true")
    approval_token.reset_replay_cache()
    yield
    approval_token.reset_replay_cache()


@pytest.fixture
def host(monkeypatch):
    """Armadilha: `local_action` e `list_local_projects` falham se forem chamados."""
    action = AsyncMock(side_effect=AssertionError(TRAP))
    projects = AsyncMock(side_effect=AssertionError(TRAP))
    monkeypatch.setattr(desktop_host, "local_action", action)
    monkeypatch.setattr(desktop_host, "list_local_projects", projects)
    return action


async def _deliver(client, session_id: str, launch_hash: str, *, confirmed: bool = True, delivery: str = "extension"):
    return await client.post(
        f"{BASE}/sessions/{session_id}/launch/vscode",
        json={"launch_hash": launch_hash, "confirmed": confirmed, "delivery": delivery},
    )


async def _audits(session_factory, action: str) -> list[AuditLog]:
    async with session_factory() as db:
        query = select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id)
        return list((await db.execute(query)).scalars())


@pytest.mark.asyncio
async def test_entrega_pela_extensao_devolve_o_texto_sem_chamar_o_host_e_audita_sem_conteudo(
    client, session_factory, host, caplog
):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    caplog.set_level(logging.DEBUG)
    response = await _deliver(client, session_id, launch_hash)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "status": "ok",
        "launcher": "extension",
        "project_id": "bussola",
        "target": "current_window",
        "workspace": None,
        "reused": False,
        "branch": None,
        "delivery": "extension",
        "launch_text": APPROVED,
    }
    host.assert_not_called()
    confirmed = await _events(session_factory, session_id, "studio.launch_confirmed")
    assert len(confirmed) == 1 and confirmed[0].payload["delivery"] == "extension"
    assert confirmed[0].payload["ide"] == "vscode" and confirmed[0].payload["target"] == "current_window"
    audits = await _audits(session_factory, "aurora.studio.launch_vscode")
    assert len(audits) == 1
    assert audits[0].metadata_json["delivery"] == "extension" and audits[0].metadata_json["prompt_len"] == len(APPROVED)
    assert not await _audits(session_factory, "aurora.local.vscode.claude.open")
    async with session_factory() as db:
        every_audit = [item.metadata_json for item in (await db.execute(select(AuditLog))).scalars()]
        every_event = [item.payload for item in (await db.execute(select(AuroraSessionEvent))).scalars()]
    for text in (str(every_audit), str(every_event), caplog.text):
        assert SENTINEL not in text and GOAL not in text


@pytest.mark.asyncio
async def test_entrega_corp_devolve_a_entrada_da_esteira_sem_worktree(client, session_factory, host):
    await _corp(session_factory)  # projeto restrito: o VS Code sem worktree continua permitido
    session_id = await _seed(session_factory, project_id="corp")
    launch_hash = await _hash(client, session_id, "corp", us_id=2048, use_speckit=True)
    body = (await _deliver(client, session_id, launch_hash)).json()
    assert body["launch_text"].startswith("/corp-work-item 2048\n\nContexto do desenvolvedor")
    assert body["launch_text"].endswith(APPROVED) and "/speckit-" not in body["launch_text"]
    assert body["branch"] is None and body["project_id"] == "corp"
    host.assert_not_called()


@pytest.mark.asyncio
async def test_sem_confirmacao_recusa_e_nao_devolve_o_texto(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    response = await _deliver(client, session_id, launch_hash, confirmed=False)
    assert response.status_code == 403 and _code(response) == "approval_required"
    assert SENTINEL not in response.text
    denied = await _events(session_factory, session_id, "studio.launch_denied")
    assert denied[0].payload["reason"] == "approval_required"
    assert await _events(session_factory, session_id, "studio.launch_confirmed") == []
    host.assert_not_called()


@pytest.mark.asyncio
async def test_execucao_desligada_recusa_inclusive_a_reentrega(client, session_factory, host, monkeypatch):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    monkeypatch.setattr(get_settings(), "aurora_session_execution_enabled", False)
    first = await _deliver(client, session_id, launch_hash)
    assert first.status_code == 403 and _code(first) == "execution_disabled" and SENTINEL not in first.text
    monkeypatch.setattr(get_settings(), "aurora_session_execution_enabled", True)
    assert (await _deliver(client, session_id, launch_hash)).status_code == 200
    monkeypatch.setattr(get_settings(), "aurora_session_execution_enabled", False)
    again = await _deliver(client, session_id, launch_hash)  # com a trava desligada o texto não sai nem reaproveitado
    assert again.status_code == 403 and _code(again) == "execution_disabled" and SENTINEL not in again.text
    host.assert_not_called()


@pytest.mark.asyncio
async def test_idempotente_reentrega_o_texto_sem_novo_evento_e_audita(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    first = (await _deliver(client, session_id, launch_hash)).json()
    again = (await _deliver(client, session_id, launch_hash)).json()
    assert first["reused"] is False and again["reused"] is True
    assert first["launch_text"] == again["launch_text"] == APPROVED
    assert len(await _events(session_factory, session_id, "studio.launch_confirmed")) == 1
    audits = await _audits(session_factory, "aurora.studio.launch_vscode")
    # `AuditLog.id` é UUID: a ordem por id não é cronológica.
    assert sorted(item.metadata_json.get("reused", False) for item in audits) == [False, True]
    assert all(item.metadata_json["delivery"] == "extension" for item in audits)
    assert await _hash(client, session_id) == launch_hash
    reopened = (await _deliver(client, session_id, launch_hash)).json()
    assert reopened["reused"] is False  # nova prévia, nova entrega
    host.assert_not_called()


@pytest.mark.asyncio
async def test_exige_previa_recusa_previa_velha_e_previa_de_orca(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    missing = await _deliver(client, session_id, "0" * 32)
    assert missing.status_code == 409 and _code(missing) == "launch_not_previewed"
    orca = await client.post(
        f"{BASE}/sessions/{session_id}/launch/preview",
        json={"project_id": "bussola", "ide": "orca", "new_worktree": True},
    )
    wrong_ide = await _deliver(client, session_id, orca.json()["launch_hash"])
    assert wrong_ide.status_code == 409 and _code(wrong_ide) == "ide_unavailable"
    host.assert_not_called()


@pytest.mark.asyncio
async def test_worktree_nova_ainda_nao_e_entregue_pela_extensao(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id, new_worktree=True)
    response = await _deliver(client, session_id, launch_hash)
    assert response.status_code == 422 and _code(response) == "extension_worktree_unsupported"
    assert SENTINEL not in response.text
    assert await _events(session_factory, session_id, "studio.launch_confirmed") == []
    host.assert_not_called()


@pytest.mark.asyncio
async def test_projeto_restrito_com_worktree_continua_recusado_na_previa(client, session_factory, host):
    await _corp(session_factory)
    session_id = await _seed(session_factory, project_id="corp")
    response = await _preview(client, session_id, "corp", new_worktree=True)
    assert response.status_code == 403 and _code(response) == "project_restricted"
    host.assert_not_called()


@pytest.mark.asyncio
async def test_isolamento_e_rbac_da_entrega_pela_extensao(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    async with await _other_client(session_factory, "owner", "other-ext@example.com") as other:
        assert (await _deliver(other, session_id, launch_hash)).status_code == 404
    async with await _other_client(session_factory, "viewer", "viewer-ext@example.com") as viewer:
        denied = await _deliver(viewer, session_id, launch_hash)
        assert denied.status_code == 403 and SENTINEL not in denied.text
    host.assert_not_called()


@pytest.mark.asyncio
async def test_valor_de_delivery_invalido_e_recusado(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    response = await _deliver(client, session_id, launch_hash, delivery="outro")
    assert response.status_code == 422
    host.assert_not_called()


@pytest.mark.asyncio
async def test_delivery_host_explicito_mantem_o_fluxo_do_host_agent(client, session_factory, monkeypatch):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    action = AsyncMock(return_value=_ok_result())
    projects = AsyncMock(
        return_value={"projects": [{"id": "a" * 24, "name": "bussola", "root": "dev", "relative_path": "bussola"}]}
    )
    monkeypatch.setattr(desktop_host, "local_action", action)
    monkeypatch.setattr(desktop_host, "list_local_projects", projects)
    launch_hash = await _hash(client, session_id)
    body = (await _deliver(client, session_id, launch_hash, delivery="host")).json()
    assert body["delivery"] == "host" and body["launch_text"] is None and body["launcher"] == "code-cli"
    assert action.await_count == 1
    audits = await _audits(session_factory, "aurora.studio.launch_vscode")
    assert audits[0].metadata_json["delivery"] == "host"


@pytest.mark.asyncio
async def test_previa_sinaliza_que_o_backend_suporta_a_entrega_pela_extensao(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    previewed = await _preview(client, session_id)
    assert previewed.status_code == 200 and previewed.json()["delivery_supported"] is True
    orca = await client.post(
        f"{BASE}/sessions/{session_id}/launch/preview",
        json={"project_id": "bussola", "ide": "orca", "new_worktree": True},
    )
    assert orca.json()["delivery_supported"] is True
    host.assert_not_called()


@pytest.mark.asyncio
async def test_extensao_depois_host_com_o_mesmo_hash_abre_o_vscode_pelo_host(client, session_factory, monkeypatch):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    action = AsyncMock(return_value=_ok_result())
    projects = AsyncMock(
        return_value={"projects": [{"id": "a" * 24, "name": "bussola", "root": "dev", "relative_path": "bussola"}]}
    )
    monkeypatch.setattr(desktop_host, "local_action", action)
    monkeypatch.setattr(desktop_host, "list_local_projects", projects)
    launch_hash = await _hash(client, session_id)
    first = (await _deliver(client, session_id, launch_hash, delivery="extension")).json()
    assert first["delivery"] == "extension" and first["reused"] is False
    action.assert_not_called()
    second = (await _deliver(client, session_id, launch_hash, delivery="host")).json()
    assert second["delivery"] == "host" and second["reused"] is False and second["launch_text"] is None
    assert action.await_count == 1  # o VS Code foi aberto pelo host, não reaproveitado do evento da extensão
    again = (await _deliver(client, session_id, launch_hash, delivery="host")).json()
    assert again["reused"] is True and action.await_count == 1  # o duplo clique do host continua idempotente
    deliveries = [e.payload["delivery"] for e in await _events(session_factory, session_id, "studio.launch_confirmed")]
    assert sorted(deliveries) == ["extension", "host"]


@pytest.mark.asyncio
async def test_host_depois_extensao_com_o_mesmo_hash_entrega_o_texto_sem_reuso(client, session_factory, monkeypatch):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    action = AsyncMock(return_value=_ok_result())
    projects = AsyncMock(
        return_value={"projects": [{"id": "a" * 24, "name": "bussola", "root": "dev", "relative_path": "bussola"}]}
    )
    monkeypatch.setattr(desktop_host, "local_action", action)
    monkeypatch.setattr(desktop_host, "list_local_projects", projects)
    launch_hash = await _hash(client, session_id)
    assert (await _deliver(client, session_id, launch_hash, delivery="host")).json()["reused"] is False
    assert action.await_count == 1
    body = (await _deliver(client, session_id, launch_hash, delivery="extension")).json()
    assert body["delivery"] == "extension" and body["reused"] is False and body["launch_text"] == APPROVED
    assert action.await_count == 1  # a entrega pela extensão não chama o host
    audits = await _audits(session_factory, "aurora.studio.launch_vscode")
    assert sorted(item.metadata_json["delivery"] for item in audits) == ["extension", "host"]
    assert not any(item.metadata_json.get("reused") for item in audits)
