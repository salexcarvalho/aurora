"""Estúdio de Prompt (ADR 0027), v2: retenção das rodadas (`STUDIO_ROUNDS_RETENTION_DAYS`).

A rotina só anula TEXTO (prompt, instrução, apontamentos, descrição); ids, hashes e a trilha de eventos ficam.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import AuditLog, AuroraSession, AuroraSessionContext, AuroraSessionEvent, AuroraStudioRound
from app.services import studio_retention
from tests.test_studio_launch import BASE, GOAL, SENTINEL, _code, _owner_id

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=timezone.utc)
OLD = NOW - timedelta(days=120)
RECENT = NOW - timedelta(days=5)
DAYS = 90


async def _session(session_factory, rounds: list[tuple[datetime, str]]) -> str:
    """Sessão do Estúdio com uma rodada por `(created_at, status)`, todas com texto sensível."""
    owner = await _owner_id(session_factory)
    async with session_factory() as db:
        sess = AuroraSession(title="Estúdio: x", orchestrator_model="claude-opus-5-5", owner_user_id=owner)
        db.add(sess)
        await db.flush()
        db.add(AuroraSessionContext(session_id=sess.id, kind="goal", content=GOAL, active=True))
        db.add(AuroraSessionContext(session_id=sess.id, kind="note", content="NOTA-SENTINELA", active=True))
        for number, (created, status) in enumerate(rounds, start=1):
            db.add(
                AuroraStudioRound(
                    session_id=sess.id,
                    round_no=number,
                    status=status,
                    user_instruction="INSTRUCAO-SENTINELA",
                    base_prompt="BASE-SENTINELA",
                    prompt_text=f"{SENTINEL} v{number}",
                    prompt_hash="h" * 64,
                    approved_text=f"{SENTINEL} aprovado",
                    approved_hash="a" * 64,
                    findings={"gaps": [{"text": "LACUNA-SENTINELA", "role": "analista", "rubric_rule": None}]},
                    reviewers=[{"role": "qa", "model": "m", "ok": True, "tokens_in": 1, "tokens_out": 2}],
                    created_at=created,
                )
            )
        await db.commit()
        return sess.id


async def _rounds(session_factory, session_id: str) -> list[AuroraStudioRound]:
    async with session_factory() as db:
        query = select(AuroraStudioRound).where(AuroraStudioRound.session_id == session_id)
        return list((await db.execute(query.order_by(AuroraStudioRound.round_no))).scalars())


async def _goal(session_factory, session_id: str) -> str:
    async with session_factory() as db:
        query = select(AuroraSessionContext.content).where(
            AuroraSessionContext.session_id == session_id, AuroraSessionContext.kind == "goal"
        )
        return await db.scalar(query)


async def _run(session_factory, days: int | None = DAYS) -> dict[str, int]:
    async with session_factory() as db:
        return await studio_retention.run_retention(db, days, NOW)


@pytest.mark.asyncio
async def test_rodada_antiga_perde_o_texto_e_mantem_ids_e_hashes(client, session_factory):
    session_id = await _session(session_factory, [(OLD, "completed")])
    assert await _run(session_factory) == {"rounds": 1, "goals": 1}
    (rnd,) = await _rounds(session_factory, session_id)
    assert rnd.prompt_text is None and rnd.base_prompt is None and rnd.user_instruction is None
    assert rnd.approved_text is None and rnd.findings == {}
    assert rnd.prompt_hash == "h" * 64 and rnd.approved_hash == "a" * 64 and rnd.status == "completed"
    assert rnd.reviewers[0]["role"] == "qa"  # só papel/modelo/tokens: sem conteúdo


@pytest.mark.asyncio
async def test_rodada_recente_e_rodada_em_andamento_ficam_intactas(client, session_factory):
    recent = await _session(session_factory, [(RECENT, "completed")])
    running = await _session(session_factory, [(OLD, "running")])
    assert await _run(session_factory) == {"rounds": 0, "goals": 0}
    assert (await _rounds(session_factory, recent))[0].prompt_text is not None
    assert (await _rounds(session_factory, running))[0].prompt_text is not None
    assert await _goal(session_factory, recent) == GOAL and await _goal(session_factory, running) == GOAL


@pytest.mark.asyncio
async def test_descricao_so_some_quando_todas_as_rodadas_da_sessao_expiraram(client, session_factory):
    mixed = await _session(session_factory, [(OLD, "completed"), (RECENT, "completed")])
    old_only = await _session(session_factory, [(OLD, "completed"), (OLD, "failed")])
    counts = await _run(session_factory)
    assert counts == {"rounds": 3, "goals": 1}
    first, second = await _rounds(session_factory, mixed)
    assert first.prompt_text is None and second.prompt_text is not None  # a rodada recente fica
    assert await _goal(session_factory, mixed) == GOAL
    assert await _goal(session_factory, old_only) == studio_retention.PURGED_MARK
    async with session_factory() as db:  # contexto que não é o pedido original não é mexido
        notes = (
            await db.scalars(select(AuroraSessionContext.content).where(AuroraSessionContext.kind == "note"))
        ).all()
    assert set(notes) == {"NOTA-SENTINELA"}


@pytest.mark.asyncio
async def test_idempotente_e_audita_so_contagens(client, session_factory):
    await _session(session_factory, [(OLD, "completed")])
    assert await _run(session_factory) == {"rounds": 1, "goals": 1}
    assert await _run(session_factory) == {"rounds": 0, "goals": 0}
    async with session_factory() as db:
        logs = list(
            (await db.scalars(select(AuditLog).where(AuditLog.action == studio_retention.ACTION_RETENTION))).all()
        )
        events = list((await db.scalars(select(AuroraSessionEvent))).all())
    assert len(logs) == 1  # a segunda passada não achou nada: sem log novo
    assert logs[0].metadata_json == {"retention_days": DAYS, "rounds": 1, "goals": 1}
    assert logs[0].actor_user_id is None
    assert SENTINEL not in str(logs[0].metadata_json) and all(SENTINEL not in str(e.payload) for e in events)


@pytest.mark.asyncio
async def test_zero_dias_desliga_a_rotina(client, session_factory):
    session_id = await _session(session_factory, [(OLD, "completed")])
    assert await _run(session_factory, 0) == {"rounds": 0, "goals": 0}
    assert (await _rounds(session_factory, session_id))[0].prompt_text is not None


@pytest.mark.asyncio
async def test_padrao_vem_da_configuracao(client, session_factory, monkeypatch):
    assert get_settings().studio_rounds_retention_days == 90
    monkeypatch.setattr(get_settings(), "studio_rounds_retention_days", 30)
    session_id = await _session(session_factory, [(NOW - timedelta(days=45), "completed")])
    assert (await _run(session_factory, None))["rounds"] == 1
    assert (await _rounds(session_factory, session_id))[0].prompt_text is None


@pytest.mark.asyncio
async def test_sessao_expirada_nao_aceita_rodada_nova_nem_lancamento(client, session_factory):
    session_id = await _session(session_factory, [(OLD, "completed")])
    await _run(session_factory)
    response = await client.post(f"{BASE}/sessions/{session_id}/rounds", json={"instruction": "ajuste"})
    assert response.status_code == 409 and _code(response) == "session_expired"
    options = await client.get(f"{BASE}/sessions/{session_id}/launch-options")
    assert options.status_code == 409 and _code(options) == "not_approved"
    detail = await client.get(f"{BASE}/sessions/{session_id}")
    assert detail.status_code == 200  # a sessão e o resumo das rodadas continuam legíveis


@pytest.mark.asyncio
async def test_dispatcher_nao_sobe_com_zero_e_o_tick_aplica_a_retencao(client, session_factory, monkeypatch):
    dispatcher = studio_retention.StudioRetentionDispatcher()
    monkeypatch.setattr(get_settings(), "studio_rounds_retention_days", 0)
    await dispatcher.start()
    assert dispatcher.is_alive() is False
    monkeypatch.setattr(get_settings(), "studio_rounds_retention_days", DAYS)
    session_id = await _session(session_factory, [(datetime.now(timezone.utc) - timedelta(days=200), "completed")])
    assert await dispatcher.tick() == {"rounds": 1, "goals": 1}
    assert (await _rounds(session_factory, session_id))[0].prompt_text is None
    monkeypatch.setattr(studio_retention, "STARTUP_GRACE_SECONDS", 0.0)
    await dispatcher.start()
    assert dispatcher.is_alive() is True
    await dispatcher.stop()
    assert dispatcher.is_alive() is False
