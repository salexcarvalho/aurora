from __future__ import annotations

from sqlalchemy import select

from app.models import Agent, AgentMemory
from app.services import agent_runtime
from app.services.agent_registry import AgentResult


async def test_runtime_success_finishes_without_retry():
    calls: list[str | None] = []

    async def execute(command: str | None, attempt: int) -> AgentResult:
        calls.append(command)
        return AgentResult("aurora", "OK", "Executado.", [])

    runtime = await agent_runtime.run_cycle(
        objective="teste",
        command="faça algo",
        execute_attempt=execute,
        max_attempts=2,
    )

    assert runtime.final_status == "succeeded"
    assert runtime.corrected is False
    assert len(runtime.attempts) == 1
    assert calls == ["faça algo"]


async def test_runtime_corrects_and_reexecutes_retryable_failure():
    calls: list[str | None] = []

    async def execute(command: str | None, attempt: int) -> AgentResult:
        calls.append(command)
        if attempt == 1:
            return AgentResult("acervo", "Pendente", "Não foi possível.", [], error_type="RuntimeError")
        return AgentResult("acervo", "OK", "Corrigido.", [])

    runtime = await agent_runtime.run_cycle(
        objective="validar memória",
        command="verifique a memória",
        execute_attempt=execute,
        max_attempts=2,
    )

    assert runtime.final_status == "corrected"
    assert runtime.corrected is True
    assert len(runtime.attempts) == 2
    assert "Correção automática" in (calls[1] or "")
    assert "RuntimeError" in runtime.attempts[0].validation.reason


async def test_runtime_stops_after_attempt_limit():
    async def execute(command: str | None, attempt: int) -> AgentResult:
        return AgentResult("sonda", "Pendente", "Falhou.", [], error_type="TimeoutError")

    runtime = await agent_runtime.run_cycle(
        objective="debug",
        command="debugar",
        execute_attempt=execute,
        max_attempts=2,
    )

    assert runtime.final_status == "failed"
    assert len(runtime.attempts) == 2
    assert runtime.result.error_type == "TimeoutError"


async def test_runtime_records_outcome_in_memory_and_obsidian(monkeypatch, tmp_path, session_factory):
    from app.services import obsidian_kb

    monkeypatch.setattr(obsidian_kb.settings, "obsidian_vault_dir", str(tmp_path / "vault"))

    async with session_factory() as s:
        agent = Agent(
            id="acervo",
            name="Acervo",
            role="Memória",
            color="green",
            enabled=True,
            order=1,
        )
        s.add(agent)
        await s.flush()
        runtime = agent_runtime.RuntimeTurnResult(
            result=AgentResult("acervo", "OK", "Corrigido.", []),
            attempts=[
                agent_runtime.RuntimeAttempt(
                    attempt=1,
                    command="lembrar",
                    validation=agent_runtime.ValidationResult(False, True, "status pendente"),
                    status="Pendente",
                    summary="Falhou.",
                    error_type="RuntimeError",
                    correction="reexecute",
                ),
                agent_runtime.RuntimeAttempt(
                    attempt=2,
                    command="reexecute",
                    validation=agent_runtime.ValidationResult(True, False, "resultado validado"),
                    status="OK",
                    summary="Corrigido.",
                ),
            ],
            final_status="corrected",
            corrected=True,
        )

        memory = await agent_runtime.record_outcome(
            s,
            briefing_id="briefing-1",
            agent=agent,
            objective="teste",
            runtime=runtime,
            user_id="user-1",
        )
        await s.commit()

        rows = (await s.execute(select(AgentMemory))).scalars().all()
        assert rows[0].source_type == "agent_runtime"
        assert rows[0].source_id == "briefing-1:acervo"
        assert "Falhas:" in rows[0].content
        assert memory.metadata_json["obsidian_path"].startswith("Memories/")
