"""Estúdio de Prompt (ADR 0027), v3: worktree nova no VS Code para projetos pessoais (`git.worktree.add`, R2).

Nada chama o host agent nem o git: `desktop_host.local_action` e `list_local_projects` são mockados. O que se prova:
prévia com branch/base, recusa de projeto restrito antes de qualquer chamada ao host, ordem das duas chamadas R2
(criar a worktree e abrir o VS Code nela), aprovação assinada só dentro do gesto humano, falhas parciais com nova
tentativa, idempotência, flag do agente e que a branch (derivada da descrição) não vai a evento, AuditLog nem log.
"""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock
from urllib.parse import unquote

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import AuditLog, AuroraSessionEvent
from app.services import approval_token, desktop_host, studio_vscode
from tests.test_studio_launch import APPROVED, _add_project, _code, _events, _seed
from tests.test_studio_vscode import (
    HOST_ID,
    TARGET_PATH,
    _hash,
    _launch,
    _corp,
    _preview,
)

SLUG_WORD = "descricao-sentinela"  # primeiras palavras da descrição (GOAL) que viram o resumo da branch
CALLS: list[tuple[str, str, bool]] = []


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(get_settings(), "aurora_session_execution_enabled", True)
    monkeypatch.setenv(approval_token.SECRET_ENV, "s" * 40)
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_VSCODE_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_GIT_ENABLED", "true")
    approval_token.reset_replay_cache()
    CALLS.clear()
    yield
    approval_token.reset_replay_cache()


def _git_ok(branch: str, **extra) -> dict:
    evidence = {
        "project": "bussola",
        "branch": branch,
        "worktree": branch.removeprefix("aurora/"),
        "base": "main",
        "reused": False,
        "excluded": True,
        **extra,
    }
    return {
        "agent": "git",
        "verb": "worktree.add",
        "status": "ok",
        "risk": "R2",
        "evidence": evidence,
        "speech": "Criei.",
    }


def _open_ok(target: str = "worktree") -> dict:
    evidence = {"project": "bussola", "launcher": "code-cli", "target": target, "workspace": "", "prompt_chars": 10}
    return {
        "agent": "vscode",
        "verb": "claude.open",
        "status": "ok",
        "risk": "R2",
        "evidence": evidence,
        "speech": "ok",
    }


class Host:
    """Host agent simulado: responde por verbo e registra (agente, verbo, aprovado dentro do gesto humano)."""

    def __init__(self) -> None:
        self.git = None  # resultado/ exceção do git.worktree.add (None = ok com a branch pedida)
        self.open = _open_ok()
        self.action = AsyncMock(side_effect=self._answer)

    async def _answer(self, agent, verb, params, **kwargs):
        CALLS.append((agent, verb, approval_token.is_user_confirmed()))
        outcome = self.git if agent == "git" else self.open
        if isinstance(outcome, Exception):
            raise outcome
        if agent == "git" and outcome is None:
            return _git_ok(params["branch"])
        return outcome

    def bodies(self, agent: str) -> list[dict]:
        return [call.args[2] for call in self.action.call_args_list if call.args[0] == agent]


@pytest.fixture
def host(monkeypatch):
    fake = Host()
    projects = AsyncMock(
        return_value={
            "projects": [
                {"id": HOST_ID, "name": "bussola", "root": "dev", "relative_path": "bussola"},
                {"id": "b" * 24, "name": "api", "root": "Corp", "relative_path": "portal/api"},
            ]
        }
    )
    monkeypatch.setattr(desktop_host, "local_action", fake.action)
    monkeypatch.setattr(desktop_host, "list_local_projects", projects)
    return fake


async def _worktree_preview(client, session_id: str, project_id: str = "bussola", **extra):
    return await _preview(client, session_id, project_id, new_worktree=True, **extra)


async def _worktree_hash(client, session_id: str, project_id: str = "bussola", **extra) -> str:
    response = await _worktree_preview(client, session_id, project_id, **extra)
    assert response.status_code == 200, response.text
    return response.json()["launch_hash"]


# --------------------------------------------------------------------------- prévia


@pytest.mark.asyncio
async def test_previa_mostra_branch_base_e_proibicoes_da_worktree_sem_chamar_o_host(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    response = await _worktree_preview(client, session_id)
    assert response.status_code == 200, response.text
    body = response.json()["preview"]
    assert body["new_worktree"] is True and body["base_branch"] == "main"
    assert body["branch_pattern"].startswith("aurora/estudio-") and body["branch_pattern"].endswith(session_id[:8])
    assert (
        SLUG_WORD in body["branch_pattern"]
        and body["branch_pattern"] in body["summary"]
        and "sem push" in body["summary"]
    )
    assert any("Sem push" in item for item in body["prohibitions"])
    assert body["acceptance_criteria"] == [] and body["use_workspace"] is False
    host.action.assert_not_called()


@pytest.mark.asyncio
async def test_previa_sem_worktree_continua_sem_branch_nem_base(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    body = (await _preview(client, session_id)).json()["preview"]
    assert body["new_worktree"] is False and body["branch_pattern"] == "" and body["base_branch"] == ""


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "overrides",
    [{"risk": "restricted"}, {"project_group": "corp"}],
    ids=["risk-restricted", "grupo-corp"],
)
async def test_projeto_restrito_nao_ganha_worktree_nem_na_previa_nem_no_host(client, session_factory, host, overrides):
    await _add_project(session_factory, "corp", name="Portal API", path=TARGET_PATH, orca_repo=None, **overrides)
    session_id = await _seed(session_factory, project_id="corp")
    response = await _worktree_preview(client, session_id, "corp")
    assert response.status_code == 403 and _code(response) == "project_restricted"
    denied = await _events(session_factory, session_id, "studio.launch_denied")
    assert len(denied) == 1 and denied[0].payload["reason"] == "project_restricted"
    host.action.assert_not_called()


@pytest.mark.asyncio
async def test_corp_completo_continua_abrindo_so_a_pasta_e_recusa_worktree(client, session_factory, host):
    await _corp(session_factory)
    session_id = await _seed(session_factory, project_id="corp")
    assert (await _worktree_preview(client, session_id, "corp", us_id=2048)).status_code == 403
    launch_hash = await _hash(client, session_id, "corp", us_id=2048)
    assert (await _launch(client, session_id, launch_hash)).status_code == 200
    assert [call[:2] for call in CALLS] == [("vscode", "claude.open")]


@pytest.mark.asyncio
async def test_worktree_exige_branch_base_no_catalogo(client, session_factory, host):
    await _add_project(session_factory, default_branch=None)
    session_id = await _seed(session_factory)
    response = await _worktree_preview(client, session_id)
    assert response.status_code == 409 and _code(response) == "project_not_executable"


# --------------------------------------------------------------------------- lançamento


@pytest.mark.asyncio
async def test_lancamento_cria_a_worktree_e_abre_o_vscode_nela_com_duas_aprovacoes_no_gesto_humano(
    client, session_factory, host, caplog
):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _worktree_hash(client, session_id, use_workspace=True)
    caplog.set_level(logging.DEBUG)
    response = await _launch(client, session_id, launch_hash)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["target"] == "worktree" and body["workspace"] is None and body["reused"] is False
    assert body["branch"].startswith("aurora/estudio-") and SLUG_WORD in body["branch"]
    assert CALLS == [("git", "worktree.add", True), ("vscode", "claude.open", True)]
    git_body = host.bodies("git")[0]
    assert git_body == {"project_id": HOST_ID, "branch": body["branch"]}  # sem caminho, sem base: o host decide
    open_body = host.bodies("vscode")[0]
    assert open_body["worktree"] == body["branch"].removeprefix("aurora/") and open_body["use_workspace"] is False
    assert "workspace" not in open_body and unquote(open_body["prompt_enc"]) == APPROVED
    first, second = host.action.call_args_list
    assert first.kwargs["approved"] is True and second.kwargs["approved"] is True


@pytest.mark.asyncio
async def test_branch_e_deterministica_por_sessao_e_igual_a_da_previa(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    preview = (await _worktree_preview(client, session_id)).json()
    launch = (await _launch(client, session_id, preview["launch_hash"])).json()
    assert launch["branch"] == preview["preview"]["branch_pattern"]
    assert studio_vscode.worktree_branch(session_id, "Quero exportar CSV!") == (
        f"aurora/estudio-quero-exportar-csv-{session_id[:8]}"
    )


@pytest.mark.asyncio
async def test_branch_nao_vai_a_evento_auditlog_nem_log(client, session_factory, host, caplog):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _worktree_hash(client, session_id)
    caplog.set_level(logging.DEBUG)
    assert (await _launch(client, session_id, launch_hash)).status_code == 200
    async with session_factory() as db:
        audits = list((await db.execute(select(AuditLog))).scalars())
        events = list((await db.execute(select(AuroraSessionEvent))).scalars())
    actions = {item.action for item in audits}
    assert {
        "aurora.studio.launch_vscode",
        "aurora.local.git.worktree.add",
        "aurora.local.vscode.claude.open",
    } <= actions
    for text in (str([a.metadata_json for a in audits]), str([e.payload for e in events]), caplog.text):
        assert SLUG_WORD not in text and "aurora/estudio-" not in text
    confirmed = await _events(session_factory, session_id, "studio.launch_confirmed")
    assert confirmed[0].payload["new_worktree"] is True and confirmed[0].payload["target"] == "worktree"


@pytest.mark.asyncio
async def test_recusa_do_host_na_worktree_nao_abre_o_vscode_e_permite_tentar_de_novo(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _worktree_hash(client, session_id)
    host.git = {
        "agent": "git",
        "verb": "worktree.add",
        "status": "denied",
        "risk": "R2",
        "speech": "Projeto restrito (R3): a Aurora não cria worktree aqui.",
        "error_code": "POLICY_DENIED",
    }
    response = await _launch(client, session_id, launch_hash)
    assert response.status_code == 403 and _code(response) == "policy_denied"
    assert [call[:2] for call in CALLS] == [("git", "worktree.add")]
    failed = await _events(session_factory, session_id, "studio.launch_failed")
    assert failed[0].payload == {"reason": "policy_denied", "error_code": "POLICY_DENIED"}
    host.git = None
    assert (await _launch(client, session_id, launch_hash)).status_code == 200


@pytest.mark.asyncio
async def test_falha_ao_abrir_o_vscode_depois_de_criar_a_worktree_repete_so_com_reaproveitamento(
    client, session_factory, host
):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _worktree_hash(client, session_id)
    host.open = {
        "agent": "vscode",
        "verb": "claude.open",
        "status": "error",
        "risk": "R2",
        "speech": "falhou",
        "error_code": "APP_NOT_FOUND",
    }
    assert (await _launch(client, session_id, launch_hash)).status_code == 502
    host.open = _open_ok()
    retry = await _launch(client, session_id, launch_hash)
    assert retry.status_code == 200, retry.text
    # a nova tentativa repete as duas chamadas (o host é idempotente e devolve `reused=true` na worktree existente)
    assert [call[:2] for call in CALLS] == [
        ("git", "worktree.add"),
        ("vscode", "claude.open"),
        ("git", "worktree.add"),
        ("vscode", "claude.open"),
    ]


@pytest.mark.asyncio
async def test_host_que_confirma_outra_worktree_e_rejeitado_sem_abrir_o_vscode(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _worktree_hash(client, session_id)
    host.git = _git_ok("aurora/estudio-outra-coisa-00000000")
    response = await _launch(client, session_id, launch_hash)
    assert response.status_code == 502 and _code(response) == "host_failed"
    assert [call[:2] for call in CALLS] == [("git", "worktree.add")]


@pytest.mark.asyncio
async def test_agente_git_desligado_vira_503_com_o_nome_da_flag(client, session_factory, host, monkeypatch):
    monkeypatch.setenv("LOCAL_AGENT_GIT_ENABLED", "false")
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _worktree_hash(client, session_id)
    response = await _launch(client, session_id, launch_hash)
    assert response.status_code == 503 and _code(response) == "host_disabled"
    assert "LOCAL_AGENT_GIT_ENABLED" in response.text and CALLS == []


@pytest.mark.asyncio
async def test_sem_confirmacao_humana_nada_e_criado(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _worktree_hash(client, session_id)
    response = await _launch(client, session_id, launch_hash, confirmed=False)
    assert response.status_code == 403 and _code(response) == "approval_required" and CALLS == []


@pytest.mark.asyncio
async def test_execucao_desligada_recusa_antes_de_criar_a_worktree(client, session_factory, host, monkeypatch):
    monkeypatch.setattr(get_settings(), "aurora_session_execution_enabled", False)
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _worktree_hash(client, session_id)
    response = await _launch(client, session_id, launch_hash)
    assert response.status_code == 403 and _code(response) == "execution_disabled" and CALLS == []


@pytest.mark.asyncio
async def test_confirmacao_repetida_nao_cria_de_novo(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _worktree_hash(client, session_id)
    first = await _launch(client, session_id, launch_hash)
    again = await _launch(client, session_id, launch_hash)
    assert first.status_code == again.status_code == 200
    assert again.json()["reused"] is True and again.json()["branch"] == first.json()["branch"]
    assert len(CALLS) == 2  # só a primeira confirmação falou com o host


@pytest.mark.asyncio
async def test_previa_de_worktree_e_previa_sem_worktree_tem_hashes_diferentes(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    assert await _worktree_hash(client, session_id) != await _hash(client, session_id)
