from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import Agent, Briefing, BriefingEvent, BriefingMessage, User
from app.services import briefing, briefing_jobs, llm


async def test_claim_reclaims_only_expired_lease(session_factory):
    now = datetime.now(timezone.utc)
    async with session_factory() as session:
        expired = Briefing(
            status="running",
            lease_owner="dead-worker",
            lease_expires_at=now - timedelta(seconds=1),
        )
        active = Briefing(
            status="running",
            lease_owner="active-worker",
            lease_expires_at=now + timedelta(minutes=5),
        )
        session.add_all([expired, active])
        await session.commit()
        expired_id, active_id = expired.id, active.id

    assert await briefing_jobs.claim(expired_id, "new-worker") is True
    assert await briefing_jobs.claim(active_id, "other-worker") is False

    async with session_factory() as session:
        recovered = await session.get(Briefing, expired_id)
        untouched = await session.get(Briefing, active_id)
        assert recovered.status == "running"
        assert recovered.lease_owner == "new-worker"
        assert recovered.attempt_count == 1
        assert untouched.lease_owner == "active-worker"


async def test_append_event_uses_monotonic_sequence(session_factory):
    async with session_factory() as session:
        job = Briefing(status="running")
        session.add(job)
        await session.flush()
        first = await briefing_jobs.append_event(session, job, "agent", {"agent_id": "acervo"})
        second = await briefing_jobs.append_event(session, job, "done", {"report_id": "r1"})
        await session.commit()

        assert first.sequence == 1
        assert second.sequence == 2
        assert job.last_event_sequence == 2


async def test_resume_skips_agent_with_persisted_message(session_factory, monkeypatch):
    monkeypatch.setattr(llm, "llm_enabled", lambda: False)

    async def must_not_run(*_args, **_kwargs):
        raise AssertionError("agente concluído não pode executar novamente")

    monkeypatch.setattr(briefing, "_run_agent_resilient", must_not_run)
    async with session_factory() as session:
        session.add_all(
            [
                Agent(id="aurora", name="Aurora", role="Chief", color="blue", order=0),
                Agent(id="acervo", name="Acervo", role="Memória", color="blue", order=1),
            ]
        )
        job = Briefing(
            status="queued",
            mode="full",
            plan_json={
                "objective": "daily_briefing",
                "scoped": True,
                "consolidate": False,
                "assignments": [
                    {
                        "agent_id": "acervo",
                        "reason": "persisted_plan",
                        "priority": 1,
                        "depends_on": [],
                    }
                ],
            },
        )
        session.add(job)
        await session.flush()
        session.add(
            BriefingMessage(
                briefing_id=job.id,
                agent_id="acervo",
                order=1,
                status="OK",
                summary="Checkpoint persistido.",
                suggested_actions=[],
            )
        )
        await session.commit()
        job_id = job.id

    await briefing.run_briefing(job_id, worker_id="worker-resume")

    async with session_factory() as session:
        recovered = await session.get(Briefing, job_id)
        messages = list(
            (await session.execute(select(BriefingMessage).where(BriefingMessage.briefing_id == job_id))).scalars()
        )
        events = list(
            (
                await session.execute(
                    select(BriefingEvent).where(BriefingEvent.briefing_id == job_id).order_by(BriefingEvent.sequence)
                )
            ).scalars()
        )
        assert recovered.status == "completed"
        assert recovered.attempt_count == 1
        assert len(messages) == 1
        assert events[-1].event_type == "done"


async def test_stream_replays_after_last_event_id(client, session_factory):
    async with session_factory() as session:
        user = (await session.execute(select(User))).scalars().first()
        job = Briefing(user_id=user.id, status="completed", last_event_sequence=2)
        session.add(job)
        await session.flush()
        session.add_all(
            [
                BriefingEvent(
                    briefing_id=job.id,
                    sequence=1,
                    event_type="agent",
                    payload_json={"agent_id": "acervo"},
                ),
                BriefingEvent(
                    briefing_id=job.id,
                    sequence=2,
                    event_type="done",
                    payload_json={"status": "completed", "report_id": "r1"},
                ),
            ]
        )
        await session.commit()
        job_id = job.id

    response = await client.get(
        f"/api/briefing/{job_id}/stream",
        headers={"Last-Event-ID": "1", **dict(client.headers)},
    )
    assert response.status_code == 200
    assert "id: 2" in response.text
    assert "event: done" in response.text
    assert "event: agent" not in response.text


async def test_retry_endpoint_requeues_owned_error(client, session_factory, monkeypatch):
    submitted: list[str] = []
    monkeypatch.setattr(briefing_jobs.dispatcher, "submit", submitted.append)
    async with session_factory() as session:
        user = (await session.execute(select(User))).scalars().first()
        job = Briefing(user_id=user.id, status="error", error_type="TimeoutError")
        session.add(job)
        await session.commit()
        job_id = job.id

    response = await client.post(f"/api/briefing/{job_id}/retry")
    assert response.status_code == 202
    assert response.json() == {"briefing_id": job_id, "status": "queued"}
    assert submitted == [job_id]


async def test_cancel_endpoint_marks_owned_job_and_stops_dispatcher(client, session_factory, monkeypatch):
    cancelled: list[str] = []
    monkeypatch.setattr(briefing_jobs.dispatcher, "cancel", lambda job_id: cancelled.append(job_id) or True)
    async with session_factory() as session:
        user = (await session.execute(select(User))).scalars().first()
        job = Briefing(user_id=user.id, status="running", checkpoint="agent_turns")
        session.add(job)
        await session.commit()
        job_id = job.id

    response = await client.post(f"/api/briefing/{job_id}/cancel")
    assert response.status_code == 200
    assert response.json() == {"briefing_id": job_id, "status": "cancelled"}
    assert cancelled == [job_id]

    async with session_factory() as session:
        stopped = await session.get(Briefing, job_id)
        events = list(
            (await session.execute(select(BriefingEvent).where(BriefingEvent.briefing_id == job_id))).scalars()
        )
        assert stopped.status == "cancelled"
        assert stopped.error_type == "CancelledByUser"
        assert events[-1].event_type == "error"
        assert events[-1].payload_json["cancelled"] is True


async def test_dispatcher_is_alive_reflects_supervisor_lifecycle():
    dispatcher = briefing_jobs.BriefingDispatcher()
    assert dispatcher.is_alive() is False
    await dispatcher.start()
    assert dispatcher.is_alive() is True
    await dispatcher.stop()
    assert dispatcher.is_alive() is False
