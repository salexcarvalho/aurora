"""Estúdio de Prompt (ADR 0027), fase 3: opções, prévia e lançamento no Orca.

Nada chama LLM nem o host agent: a sessão aprovada é semeada no banco e `desktop_host.orca_dispatch` é mockado
(ou provado como não chamado). O lançamento só cria a tarefa e faz o dispatch; executar exige o gesto humano seguinte.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.config import get_settings
from app.main import app
from app.models import (
    AuditLog,
    AuroraSession,
    AuroraSessionContext,
    AuroraSessionEvent,
    AuroraSessionTask,
    AuroraStudioRound,
    OrcaRun,
    Project,
    User,
    UserRole,
)
from app.services import approval_token, auth, desktop_host, studio_guards, studio_launch
from app.services import studio_prompts as prompts

BASE = "/api/aurora/studio"
SESSIONS = "/api/aurora/sessions"
SECRET = "s" * 40
SENTINEL = "PROMPT-SENTINELA"
GOAL = "DESCRICAO-SENTINELA exportar csv no historico do Bussola"
APPROVED = f"{SENTINEL} objetivo: exportar csv.\n## Critérios de aceite\n- 403 sem permissão\n- pytest -q passa\n"
APPROVED_HASH = prompts.text_hash(APPROVED)
REPO = "/home/dev/bussola"
WORKTREE = "/home/dev/orca/workspaces/bussola/aurora-session-x"
SONNET = "claude-sonnet-5-5"


@pytest.fixture(autouse=True)
def _execution_enabled(monkeypatch):
    monkeypatch.setattr(get_settings(), "aurora_session_execution_enabled", True)
    monkeypatch.setenv(approval_token.SECRET_ENV, SECRET)
    approval_token.reset_replay_cache()
    yield
    approval_token.reset_replay_cache()


@pytest.fixture
def host(monkeypatch):
    mock = AsyncMock(return_value={"ok": True, "worktree_path": WORKTREE, "branch": "aurora/session-x", "name": "n"})
    monkeypatch.setattr(desktop_host, "orca_dispatch", mock, raising=False)
    return mock


async def _add_project(session_factory, project_id: str = "bussola", **overrides) -> None:
    data = {
        "id": project_id,
        "name": "Bússola",
        "aliases": ["bussola"],
        "path": REPO,
        "default_branch": "main",
        "risk": "normal",
        "orca_repo": "bussola",
        "project_group": "pessoal",
    }
    async with session_factory() as session:
        session.add(Project(**{**data, **overrides}))
        await session.commit()


async def _owner_id(session_factory, email: str = "owner@example.com") -> str:
    async with session_factory() as session:
        return await session.scalar(select(User.id).where(User.email == email))


async def _seed(session_factory, text: str | None = APPROVED, email: str = "owner@example.com", **session) -> str:
    """Sessão do Estúdio com uma rodada concluída e (se `text`) aprovada."""
    owner = await _owner_id(session_factory, email)
    async with session_factory() as db:
        sess = AuroraSession(title="Estúdio: x", orchestrator_model="claude-opus-5-5", owner_user_id=owner, **session)
        db.add(sess)
        await db.flush()
        db.add(AuroraSessionContext(session_id=sess.id, kind="goal", content=GOAL, active=True))
        db.add(
            AuroraStudioRound(
                session_id=sess.id,
                round_no=1,
                status="completed",
                prompt_text=text or "rascunho",
                prompt_hash=prompts.text_hash(text or "rascunho"),
                findings={"gaps": [{"text": "LACUNA-SENTINELA formato", "role": "analista", "rubric_rule": None}]},
                approved_text=text,
                approved_hash=prompts.text_hash(text) if text else None,
                approved_at=auth_now() if text else None,
            )
        )
        await db.commit()
        return sess.id


def auth_now():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc)


async def _preview(client, session_id: str, project_id: str = "bussola", **extra):
    body = {"project_id": project_id, "ide": "orca", "new_worktree": True, **extra}
    return await client.post(f"{BASE}/sessions/{session_id}/launch/preview", json=body)


async def _launch(client, session_id: str, project_id: str = "bussola", **extra) -> str:
    previewed = await _preview(client, session_id, project_id, **extra)
    assert previewed.status_code == 200, previewed.text
    return previewed.json()["launch_hash"]


async def _events(session_factory, session_id: str, prefix: str = "") -> list[AuroraSessionEvent]:
    async with session_factory() as db:
        query = select(AuroraSessionEvent).where(AuroraSessionEvent.session_id == session_id)
        return [
            item
            for item in (await db.execute(query.order_by(AuroraSessionEvent.id))).scalars()
            if item.type.startswith(prefix)
        ]


async def _tasks(session_factory, session_id: str) -> list[AuroraSessionTask]:
    async with session_factory() as db:
        query = select(AuroraSessionTask).where(AuroraSessionTask.session_id == session_id)
        return list((await db.execute(query)).scalars())


def _code(response) -> str:
    return response.json()["detail"]["code"]


# --------------------------------------------------------------------------- opções (AC6)


@pytest.mark.asyncio
async def test_opcoes_exigem_prompt_aprovado(client, session_factory):
    session_id = await _seed(session_factory, text=None)
    response = await client.get(f"{BASE}/sessions/{session_id}/launch-options")
    assert response.status_code == 409 and _code(response) == "not_approved"


@pytest.mark.asyncio
async def test_opcoes_sugerem_projeto_por_alias_e_expoem_so_o_necessario(client, session_factory):
    await _add_project(session_factory)
    await _add_project(session_factory, "outro", name="Outro", aliases=["zeta"])
    session_id = await _seed(session_factory)
    body = (await client.get(f"{BASE}/sessions/{session_id}/launch-options")).json()
    assert [item["id"] for item in body["suggested_projects"]] == ["bussola"]
    assert {item["id"] for item in body["projects"]} == {"bussola", "outro"}
    assert body["project"] is None and body["default_ide"] is None and body["requires_us_id"] is False
    assert body["ides"]["orca"]["available"] is True
    assert body["ides"]["vscode"]["available"] is True and body["ides"]["vscode"]["reason"] is None
    assert body["execution_enabled"] is True and body["prompt_hash"] == APPROVED_HASH
    assert REPO not in str(body) and "path" not in body["projects"][0]


@pytest.mark.asyncio
async def test_ide_padrao_por_grupo_corp_vscode_demais_orca(client, session_factory):
    await _add_project(session_factory, "corp", name="Corp X", project_group="corp", risk="restricted")
    await _add_project(session_factory, "sem-orca", name="Sem Orca", orca_repo=None)
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    projects = {
        item["id"]: item
        for item in (await client.get(f"{BASE}/sessions/{session_id}/launch-options")).json()["projects"]
    }
    assert projects["corp"]["default_ide"] == "vscode" and projects["corp"]["restricted"] is True
    assert projects["corp"]["orca_available"] is False and "R3" in projects["corp"]["orca_reason"]
    assert projects["bussola"]["default_ide"] == "orca" and projects["bussola"]["orca_available"] is True
    assert projects["sem-orca"]["default_ide"] == "vscode" and projects["sem-orca"]["orca_available"] is False


@pytest.mark.asyncio
async def test_opcoes_de_sessao_corp_pedem_id_da_us(client, session_factory):
    await _add_project(session_factory, "corp", name="Corp X", project_group="corp", risk="restricted")
    session_id = await _seed(session_factory, project_id="corp")
    body = (await client.get(f"{BASE}/sessions/{session_id}/launch-options")).json()
    assert body["requires_us_id"] is True and body["default_ide"] == "vscode" and body["project"]["id"] == "corp"
    assert body["use_speckit"] is False and body["ides"]["orca"]["available"] is False


# --------------------------------------------------------------------------- prévia


@pytest.mark.asyncio
async def test_previa_nao_cria_tarefa_nem_chama_host_e_audita_sem_conteudo(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    response = await _preview(client, session_id)
    assert response.status_code == 200, response.text
    body = response.json()
    preview = body["preview"]
    assert len(body["launch_hash"]) == 32 and preview["prompt_hash"] == APPROVED_HASH
    assert preview["acceptance_criteria"] == ["403 sem permissão", "pytest -q passa"]
    assert preview["executor_model"] == SONNET and preview["base_branch"] == "main"
    assert any("push" in item for item in preview["prohibitions"]) and preview["execution_enabled"] is True
    assert preview["command"] is None and preview["warnings"] == []
    assert await _tasks(session_factory, session_id) == []
    host.assert_not_called()
    events = await _events(session_factory, session_id, "studio.launch_")
    assert [item.type for item in events] == ["studio.launch_previewed"]
    assert events[0].payload["launch_hash"] == body["launch_hash"] and events[0].payload["corp"] is False
    async with session_factory() as db:
        audits = list(
            (await db.execute(select(AuditLog).where(AuditLog.action.like("aurora.studio.launch%")))).scalars()
        )
    assert audits and not any(SENTINEL in str(item.metadata_json) for item in audits)
    assert not any(SENTINEL in str(item.payload) for item in events)


@pytest.mark.asyncio
async def test_previa_hash_muda_com_as_escolhas(client, session_factory):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    first = await _launch(client, session_id)
    assert first == await _launch(client, session_id)
    assert first != await _launch(client, session_id, use_speckit=True)


@pytest.mark.asyncio
async def test_previa_projeto_restrito_403_e_evento_denied(client, session_factory):
    await _add_project(session_factory, "corp", name="Corp X", project_group="corp", risk="restricted")
    session_id = await _seed(session_factory)
    response = await _preview(client, session_id, "corp")
    assert response.status_code == 403 and _code(response) == "project_restricted"
    assert "R3" in response.json()["detail"]["message"]
    denied = await _events(session_factory, session_id, "studio.launch_denied")
    assert (
        len(denied) == 1
        and denied[0].payload["corp"] is True
        and denied[0].payload["reason"] == "project_restricted"
    )


@pytest.mark.asyncio
async def test_confirmar_previa_de_vscode_no_orca_e_recusado(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    previewed = await _preview(client, session_id, ide="vscode", new_worktree=False)
    assert previewed.status_code == 200, previewed.text
    response = await client.post(
        f"{BASE}/sessions/{session_id}/launch/orca", json={"launch_hash": previewed.json()["launch_hash"]}
    )
    assert response.status_code == 409 and _code(response) == "ide_unavailable"
    host.assert_not_called()


@pytest.mark.asyncio
async def test_previa_recusas_de_dominio(client, session_factory):
    await _add_project(session_factory, "sem-path", name="Sem Path", path=None)
    await _add_project(session_factory, "sem-orca", name="Sem Orca", orca_repo=None)
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    missing = await _preview(client, session_id, "nao-existe")
    assert missing.status_code == 422 and _code(missing) == "project_not_found"
    for project_id in ("sem-path", "sem-orca"):
        response = await _preview(client, session_id, project_id)
        assert response.status_code == 409 and _code(response) == "project_not_executable", project_id
    reuse = await _preview(client, session_id, new_worktree=False)
    assert reuse.status_code == 422 and _code(reuse) == "new_worktree_required"


@pytest.mark.asyncio
async def test_sem_criterio_de_aceite_bloqueia_com_no_acceptance_criteria(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory, text="Exporte o csv do histórico com cuidado.")
    response = await _preview(client, session_id)
    assert response.status_code == 422 and _code(response) == "no_acceptance_criteria"
    assert await _tasks(session_factory, session_id) == []


@pytest.mark.asyncio
async def test_previa_avisa_speckit_citado_sem_a_opcao(client, session_factory):
    await _add_project(session_factory)
    text = f"{APPROVED}Depois rode /speckit-plan.\n"
    session_id = await _seed(session_factory, text=text)
    warnings = (await _preview(client, session_id)).json()["preview"]["warnings"]
    assert warnings and "Spec Kit" in warnings[0]
    assert (await _preview(client, session_id, use_speckit=True)).json()["preview"]["warnings"] == []


# --------------------------------------------------------------------------- lançamento (AC7)


@pytest.mark.asyncio
async def test_lancamento_cria_tarefa_despacha_e_nao_executa(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _launch(client, session_id)
    response = await client.post(f"{BASE}/sessions/{session_id}/launch/orca", json={"launch_hash": launch_hash})
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["reused"] is False and body["project_id"] == "bussola" and len(body["packet_hash"]) == 64
    assert body["branch"].startswith("aurora/session-")
    host.assert_not_called()
    [task] = await _tasks(session_factory, session_id)
    assert task.id == body["task_id"] and task.status == "in_progress" and task.executor_model == SONNET
    assert task.objective == APPROVED.strip() or task.objective == APPROVED
    assert task.acceptance_criteria == ["403 sem permissão", "pytest -q passa"] and task.sensitive_actions == []
    assert "LACUNA-SENTINELA" in task.minimal_context and prompts.SPECKIT_SEQUENCE not in task.minimal_context
    assert task.worktree and task.worktree.startswith("aurora-session-")
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(OrcaRun)) == 0
        assert (await db.get(AuroraSession, session_id)).project_id == "bussola"
    types = [item.type for item in await _events(session_factory, session_id)]
    assert "session.project_set" in types and "task.dispatched" in types and "studio.launch_confirmed" in types
    detail = (await client.get(f"{BASE}/sessions/{session_id}")).json()
    assert detail["launch"]["task_id"] == task.id and detail["launch"]["ide"] == "orca"
    assert detail["launch"]["launch_hash"] == launch_hash


@pytest.mark.asyncio
async def test_lancamento_depois_executa_pelo_fluxo_existente_com_token_de_uso_unico(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _launch(client, session_id)
    task_id = (
        await client.post(f"{BASE}/sessions/{session_id}/launch/orca", json={"launch_hash": launch_hash})
    ).json()["task_id"]
    denied = await client.post(f"{SESSIONS}/tasks/{task_id}/execute")
    assert denied.status_code == 403 and _code(denied) == "approval_required"
    host.assert_not_called()
    approval = (await client.post(f"{SESSIONS}/tasks/{task_id}/execute-approval")).json()
    executed = await client.post(
        f"{SESSIONS}/tasks/{task_id}/execute", headers={approval["header"]: approval["approval_token"]}
    )
    assert executed.status_code == 201, executed.text
    host.assert_awaited_once()
    prompt = host.await_args.kwargs["prompt"]
    assert "exportar csv" in prompt and "Sem push" in prompt and host.await_args.kwargs["repo_path"] == REPO
    session_detail = (await client.get(f"{SESSIONS}/{session_id}")).json()
    assert [run["session_task_id"] for run in session_detail["runs"]] == [task_id]


@pytest.mark.asyncio
async def test_lancamento_e_idempotente_por_launch_hash(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _launch(client, session_id)
    url = f"{BASE}/sessions/{session_id}/launch/orca"
    first = (await client.post(url, json={"launch_hash": launch_hash})).json()
    second = await client.post(url, json={"launch_hash": launch_hash})
    assert second.status_code == 201 and second.json()["task_id"] == first["task_id"]
    assert second.json()["reused"] is True and second.json()["packet_hash"] == first["packet_hash"]
    assert len(await _tasks(session_factory, session_id)) == 1


@pytest.mark.asyncio
async def test_lancamentos_simultaneos_criam_uma_so_tarefa(client, session_factory, host, monkeypatch):
    """Dois POSTs ao mesmo tempo: o segundo espera o primeiro e recebe o resultado dele (`reused`), sem 2ª tarefa."""
    original = studio_launch._create_and_dispatch
    calls = []

    async def slow_create(*args, **kwargs):
        calls.append(1)
        await asyncio.sleep(0.2)  # alarga a janela da corrida entre "já existe?" e "gravar"
        return await original(*args, **kwargs)

    monkeypatch.setattr(studio_launch, "_create_and_dispatch", slow_create)
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _launch(client, session_id)
    url = f"{BASE}/sessions/{session_id}/launch/orca"
    responses = await asyncio.gather(*(client.post(url, json={"launch_hash": launch_hash}) for _ in range(3)))
    assert [item.status_code for item in responses] == [201, 201, 201]
    assert sorted(item.json()["reused"] for item in responses) == [False, True, True]
    assert len({item.json()["task_id"] for item in responses}) == 1
    assert len(calls) == 1
    assert len(await _tasks(session_factory, session_id)) == 1
    assert len(await _events(session_factory, session_id, "studio.launch_confirmed")) == 1
    assert studio_guards.active_lock_keys() == 0  # o dicionário de locks não vaza chaves


@pytest.mark.asyncio
async def test_lancamento_com_flag_desligada_403_execution_disabled(client, session_factory, host, monkeypatch):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _launch(client, session_id)
    monkeypatch.setattr(get_settings(), "aurora_session_execution_enabled", False)
    response = await client.post(f"{BASE}/sessions/{session_id}/launch/orca", json={"launch_hash": launch_hash})
    assert response.status_code == 403 and _code(response) == "execution_disabled"
    assert await _tasks(session_factory, session_id) == []
    denied = await _events(session_factory, session_id, "studio.launch_denied")
    assert denied and denied[0].payload["reason"] == "execution_disabled"
    host.assert_not_called()


@pytest.mark.asyncio
async def test_lancamento_exige_previa_e_recusa_hash_desconhecido(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    response = await client.post(f"{BASE}/sessions/{session_id}/launch/orca", json={"launch_hash": "0" * 32})
    assert response.status_code == 409 and _code(response) == "launch_not_previewed"
    assert await _tasks(session_factory, session_id) == []


@pytest.mark.asyncio
async def test_lancamento_recusa_previa_velha_se_o_texto_aprovado_mudou(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _launch(client, session_id)
    async with session_factory() as db:
        rnd = await db.scalar(select(AuroraStudioRound).where(AuroraStudioRound.session_id == session_id))
        rnd.approved_text = f"{APPROVED}- novo critério\n"
        rnd.approved_hash = prompts.text_hash(rnd.approved_text)
        await db.commit()
    response = await client.post(f"{BASE}/sessions/{session_id}/launch/orca", json={"launch_hash": launch_hash})
    assert response.status_code == 409 and _code(response) == "launch_stale"
    assert await _tasks(session_factory, session_id) == []


@pytest.mark.asyncio
async def test_lancamento_revalida_projeto_restrito_depois_da_previa(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _launch(client, session_id)
    async with session_factory() as db:
        (await db.get(Project, "bussola")).risk = "restricted"
        await db.commit()
    response = await client.post(f"{BASE}/sessions/{session_id}/launch/orca", json={"launch_hash": launch_hash})
    assert response.status_code == 403 and _code(response) == "project_restricted"
    assert await _tasks(session_factory, session_id) == []
    host.assert_not_called()


@pytest.mark.asyncio
async def test_speckit_so_entra_no_pacote_quando_marcado(client, session_factory, host):
    await _add_project(session_factory)
    marked = await _seed(session_factory)
    plain = await _seed(session_factory)
    for session_id, extra in ((marked, {"use_speckit": True}), (plain, {})):
        launch_hash = await _launch(client, session_id, **extra)
        assert (
            await client.post(f"{BASE}/sessions/{session_id}/launch/orca", json={"launch_hash": launch_hash})
        ).status_code == 201
    [with_speckit] = await _tasks(session_factory, marked)
    [without] = await _tasks(session_factory, plain)
    assert prompts.SPECKIT_SEQUENCE in with_speckit.minimal_context
    assert prompts.SPECKIT_MARKER not in without.minimal_context


@pytest.mark.asyncio
async def test_conteudo_do_prompt_nao_vai_para_eventos_studio_nem_auditoria(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _launch(client, session_id)
    await client.post(f"{BASE}/sessions/{session_id}/launch/orca", json={"launch_hash": launch_hash})
    for item in await _events(session_factory, session_id, "studio."):
        assert "SENTINELA" not in str(item.payload), item.type
    async with session_factory() as db:
        audits = list((await db.execute(select(AuditLog).where(AuditLog.action.like("aurora.studio.%")))).scalars())
    assert audits and not any("SENTINELA" in str(item.metadata_json) for item in audits)


# --------------------------------------------------------------------------- isolamento e RBAC (AC14)


async def _other_client(session_factory, role: str, email: str) -> AsyncClient:
    async with session_factory() as session:
        user = User(email=email, name=role, password_hash=auth.hash_password("strong-password"))
        session.add(user)
        await session.flush()
        session.add(UserRole(user_id=user.id, role_id=role))
        await session.commit()
        token = auth.create_access_token(user, await auth.user_permissions(session, user.id))
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"Authorization": f"Bearer {token}"}
    )


@pytest.mark.asyncio
async def test_sessao_de_outro_usuario_responde_404_nas_rotas_de_lancamento(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    launch_hash = await _launch(client, session_id)
    async with await _other_client(session_factory, "owner", "other@example.com") as other:
        assert (await other.get(f"{BASE}/sessions/{session_id}/launch-options")).status_code == 404
        assert (await _preview(other, session_id)).status_code == 404
        response = await other.post(f"{BASE}/sessions/{session_id}/launch/orca", json={"launch_hash": launch_hash})
        assert response.status_code == 404
    assert await _tasks(session_factory, session_id) == []


@pytest.mark.asyncio
async def test_rbac_viewer_nao_lanca_e_sem_token_401(client, session_factory, host):
    await _add_project(session_factory)
    session_id = await _seed(session_factory)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        assert (await anon.get(f"{BASE}/sessions/{session_id}/launch-options")).status_code == 401
    async with await _other_client(session_factory, "viewer", "viewer2@example.com") as viewer:
        assert (await _preview(viewer, session_id)).status_code == 403
        post = await viewer.post(f"{BASE}/sessions/{session_id}/launch/orca", json={"launch_hash": "0" * 32})
        assert post.status_code == 403


@pytest.mark.asyncio
async def test_sessao_orquestradora_comum_nao_abre_lancamento_do_estudio(client, session_factory):
    created = await client.post(SESSIONS, json={"title": "Comum"})
    session_id = created.json()["id"]
    assert (await client.get(f"{BASE}/sessions/{session_id}/launch-options")).status_code == 404


# --------------------------------------------------------------------------- funções puras


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("## Critérios de aceite\n- a\n- b\n\n## Outro\n- c", ["a", "b"]),
        ("**Critérios de aceite**\n1. um\n2) dois\n", ["um", "dois"]),
        ("Critérios de aceite:\n- [ ] item x\n- [x] item y", ["item x", "item y"]),
        ("Critérios: pytest -q passa", ["pytest -q passa"]),
        ("Acceptance criteria\n* ok\n  * continuação recuada\nFim do texto", ["ok", "continuação recuada"]),
        ("- solto sem título\n- outro", []),
        ("Sem nada útil aqui.", []),
    ],
)
def test_extrai_criterios_de_aceite(text, expected):
    assert prompts.extract_acceptance_criteria(text) == expected


def test_extrai_limites_e_limita_tamanho_dos_itens():
    text = "## Restrições\n- só app/x.py\n- " + "y" * 2000
    items = prompts.extract_limits(text)
    assert items[0] == "só app/x.py" and len(items[1]) == prompts.SECTION_ITEM_MAX_CHARS


def test_sugestao_de_projeto_ignora_acento_e_alias_curto():
    projects = [
        Project(id="a", name="Bússola", aliases=["bussola"]),
        Project(id="b", name="Zé", aliases=["ze"]),
        Project(id="c", name="Agenda Pro", aliases=[]),
    ]
    from app.services import studio_launch

    found = studio_launch.suggest_projects("ajustar a BUSSOLA e o ze, nada de agendamento", projects)
    assert [item.id for item in found] == ["a"]
