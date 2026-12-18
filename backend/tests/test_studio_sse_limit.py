"""Estúdio de Prompt: limite de streams SSE simultâneos por usuário (`STUDIO_SSE_MAX_STREAMS_PER_USER`).

Sem LLM real: a rodada fica presa no `fake.gate`, o que mantém o SSE aberto. Prova o 429, a liberação da vaga no fim
normal do stream e no cancelamento do cliente (desconexão), o isolamento por usuário e o contador idempotente.
"""

from __future__ import annotations

import asyncio

import pytest

from app.config import get_settings
from app.services import llm, studio_guards, studio_squad
from tests.test_aurora_studio import (
    BASE,
    FakeStudio,
    _rubric,  # noqa: F401 - fixture autouse
    _start,
)

LIMIT = 2


@pytest.fixture
def fake(monkeypatch):
    studio = FakeStudio()
    monkeypatch.setattr(llm, "studio_complete", studio)
    return studio


@pytest.fixture(autouse=True)
def _limit(monkeypatch):
    monkeypatch.setattr(get_settings(), "studio_sse_max_streams_per_user", LIMIT)
    studio_guards.sse_slots._open.clear()
    yield
    studio_guards.sse_slots._open.clear()


def _open_stream(client, session_id: str) -> asyncio.Task:
    return asyncio.create_task(client.get(f"{BASE}/sessions/{session_id}/events"))


async def _wait_for_count(user_id: str, expected: int) -> None:
    for _ in range(100):
        if studio_guards.sse_slots.count(user_id) == expected:
            return
        await asyncio.sleep(0.05)
    assert studio_guards.sse_slots.count(user_id) == expected


def _only_user() -> str:
    (user_id,) = studio_guards.sse_slots._open
    return user_id


@pytest.mark.asyncio
async def test_acima_do_limite_responde_429_e_a_vaga_volta_no_fim_do_stream(client, fake):
    fake.gate = asyncio.Event()
    session_id, round_id = await _start(client)
    streams = [_open_stream(client, session_id) for _ in range(LIMIT)]
    await asyncio.sleep(0.3)
    user_id = _only_user()
    assert studio_guards.sse_slots.count(user_id) == LIMIT

    refused = await client.get(f"{BASE}/sessions/{session_id}/events")
    assert refused.status_code == 429
    assert refused.json()["detail"]["code"] == "too_many_streams"
    assert refused.headers["Retry-After"] == "5"
    assert studio_guards.sse_slots.count(user_id) == LIMIT  # a recusa não consome vaga

    fake.gate.set()
    done = await asyncio.wait_for(asyncio.gather(*streams), timeout=10)
    assert [item.status_code for item in done] == [200] * LIMIT
    await studio_squad.wait_for_round(round_id)
    assert studio_guards.sse_slots.count(user_id) == 0
    again = await client.get(f"{BASE}/sessions/{session_id}/events")
    assert again.status_code == 200


@pytest.mark.asyncio
async def test_desconexao_do_cliente_libera_a_vaga(client, fake):
    fake.gate = asyncio.Event()
    session_id, round_id = await _start(client)
    streams = [_open_stream(client, session_id) for _ in range(LIMIT)]
    await asyncio.sleep(0.3)
    user_id = _only_user()
    assert (await client.get(f"{BASE}/sessions/{session_id}/events")).status_code == 429

    streams[0].cancel()  # o cliente fecha a aba no meio do stream
    await asyncio.gather(streams[0], return_exceptions=True)
    await _wait_for_count(user_id, LIMIT - 1)
    reopened = _open_stream(client, session_id)
    await asyncio.sleep(0.3)
    assert studio_guards.sse_slots.count(user_id) == LIMIT

    fake.gate.set()
    await asyncio.wait_for(asyncio.gather(streams[1], reopened), timeout=10)
    await studio_squad.wait_for_round(round_id)
    assert studio_guards.sse_slots.count(user_id) == 0


@pytest.mark.asyncio
async def test_limite_e_por_usuario(client, viewer_client, fake):
    fake.gate = asyncio.Event()
    session_id, round_id = await _start(client)
    streams = [_open_stream(client, session_id) for _ in range(LIMIT)]
    await asyncio.sleep(0.3)
    assert (await client.get(f"{BASE}/sessions/{session_id}/events")).status_code == 429
    # Outro usuário não é afetado pelo limite do dono (a sessão dele responde 404, não 429).
    other = await viewer_client.get(f"{BASE}/sessions/{session_id}/events")
    assert other.status_code == 404
    fake.gate.set()
    await asyncio.wait_for(asyncio.gather(*streams), timeout=10)
    await studio_squad.wait_for_round(round_id)


@pytest.mark.asyncio
async def test_last_event_id_invalido_nao_vaza_vaga(client, fake):
    """`"\xb2"` passa por `str.isdigit()` mas não é número: nunca pode dar 500 nem deixar a vaga reservada."""
    session_id, round_id = await _start(client)
    await studio_squad.wait_for_round(round_id)
    for _ in range(LIMIT + 2):
        response = await client.get(f"{BASE}/sessions/{session_id}/events", headers={"Last-Event-ID": b"\xb2"})
        assert response.status_code == 200
    assert studio_guards.sse_slots._open == {}


@pytest.mark.asyncio
async def test_sessao_inexistente_nao_consome_vaga(client):
    for _ in range(LIMIT + 1):
        assert (await client.get(f"{BASE}/sessions/nao-existe/events")).status_code == 404
    assert studio_guards.sse_slots._open == {}


def test_contador_respeita_o_limite_e_o_release_e_idempotente():
    slots = studio_guards.StreamSlots()
    first = slots.acquire("u1", 2)
    second = slots.acquire("u1", 2)
    assert first is not None and second is not None
    assert slots.acquire("u1", 2) is None
    assert slots.acquire("u2", 2) is not None  # outro usuário tem a própria cota
    first()
    first()  # repetir não libera uma segunda vaga
    assert slots.count("u1") == 1
    assert slots.acquire("u1", 2) is not None
    second()
    assert slots.count("u1") == 1


@pytest.mark.asyncio
async def test_key_lock_serializa_por_chave_e_nao_deixa_chave_para_tras():
    order: list[str] = []

    async def work(key: str, name: str) -> None:
        async with studio_guards.key_lock(key):
            order.append(f"{name}:in")
            await asyncio.sleep(0.05)
            order.append(f"{name}:out")

    await asyncio.gather(work("a", "1"), work("a", "2"), work("b", "3"))
    assert order.index("1:out") < order.index("2:in")  # mesma chave: sem sobreposição
    assert order.index("3:in") < order.index("1:out")  # chave diferente: concorrente
    assert studio_guards.active_lock_keys() == 0


@pytest.mark.asyncio
async def test_key_lock_libera_a_chave_quando_o_corpo_levanta():
    with pytest.raises(RuntimeError):
        async with studio_guards.key_lock("x"):
            raise RuntimeError("falhou")
    assert studio_guards.active_lock_keys() == 0
    async with studio_guards.key_lock("x"):
        pass
