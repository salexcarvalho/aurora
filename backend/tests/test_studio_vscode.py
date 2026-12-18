"""Estúdio de Prompt (ADR 0027), fase 4: lançamento no VS Code (verbo R2 `vscode.claude.open`) e esteira Corp.

Nada chama LLM, o host agent nem o VS Code: `desktop_host.local_action` e `list_local_projects` são mockados. O que se
prova aqui: prévia obrigatória, confirmação humana explícita, aprovação assinada (R2), mensagem inicial (Corp e
Spec Kit), idempotência, isolamento por dono e que nenhum texto do prompt vai a evento, `AuditLog` ou log.
"""

from __future__ import annotations

import asyncio
import logging
from unittest.mock import AsyncMock
from urllib.parse import unquote

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import AuditLog, AuroraSessionArtifact, AuroraSessionEvent
from app.schemas.aurora_studio import PROMPT_MAX_CHARS
from app.services import approval_token, aurora_policy, desktop_host, local_agents, studio_vscode
from app.services import studio_prompts as prompts
from tests.test_studio_launch import (
    APPROVED,
    BASE,
    GOAL,
    SECRET,
    SENTINEL,
    _add_project,
    _code,
    _events,
    _other_client,
    _seed,
)

HOST_ID = "a" * 24
CONFIRMED_DURING_CALL: list[bool] = []
TARGET_PATH = "/home/dev/Corp/portal/api"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(get_settings(), "aurora_session_execution_enabled", True)
    monkeypatch.setenv(approval_token.SECRET_ENV, SECRET)
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_VSCODE_ENABLED", "true")
    approval_token.reset_replay_cache()
    CONFIRMED_DURING_CALL.clear()
    yield
    approval_token.reset_replay_cache()


def _ok_result(**evidence) -> dict:
    data = {
        "project": "bussola",
        "launcher": "code-cli",
        "target": "folder",
        "workspace": "",
        "prompt_chars": 10,
        **evidence,
    }
    return {"agent": "vscode", "verb": "claude.open", "status": "ok", "risk": "R2", "evidence": data, "speech": "Abri."}


@pytest.fixture
def host(monkeypatch):
    """Host agent simulado: lista de projetos com o `root/relative_path` do catálogo e `local_action` que registra."""

    async def fake_action(*args, **kwargs):
        CONFIRMED_DURING_CALL.append(approval_token.is_user_confirmed())
        if action.error is not None:
            raise action.error
        return action.result

    action = AsyncMock(side_effect=fake_action)
    action.result = _ok_result()
    action.error = None
    projects = AsyncMock(
        return_value={
            "projects": [
                {"id": HOST_ID, "name": "bussola", "root": "dev", "relative_path": "bussola"},
                {"id": "b" * 24, "name": "api", "root": "Corp", "relative_path": "portal/api"},
            ]
        }
    )
    monkeypatch.setattr(desktop_host, "local_action", action)
    monkeypatch.setattr(desktop_host, "list_local_projects", projects)
    return action


async def _corp(session_factory, **overrides) -> None:
    await _add_project(
        session_factory,
        "corp",
        name="Portal API",
        aliases=["portal"],
        path=TARGET_PATH,
        project_group="corp",
        risk="restricted",
        orca_repo=None,
        **overrides,
    )


async def _preview(client, session_id: str, project_id: str = "bussola", **extra):
    body = {"project_id": project_id, "ide": "vscode", "new_worktree": False, **extra}
    return await client.post(f"{BASE}/sessions/{session_id}/launch/preview", json=body)


async def _hash(client, session_id: str, project_id: str = "bussola", **extra) -> str:
    response = await _preview(client, session_id, project_id, **extra)
    assert response.status_code == 200, response.text
    return response.json()["launch_hash"]


async def _launch(client, session_id: str, launch_hash: str, *, confirmed: bool = True):
    return await client.post(
        f"{BASE}/sessions/{session_id}/launch/vscode", json={"launch_hash": launch_hash, "confirmed": confirmed}
    )


def _sent_body(host) -> dict:
    return host.call_args.args[2]


def _sent_message(host) -> str:
    return unquote(_sent_body(host)["prompt_enc"])


# --------------------------------------------------------------------------- opções


@pytest.mark.asyncio
async def test_opcoes_vscode_disponivel_e_candidatos_de_us_so_no_corp(client, session_factory, monkeypatch):
    await _corp(session_factory)
    await _add_project(session_factory)
    items = [
        {"id": 2048, "title": "Filtro por período", "type": "User Story", "state": "Active", "url": "x"},
        {"id": "texto", "title": "ignorado"},
        {"id": True, "title": "bool não é id"},
    ]
    monkeypatch.setattr(studio_vscode.morning_settings, "azure_config", lambda row: "cfg")
    section = AsyncMock(return_value={"items": items})
    monkeypatch.setattr(studio_vscode.azure_devops, "section_for", section)
    corp_session = await _seed(session_factory, project_id="corp")
    body = (await client.get(f"{BASE}/sessions/{corp_session}/launch-options")).json()
    assert body["requires_us_id"] is True and body["ides"]["vscode"]["available"] is True
    assert body["us_candidates"] == [
        {"id": 2048, "title": "Filtro por período", "type": "User Story", "state": "Active"}
    ]
    personal = await _seed(session_factory, project_id="bussola")
    other = (await client.get(f"{BASE}/sessions/{personal}/launch-options")).json()
    assert other["requires_us_id"] is False and other["us_candidates"] == []
    assert section.await_count == 1


@pytest.mark.asyncio
async def test_candidatos_de_us_ficam_vazios_quando_o_azure_falha(client, session_factory, monkeypatch):
    await _corp(session_factory)
    monkeypatch.setattr(studio_vscode.morning_settings, "azure_config", lambda row: "cfg")
    failing = AsyncMock(side_effect=studio_vscode.azure_devops.AzureError("fora"))
    monkeypatch.setattr(studio_vscode.azure_devops, "section_for", failing)
    session_id = await _seed(session_factory, project_id="corp")
    body = (await client.get(f"{BASE}/sessions/{session_id}/launch-options")).json()
    assert body["us_candidates"] == [] and body["requires_us_id"] is True


@pytest.mark.asyncio
async def test_vscode_indisponivel_sem_path_no_catalogo(client, session_factory):
    await _add_project(session_factory, "sem-path", name="Sem Path", path=None)
    session_id = await _seed(session_factory)
    response = await _preview(client, session_id, "sem-path")
    assert response.status_code == 409 and _code(response) == "project_not_executable"


# --------------------------------------------------------------------------- prévia


@pytest.mark.asyncio
async def test_previa_pessoal_nao_chama_host_e_nao_exige_criterios(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory, text="Objetivo livre, sem critérios.")
    response = await _preview(client, session_id, use_workspace=True)
    assert response.status_code == 200, response.text
    body = response.json()["preview"]
    assert body["ide"] == "vscode" and body["use_workspace"] is True and body["command"] is None
    assert body["acceptance_criteria"] == [] and body["prompt_len"] == len("Objetivo livre, sem critérios.")
    assert "Enter" in body["summary"] and any("Enter" in item for item in body["prohibitions"])
    host.assert_not_called()


@pytest.mark.asyncio
async def test_previa_corp_mostra_o_comando_e_ignora_us_fora_do_corp(client, session_factory, host):
    await _corp(session_factory)
    await _add_project(session_factory)
    corp = await _seed(session_factory, project_id="corp")
    preview = (await _preview(client, corp, "corp", us_id=2048, use_speckit=True)).json()["preview"]
    assert preview["command"] == "/corp-work-item 2048" and preview["us_id"] == 2048
    assert preview["use_speckit"] is False and any("plugin Corp" in item for item in preview["prohibitions"])
    assert preview["prompt_len"] > len(APPROVED)  # comando + cabeçalho do contexto
    sem_id = (await _preview(client, corp, "corp")).json()["preview"]
    assert sem_id["command"] == "/corp-work-item" and sem_id["us_id"] is None
    personal = await _seed(session_factory)
    ignored = (await _preview(client, personal, us_id=77)).json()["preview"]
    assert ignored["us_id"] is None and ignored["command"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("us_id", [0, -3, 100_000_000])
async def test_previa_valida_o_id_da_us(client, session_factory, us_id):
    await _corp(session_factory)
    session_id = await _seed(session_factory, project_id="corp")
    assert (await _preview(client, session_id, "corp", us_id=us_id)).status_code == 422


@pytest.mark.asyncio
async def test_previa_recusa_worktree_nova_no_vscode_para_projeto_restrito(client, session_factory, host):
    """Desde a v3 o projeto pessoal pode ter worktree nova (ver `test_studio_worktree.py`); o restrito, nunca."""
    await _corp(session_factory)
    session_id = await _seed(session_factory, project_id="corp")
    response = await _preview(client, session_id, "corp", new_worktree=True)
    assert response.status_code == 403 and _code(response) == "project_restricted"
    host.assert_not_called()


@pytest.mark.asyncio
async def test_previa_recusa_mensagem_acima_do_limite_com_prompt_too_long(client, session_factory, host):
    await _corp(session_factory)
    session_id = await _seed(session_factory, text="x" * (PROMPT_MAX_CHARS - 10), project_id="corp")
    response = await _preview(client, session_id, "corp", us_id=2048)
    assert response.status_code == 422 and _code(response) == "prompt_too_long"
    host.assert_not_called()


@pytest.mark.asyncio
async def test_spec_kit_so_entra_na_mensagem_quando_marcado(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    plain = await _hash(client, session_id)
    assert (await _launch(client, session_id, plain)).status_code == 200
    assert "/speckit-" not in _sent_message(host) and _sent_message(host) == APPROVED
    marked = await _hash(client, session_id, use_speckit=True)
    assert (await _launch(client, session_id, marked)).status_code == 200
    message = _sent_message(host)
    assert message.startswith(APPROVED) and prompts.SPECKIT_SEQUENCE in message


# --------------------------------------------------------------------------- lançamento


@pytest.mark.asyncio
async def test_lancamento_pessoal_chama_o_verbo_r2_com_aprovacao_e_audita_sem_conteudo(
    client, session_factory, host, caplog
):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id, use_workspace=True)
    host.result = _ok_result(target="workspace", workspace="portal.code-workspace")
    caplog.set_level(logging.DEBUG)
    response = await _launch(client, session_id, launch_hash)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "status": "ok",
        "launcher": "code-cli",
        "project_id": "bussola",
        "target": "workspace",
        "workspace": "portal.code-workspace",
        "reused": False,
        "branch": None,
        "delivery": "host",
        "launch_text": None,
    }
    args, kwargs = host.call_args
    assert args[:2] == ("vscode", "claude.open") and kwargs["approved"] is True
    body = _sent_body(host)
    assert (
        body["project_id"] == HOST_ID
        and body["use_workspace"] is True
        and set(body)
        == {
            "project_id",
            "use_workspace",
            "prompt_enc",
        }
    )
    assert unquote(body["prompt_enc"]) == APPROVED and "-" not in body["prompt_enc"]
    assert CONFIRMED_DURING_CALL == [True]  # a aprovação assinada só é emitida dentro de `user_confirmed`
    confirmed = await _events(session_factory, session_id, "studio.launch_confirmed")
    assert (
        len(confirmed) == 1
        and confirmed[0].payload["ide"] == "vscode"
        and confirmed[0].payload["target"] == "workspace"
    )
    assert SENTINEL not in str(confirmed[0].payload)
    async with session_factory() as db:
        artifacts = list((await db.execute(select(AuroraSessionArtifact))).scalars())
        audits = list((await db.execute(select(AuditLog))).scalars())
        events = list((await db.execute(select(AuroraSessionEvent))).scalars())
    assert [(item.kind, item.label) for item in artifacts] == [("link", "VS Code: Bússola")]
    assert SENTINEL not in artifacts[0].uri and "prompt=" not in artifacts[0].uri
    actions = {item.action for item in audits}
    assert {"aurora.studio.launch_vscode", "aurora.local.vscode.claude.open"} <= actions
    for text in (str([item.metadata_json for item in audits]), str([item.payload for item in events]), caplog.text):
        assert SENTINEL not in text and GOAL not in text


@pytest.mark.asyncio
async def test_lancamento_corp_entrega_o_comando_da_esteira_sem_worktree_nem_speckit(client, session_factory, host):
    await _corp(session_factory)
    session_id = await _seed(session_factory, project_id="corp")
    launch_hash = await _hash(client, session_id, "corp", us_id=2048, use_workspace=True, use_speckit=True)
    assert (await _launch(client, session_id, launch_hash)).status_code == 200
    message = _sent_message(host)
    assert message.startswith("/corp-work-item 2048\n\nContexto do desenvolvedor (preparado pela Aurora")
    assert message.endswith(APPROVED) and "/speckit-" not in message
    assert _sent_body(host)["project_id"] == "b" * 24  # `Corp/portal/api` casa com o fim do caminho do catálogo


@pytest.mark.asyncio
async def test_lancamento_corp_sem_id_envia_so_o_comando_puro(client, session_factory, host):
    await _corp(session_factory)
    session_id = await _seed(session_factory, project_id="corp")
    launch_hash = await _hash(client, session_id, "corp")
    assert (await _launch(client, session_id, launch_hash)).status_code == 200
    assert _sent_message(host).startswith("/corp-work-item\n\nContexto do desenvolvedor")


@pytest.mark.asyncio
async def test_sem_confirmacao_humana_recusa_e_nao_chama_o_host(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    response = await _launch(client, session_id, launch_hash, confirmed=False)
    assert response.status_code == 403 and _code(response) == "approval_required"
    host.assert_not_called()
    denied = await _events(session_factory, session_id, "studio.launch_denied")
    assert denied[0].payload["reason"] == "approval_required"
    async with session_factory() as db:
        audits = list(
            (await db.execute(select(AuditLog).where(AuditLog.action == "aurora.studio.launch_denied"))).scalars()
        )
    assert audits and audits[0].status == "denied"


@pytest.mark.asyncio
async def test_exige_previa_e_recusa_previa_velha(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    missing = await _launch(client, session_id, "0" * 32)
    assert missing.status_code == 409 and _code(missing) == "launch_not_previewed"
    launch_hash = await _hash(client, session_id)
    async with session_factory() as db:
        from app.models import AuroraStudioRound

        rnd = (await db.execute(select(AuroraStudioRound))).scalars().one()
        rnd.approved_text, rnd.approved_hash = "Outro texto.", prompts.text_hash("Outro texto.")
        await db.commit()
    stale = await _launch(client, session_id, launch_hash)
    assert stale.status_code == 409 and _code(stale) == "launch_stale"
    host.assert_not_called()


@pytest.mark.asyncio
async def test_execucao_desligada_recusa_antes_do_host(client, session_factory, host, monkeypatch):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    monkeypatch.setattr(get_settings(), "aurora_session_execution_enabled", False)
    response = await _launch(client, session_id, launch_hash)
    assert response.status_code == 403 and _code(response) == "execution_disabled"
    host.assert_not_called()


@pytest.mark.asyncio
async def test_idempotente_ate_nova_previa(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    first = await _launch(client, session_id, launch_hash)
    again = await _launch(client, session_id, launch_hash)
    assert first.json()["reused"] is False and again.json()["reused"] is True and host.await_count == 1
    assert await _hash(client, session_id) == launch_hash  # mesma escolha, mesma prévia
    reopened = await _launch(client, session_id, launch_hash)
    assert reopened.json()["reused"] is False and host.await_count == 2


@pytest.mark.asyncio
async def test_previa_de_orca_nao_confirma_no_vscode(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    previewed = await client.post(
        f"{BASE}/sessions/{session_id}/launch/preview",
        json={"project_id": "bussola", "ide": "orca", "new_worktree": True},
    )
    response = await _launch(client, session_id, previewed.json()["launch_hash"])
    assert response.status_code == 409 and _code(response) == "ide_unavailable"
    host.assert_not_called()


@pytest.mark.asyncio
async def test_lancamentos_simultaneos_abrem_o_vscode_uma_so_vez(client, session_factory, host):
    original = host.side_effect

    async def slow_action(*args, **kwargs):
        await asyncio.sleep(0.2)  # alarga a janela da corrida entre "já abriu?" e "gravar"
        return await original(*args, **kwargs)

    host.side_effect = slow_action
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    responses = await asyncio.gather(*(_launch(client, session_id, launch_hash) for _ in range(3)))
    assert [item.status_code for item in responses] == [200, 200, 200]
    assert sorted(item.json()["reused"] for item in responses) == [False, True, True]
    assert host.await_count == 1
    assert len(await _events(session_factory, session_id, "studio.launch_confirmed")) == 1


# --------------------------------------------------------------------------- falhas do host


@pytest.mark.asyncio
async def test_host_fora_do_ar_registra_falha_e_permite_tentar_de_novo(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    host.error = desktop_host.DesktopHostUnavailable("fora")
    response = await _launch(client, session_id, launch_hash)
    assert response.status_code == 503 and _code(response) == "host_unavailable"
    failed = await _events(session_factory, session_id, "studio.launch_failed")
    assert failed[0].payload["reason"] == "host_unavailable"
    assert await _events(session_factory, session_id, "studio.launch_confirmed") == []
    host.error = None
    retried = await _launch(client, session_id, launch_hash)
    assert retried.status_code == 200 and retried.json()["reused"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "http", "code"),
    [("error", 502, "host_failed"), ("timeout", 504, "host_timeout"), ("unverified", 502, "host_failed")],
)
async def test_resultado_do_host_diferente_de_ok_vira_erro_de_dominio(
    client, session_factory, host, status, http, code
):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    host.result = {**_ok_result(), "status": status, "speech": "Não deu.", "error_code": "INTERNAL"}
    response = await _launch(client, session_id, launch_hash)
    assert response.status_code == http and _code(response) == code
    assert response.json()["detail"]["message"] == "Não deu."
    assert await _events(session_factory, session_id, "studio.launch_confirmed") == []


@pytest.mark.asyncio
async def test_agente_vscode_desligado_vira_503_com_motivo(client, session_factory, host, monkeypatch):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    monkeypatch.setenv("LOCAL_AGENT_VSCODE_ENABLED", "false")
    response = await _launch(client, session_id, launch_hash)
    assert response.status_code == 503 and _code(response) == "host_disabled"
    assert "LOCAL_AGENT_VSCODE_ENABLED" in response.json()["detail"]["message"]
    host.assert_not_called()


@pytest.mark.asyncio
async def test_projeto_fora_do_catalogo_do_host_e_lista_do_host_indisponivel(
    client, session_factory, host, monkeypatch
):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    monkeypatch.setattr(desktop_host, "list_local_projects", AsyncMock(return_value={"projects": []}))
    missing = await _launch(client, session_id, launch_hash)
    assert missing.status_code == 409 and _code(missing) == "host_project_not_found"
    monkeypatch.setattr(desktop_host, "list_local_projects", AsyncMock(side_effect=desktop_host.DesktopHostError("x")))
    down = await _launch(client, session_id, launch_hash)
    assert down.status_code == 503 and _code(down) == "host_unavailable"
    host.assert_not_called()


@pytest.mark.asyncio
async def test_isolamento_e_rbac_nas_rotas_do_vscode(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _hash(client, session_id)
    async with await _other_client(session_factory, "owner", "other@example.com") as other:
        response = await other.post(
            f"{BASE}/sessions/{session_id}/launch/vscode", json={"launch_hash": launch_hash, "confirmed": True}
        )
        assert response.status_code == 404
    async with await _other_client(session_factory, "viewer", "viewer3@example.com") as viewer:
        response = await viewer.post(
            f"{BASE}/sessions/{session_id}/launch/vscode", json={"launch_hash": launch_hash, "confirmed": True}
        )
        assert response.status_code == 403
    host.assert_not_called()


# --------------------------------------------------------------------------- política e funções puras


def test_politica_trata_o_verbo_como_r2_mesmo_se_o_manifesto_declarar_menos():
    decision = aurora_policy.check("host:local.vscode.claude.open", {"declared_risk": "R0"})
    assert decision.needs_approval and decision.risk is aurora_policy.Risk.R2


@pytest.mark.asyncio
async def test_run_confirmed_nao_contorna_verbo_sem_aprovacao(session_factory, host, monkeypatch):
    async with session_factory() as db:
        result = await local_agents.run_confirmed(
            db, None, "vscode", "project.open", {"project_id": HOST_ID}, via="estudio"
        )
    assert result.status == "denied" and result.error_code == "POLICY_DENIED"
    host.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("override", [{"confirm_phrase": "confirmo abrir"}, {"destructive": True}])
async def test_run_confirmed_recusa_verbo_com_frase_ou_destrutivo(session_factory, host, monkeypatch, override):
    real_lookup = local_agents.lookup

    def fake_lookup(agent_id, verb):
        spec, capability = real_lookup(agent_id, verb)
        return spec, capability.model_copy(update=override)

    monkeypatch.setattr(local_agents, "lookup", fake_lookup)
    async with session_factory() as db:
        result = await local_agents.run_confirmed(
            db, None, "vscode", "claude.open", {"project_id": HOST_ID, "prompt_enc": "oi"}, via="estudio"
        )
    assert result.status == "denied" and result.error_code == "POLICY_DENIED"
    host.assert_not_called()


@pytest.mark.asyncio
async def test_run_confirmed_recusa_verbo_fora_da_allowlist(session_factory, host, monkeypatch):
    monkeypatch.setattr(local_agents, "CONFIRMED_VERBS", frozenset())
    async with session_factory() as db:
        result = await local_agents.run_confirmed(
            db, None, "vscode", "claude.open", {"project_id": HOST_ID, "prompt_enc": "oi"}, via="estudio"
        )
    assert result.status == "denied" and result.error_code == "POLICY_DENIED"
    host.assert_not_called()


def test_codifica_o_prompt_sem_hifen_e_com_ida_e_volta_exata():
    text = "-flag: ação & coração + #x 100% \"aspas\" 'simples'\nlinha com --dois-hifens\t_~."
    encoded = studio_vscode.encode_prompt(text)
    assert "-" not in encoded and "+" not in encoded and "\n" not in encoded and " " not in encoded
    assert unquote(encoded) == text


def test_monta_a_mensagem_corp_e_a_comum():
    kwargs = {"speckit_sequence": "a -> b"}
    corp = studio_vscode.build_message("ctx", corp=True, us_id=12, use_speckit=True, **kwargs)
    assert corp == f"/corp-work-item 12\n\n{studio_vscode.CORP_CONTEXT_HEADER}\nctx"
    assert studio_vscode.build_message("ctx", corp=False, us_id=None, use_speckit=False, **kwargs) == "ctx"
    marked = studio_vscode.build_message("ctx", corp=False, us_id=None, use_speckit=True, **kwargs)
    assert marked.endswith("a -> b.") and marked.startswith("ctx")
    already = "faça /speckit-specify agora"
    assert studio_vscode.build_message(already, corp=False, us_id=None, use_speckit=True, **kwargs) == already


@pytest.mark.parametrize(
    ("catalog_path", "items", "expected"),
    [
        ("~/Pessoal/StarLabs", [{"id": "x", "root": "Pessoal", "relative_path": "StarLabs"}], "x"),
        ("/home/u/Corp/a/b/", [{"id": "y", "root": "Corp", "relative_path": "a/b"}], "y"),
        ("/home/u/Pessoal", [{"id": "z", "root": "Pessoal", "relative_path": "."}], "z"),
        ("~/Pessoal/StarLabs", [{"id": "w", "root": "Corp", "relative_path": "StarLabs"}], None),
        (
            "/h/Pessoal/App",
            [
                {"id": "1", "root": "Pessoal", "relative_path": "App"},
                {"id": "2", "root": "Pessoal", "relative_path": "App"},
            ],
            None,
        ),
        ("/h/XPessoal/App", [{"id": "1", "root": "Pessoal", "relative_path": "App"}], None),
        ("/h/Pessoal/App", [{"id": "", "root": "Pessoal", "relative_path": "App"}], None),
    ],
)
def test_casa_o_projeto_do_catalogo_com_o_do_host(catalog_path, items, expected):
    assert studio_vscode.match_host_project(catalog_path, items) == expected


# --------------------------------------------------------------------------- override `workspace` (v2, D-07)

OVERRIDE_PATH = "../produto.code-workspace"


@pytest.mark.asyncio
async def test_override_do_catalogo_vai_no_corpo_assinado_so_com_o_toggle_ligado(client, session_factory, host):
    await _add_project(session_factory, workspace=OVERRIDE_PATH)
    session_id = await _seed(session_factory)
    with_toggle = await _hash(client, session_id, use_workspace=True)
    assert (await _launch(client, session_id, with_toggle)).status_code == 200
    body = _sent_body(host)
    assert body["workspace"] == OVERRIDE_PATH and body["use_workspace"] is True
    without_toggle = await _hash(client, session_id, use_workspace=False)
    assert (await _launch(client, session_id, without_toggle)).status_code == 200
    body = _sent_body(host)
    assert "workspace" not in body and body["use_workspace"] is False


@pytest.mark.asyncio
async def test_projeto_sem_override_nao_manda_o_campo_e_o_host_detecta(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    assert (await _launch(client, session_id, await _hash(client, session_id, use_workspace=True))).status_code == 200
    assert "workspace" not in _sent_body(host)


@pytest.mark.asyncio
async def test_opcoes_e_previa_mostram_o_nome_do_workspace_do_catalogo(client, session_factory, host):
    await _add_project(session_factory, workspace=OVERRIDE_PATH)
    await _add_project(session_factory, "livre", name="Livre", aliases=["livre"], path="/home/dev/livre")
    session_id = await _seed(session_factory, project_id="bussola")
    options = (await client.get(f"{BASE}/sessions/{session_id}/launch-options")).json()
    assert options["ides"]["vscode"]["workspace"] == "produto.code-workspace"
    assert OVERRIDE_PATH not in str(options)
    preview = (await _preview(client, session_id, use_workspace=True)).json()["preview"]
    assert "produto.code-workspace" in preview["summary"] and OVERRIDE_PATH not in preview["summary"]
    plain = (await _preview(client, session_id, "livre", use_workspace=True)).json()["preview"]
    assert "workspace, se houver" in plain["summary"]


@pytest.mark.asyncio
async def test_host_recusa_override_e_o_lancamento_falha_com_erro_de_dominio(client, session_factory, host):
    await _add_project(session_factory, workspace=OVERRIDE_PATH)
    session_id = await _seed(session_factory)
    host.result = {**_ok_result(), "status": "error", "error_code": "INVALID_PARAMS", "speech": "Workspace inválido."}
    response = await _launch(client, session_id, await _hash(client, session_id, use_workspace=True))
    assert response.status_code == 502 and response.json()["detail"]["code"] == "host_failed"
    again = await _hash(client, session_id, use_workspace=False)  # desmarcar o workspace é o caminho de saída
    host.result = _ok_result()
    assert (await _launch(client, session_id, again)).status_code == 200
