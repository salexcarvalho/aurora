"""Runtime semi-autônomo para turnos de agentes.

Ciclo: objetivo → planejamento → execução → validação → correção →
reexecução → conclusão. O runtime não executa ferramentas destrutivas; ele
coordena tentativas do mesmo agente e registra o aprendizado operacional.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Agent
from app.services import agent_quality, memory_conclave, obsidian_kb
from app.services.agent_registry import AgentResult

settings = get_settings()


@dataclass
class ValidationResult:
    ok: bool
    retryable: bool
    reason: str


@dataclass
class RuntimeAttempt:
    attempt: int
    command: str | None
    validation: ValidationResult
    status: str
    summary: str
    error_type: str | None = None
    correction: str | None = None


@dataclass
class RuntimeTurnResult:
    result: AgentResult
    attempts: list[RuntimeAttempt] = field(default_factory=list)
    final_status: str = "succeeded"
    corrected: bool = False
    execution_policy: str = "llm"

    @property
    def learning(self) -> str:
        if self.final_status == "corrected":
            return "Falha detectada e corrigida por reexecução com escopo menor."
        if self.final_status == "failed":
            return "Falha persistiu após o limite de tentativas; exige intervenção ou escopo menor."
        return "Execução validada sem necessidade de correção."


ExecuteAttempt = Callable[[str | None, int], Awaitable[AgentResult]]


def validate_result(result: AgentResult) -> ValidationResult:
    summary = (result.summary or "").strip()
    normalized = summary.lower()
    if result.error_type:
        return ValidationResult(False, True, f"erro técnico: {result.error_type}")
    if result.status == "Pendente":
        return ValidationResult(False, True, "status pendente")
    if not summary:
        return ValidationResult(False, True, "resumo vazio")
    if "resposta não pôde ser interpretada" in normalized:
        return ValidationResult(False, True, "resposta não interpretável")
    if "resposta não respeitou o contrato estruturado" in normalized:
        return ValidationResult(False, True, "contrato estruturado inválido")
    if settings.briefing_quality_gate_enabled:
        verdict = agent_quality.review_result(result)
        if not verdict.approved:
            return ValidationResult(
                False,
                True,
                "quality gate: " + ",".join(verdict.failed_criteria),
            )
    return ValidationResult(True, False, "resultado validado")


def build_correction_command(command: str | None, validation: ValidationResult) -> str:
    base = command or "Execute sua parte do objetivo atual."
    return (
        f"{base}\n\n"
        "Correção automática do runtime: a tentativa anterior falhou por "
        f"{validation.reason}. Reexecute com escopo menor, responda apenas com "
        "JSON válido, use somente o contexto disponível e não invente dados."
    )


async def run_cycle(
    *,
    objective: str,
    command: str | None,
    execute_attempt: ExecuteAttempt,
    max_attempts: int,
) -> RuntimeTurnResult:
    attempts: list[RuntimeAttempt] = []
    current_command = command
    total_attempts = max(1, max_attempts)
    last_result = AgentResult("unknown", "Pendente", objective, [])

    for attempt_no in range(1, total_attempts + 1):
        result = await execute_attempt(current_command, attempt_no)
        last_result = result
        validation = validate_result(result)
        attempt = RuntimeAttempt(
            attempt=attempt_no,
            command=current_command,
            validation=validation,
            status=result.status,
            summary=result.summary,
            error_type=result.error_type,
        )
        attempts.append(attempt)
        if validation.ok:
            return RuntimeTurnResult(
                result=result,
                attempts=attempts,
                final_status="corrected" if attempt_no > 1 else "succeeded",
                corrected=attempt_no > 1,
            )
        if not validation.retryable or attempt_no >= total_attempts:
            return RuntimeTurnResult(
                result=result,
                attempts=attempts,
                final_status="failed",
                corrected=False,
            )
        current_command = build_correction_command(command, validation)
        attempt.correction = current_command

    return RuntimeTurnResult(
        result=last_result,
        attempts=attempts,
        final_status="failed",
    )


def _runtime_content(
    *,
    briefing_id: str,
    agent_id: str,
    objective: str,
    runtime: RuntimeTurnResult,
) -> str:
    failures = [
        f"tentativa {attempt.attempt}: {attempt.validation.reason}"
        for attempt in runtime.attempts
        if not attempt.validation.ok
    ]
    corrections = [
        f"tentativa {attempt.attempt + 1}: reexecutar com escopo menor"
        for attempt in runtime.attempts
        if attempt.correction
    ]
    return (
        f"Runtime do agente {agent_id} no briefing {briefing_id}. "
        f"Objetivo: {objective}. Resultado: {runtime.final_status}. "
        f"Tentativas: {len(runtime.attempts)}. "
        f"Falhas: {'; '.join(failures) or 'nenhuma'}. "
        f"Correções: {'; '.join(corrections) or 'nenhuma'}. "
        f"Aprendizado: {runtime.learning}"
    )


async def record_outcome(
    session: AsyncSession,
    *,
    briefing_id: str,
    agent: Agent,
    objective: str,
    runtime: RuntimeTurnResult,
    user_id: str | None = None,
):
    tags = ["agent-runtime", runtime.final_status]
    if runtime.corrected:
        tags.append("corrected")
    if runtime.final_status == "failed":
        tags.append("failure")
    memory = await memory_conclave.upsert_memory(
        session,
        memory_type="agent",
        agent_id=agent.id,
        scope="agent",
        content=_runtime_content(
            briefing_id=briefing_id,
            agent_id=agent.id,
            objective=objective,
            runtime=runtime,
        ),
        tags=tags,
        importance=5 if runtime.final_status == "failed" else 4 if runtime.corrected else 3,
        source_type="agent_runtime",
        source_id=f"{briefing_id}:{agent.id}",
        metadata={
            "briefing_id": briefing_id,
            "agent_id": agent.id,
            "objective": objective,
            "final_status": runtime.final_status,
            "attempts": len(runtime.attempts),
            "execution_policy": runtime.execution_policy,
        },
        created_by_user_id=user_id,
    )
    await obsidian_kb.export_memory(session, memory)
    await session.flush()
    return memory
