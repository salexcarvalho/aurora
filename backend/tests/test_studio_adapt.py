"""Estúdio de Prompt (ADR 0027), v2: rodada de adaptação `corp_adapt` (D-08).

Nenhum teste chama o modelo: `llm.studio_complete` é o fake roteirizável da fase 1. O que se prova: só o Opus roda
(sem revisores), o projeto Corp passa a valer na sessão, o comando `/corp-*` nunca fica no texto, o texto
adaptado exige nova aprovação e os erros de domínio.
"""

from __future__ import annotations

import json

import pytest

from app.config import get_settings
from app.services import llm, studio_squad
from app.services import studio_prompts as prompts
from tests.test_aurora_studio import (
    PROMPT,
    SKILL_BODY,
    FakeStudio,
    _completed,
    _finish,
    _sse,
    _start,
)
from tests.test_studio_launch import BASE, _add_project, _code, _events

ADAPTED = "OBJETIVO-ADAPTADO exportar csv.\n- [DÚVIDA] formato do csv\n"
COMMAND_LINE = "/corp-work-item 4321"


@pytest.fixture
def fake(monkeypatch):
    studio = FakeStudio()
    monkeypatch.setattr(llm, "studio_complete", studio)
    return studio


@pytest.fixture(autouse=True)
def _rubric(tmp_path, monkeypatch):
    skill = tmp_path / "studio-skills" / "karpathy-guidelines"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(f"---\nname: karpathy-guidelines\n---\n{SKILL_BODY}", encoding="utf-8")
    monkeypatch.setattr(get_settings(), "studio_skills_dir", str(tmp_path / "studio-skills"))
    studio_squad._tasks.clear()


async def _corp(session_factory, project_id: str = "corp") -> None:
    await _add_project(
        session_factory, project_id, name="Portal API", aliases=["portal"], project_group="corp", risk="restricted"
    )


async def _approve(client, session_id: str, round_id: str, text: str) -> None:
    response = await client.post(
        f"{BASE}/sessions/{session_id}/approve", json={"round_id": round_id, "prompt_text": text}
    )
    assert response.status_code == 200, response.text


async def _adapt(client, session_id: str, **extra):
    body = {"kind": "corp_adapt", "project_id": "corp", **extra}
    return await client.post(f"{BASE}/sessions/{session_id}/rounds", json=body)


async def _adapted(client, session_id: str) -> dict:
    response = await _adapt(client, session_id)
    assert response.status_code == 202, response.text
    round_id = response.json()["round_id"]
    return await _finish(client, session_id, round_id)


@pytest.mark.asyncio
async def test_adaptacao_roda_so_o_opus_e_nao_deixa_o_comando_no_texto(client, session_factory, fake):
    await _corp(session_factory)
    session_id, round_id, first = await _completed(client)
    await _approve(client, session_id, round_id, first["prompt_text"])
    reviewers_before = fake.roles().count("studio_reviewer")
    fake.chief_prompt = f"{COMMAND_LINE}\n{ADAPTED}"
    rnd = await _adapted(client, session_id)
    assert rnd["kind"] == "corp_adapt" and rnd["round_no"] == 2 and rnd["status"] == "completed"
    assert rnd["prompt_text"] == ADAPTED.strip() and "/corp-" not in rnd["prompt_text"]
    assert rnd["reviewers"] == [] and fake.roles().count("studio_reviewer") == reviewers_before
    assert fake.roles()[-1] == "studio_chief" and len(fake.roles()) == reviewers_before + 2
    call = fake.calls[-1]
    assert call["timeout"] == studio_squad.ADAPT_TIMEOUT_SECONDS and "adaptação" in call["system"]
    assert "NÃO escreva esse comando" in call["system"] and "RUBRICA-SENTINELA" in call["system"]
    assert "<prompt_atual>" in call["user"] and "PROMPT-SENTINELA" in call["user"] and "Portal API" in call["user"]
    assert "Projeto Corp" in call["system"]  # regra: US é a fonte, [DÚVIDA] no lugar de critério inventado


@pytest.mark.asyncio
async def test_projeto_vira_o_da_sessao_e_eventos_nao_levam_texto(client, session_factory, fake):
    await _corp(session_factory)
    session_id, round_id, first = await _completed(client)
    await _approve(client, session_id, round_id, first["prompt_text"])
    await _adapted(client, session_id)
    detail = (await client.get(f"{BASE}/sessions/{session_id}")).json()
    assert detail["project_id"] == "corp" and [item["kind"] for item in detail["rounds"]] == [
        "initial",
        "corp_adapt",
    ]
    changed = await _events(session_factory, session_id, "session.project_set")
    assert [item.payload for item in changed] == [{"from": None, "to": "corp"}]
    requested = (await _events(session_factory, session_id, "studio.round_requested"))[-1].payload
    assert requested["kind"] == "corp_adapt" and requested["base_prompt_len"] == len(PROMPT)
    everything = " ".join(str(item.payload) for item in await _events(session_factory, session_id))
    assert "PROMPT-SENTINELA" not in everything and "OBJETIVO-ADAPTADO" not in everything


@pytest.mark.asyncio
async def test_sse_da_adaptacao_nao_tem_revisores(client, session_factory, fake):
    await _corp(session_factory)
    session_id, _, _ = await _completed(client)
    after = (await client.get(f"{BASE}/sessions/{session_id}/events")).text
    last_id = int(_sse(after)[-1]["id"])
    await _adapted(client, session_id)
    events = _sse((await client.get(f"{BASE}/sessions/{session_id}/events?after={last_id}")).text)
    types = [item["event"] for item in events]
    assert types == ["studio.round_started", "studio.consolidation_started", "studio.round_completed"]
    assert json.loads(events[-1]["data"])["prompt_hash"]


@pytest.mark.asyncio
async def test_texto_adaptado_exige_nova_aprovacao_e_muda_o_aviso_do_lancamento(client, session_factory, fake):
    await _corp(session_factory)
    session_id, round_id, first = await _completed(client)
    await _approve(client, session_id, round_id, first["prompt_text"])
    options = (await client.get(f"{BASE}/sessions/{session_id}/launch-options")).json()
    assert options["approved_corp"] is False
    body = {"project_id": "corp", "ide": "vscode", "new_worktree": False}
    warned = (await client.post(f"{BASE}/sessions/{session_id}/launch/preview", json=body)).json()
    assert any("modo Corp" in item for item in warned["preview"]["warnings"])
    rnd = await _adapted(client, session_id)
    still = (await client.get(f"{BASE}/sessions/{session_id}/launch-options")).json()
    assert still["approved_corp"] is False  # o texto adaptado ainda não foi aprovado
    await _approve(client, session_id, rnd["id"], rnd["prompt_text"])
    done = (await client.get(f"{BASE}/sessions/{session_id}/launch-options")).json()
    assert done["approved_corp"] is True and done["use_speckit"] is False
    clean = (await client.post(f"{BASE}/sessions/{session_id}/launch/preview", json=body)).json()
    assert clean["preview"]["warnings"] == []


@pytest.mark.asyncio
async def test_base_prefere_o_texto_editado_na_tela(client, session_factory, fake):
    await _corp(session_factory)
    session_id, _, _ = await _completed(client)
    response = await _adapt(client, session_id, prompt_text="EDITADO-SENTINELA objetivo manual", instruction="curto")
    await _finish(client, session_id, response.json()["round_id"])
    assert "EDITADO-SENTINELA" in fake.calls[-1]["user"] and "<instrucao>" in fake.calls[-1]["user"]


@pytest.mark.asyncio
async def test_erros_de_dominio(client, session_factory, fake):
    await _corp(session_factory)
    await _add_project(session_factory)  # pessoal
    session_id, _, _ = await _completed(client)
    missing = await client.post(f"{BASE}/sessions/{session_id}/rounds", json={"kind": "corp_adapt"})
    assert missing.status_code == 422 and _code(missing) == "project_required"
    unknown = await _adapt(client, session_id, project_id="nao-existe")
    assert unknown.status_code == 422 and _code(unknown) == "project_not_found"
    personal = await _adapt(client, session_id, project_id="bussola")
    assert personal.status_code == 422 and _code(personal) == "project_not_corp"
    bad_kind = await client.post(f"{BASE}/sessions/{session_id}/rounds", json={"kind": "initial"})
    assert bad_kind.status_code == 422
    detail = (await client.get(f"{BASE}/sessions/{session_id}")).json()
    assert detail["project_id"] is None and len(detail["rounds"]) == 1  # nada foi criado nem alterado


@pytest.mark.asyncio
async def test_sem_prompt_para_adaptar_e_ja_corp(client, session_factory, fake):
    await _corp(session_factory)
    fake.fail = {"studio_reviewer": llm.SubscriptionError("quota", "limite")}
    session_id, round_id = await _start(client)
    assert (await _finish(client, session_id, round_id))["status"] == "failed"
    nothing = await _adapt(client, session_id)
    assert nothing.status_code == 409 and _code(nothing) == "no_prompt_to_adapt"
    fake.fail = {}
    fresh, fresh_round = await _start(client, project_id="corp")  # já nasce no modo Corp
    assert (await _finish(client, fresh, fresh_round))["status"] == "completed"
    again = await _adapt(client, fresh)
    assert again.status_code == 409 and _code(again) == "already_corp"


@pytest.mark.asyncio
async def test_falha_da_assinatura_na_adaptacao_vira_rodada_failed(client, session_factory, fake):
    await _corp(session_factory)
    session_id, _, _ = await _completed(client)
    fake.fail = {"studio_chief": llm.SubscriptionError("quota", "limite")}
    rnd = await _adapted(client, session_id)
    assert rnd["status"] == "failed" and rnd["failure_kind"] == "quota" and rnd["prompt_text"] is None
    retry = await _adapt(client, session_id)  # tentar de novo é seguro
    assert retry.status_code == 202


@pytest.mark.asyncio
async def test_adaptacao_conta_no_limite_de_rodadas(client, session_factory, fake):
    await _corp(session_factory)
    session_id, _, _ = await _completed(client)
    for _ in range(7):
        response = await client.post(f"{BASE}/sessions/{session_id}/rounds", json={"instruction": "ajuste"})
        await _finish(client, session_id, response.json()["round_id"])
    blocked = await _adapt(client, session_id)
    assert blocked.status_code == 409 and _code(blocked) == "round_limit"


def test_strip_corp_command_remove_so_linhas_de_comando():
    text = f"{COMMAND_LINE}\n  /corp-exec depois\nusar /corp-work-item no meio é texto\nfim"
    assert prompts.strip_corp_command(text) == "usar /corp-work-item no meio é texto\nfim"
    assert prompts.strip_corp_command("sem comando") == "sem comando"
