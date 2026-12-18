"""Resolve agente/verbo no manifesto, valida parâmetros e executa, devolvendo `LocalActionResult`.

Sucesso (`ok`) só com evidência: toda chave listada em `evidence` do verbo precisa vir preenchida;
caso contrário o resultado é `unverified` e a fala não afirma que a ação aconteceu (RF-12).
"""

from __future__ import annotations

import asyncio
import logging
import time

from app.host_local import models, registry
from app.host_local.executors import chrome, git, hermes, orca, system, teams, vscode
from app.host_local.manifest import AgentSpec, Capability, LoadedManifest, get_manifest
from app.host_local.params import validate_params

logger = logging.getLogger(__name__)

_EXECUTORS = {
    "system": system.HANDLERS,
    "chrome": chrome.HANDLERS,
    "vscode": vscode.HANDLERS,
    "teams": teams.HANDLERS,
    "hermes": hermes.HANDLERS,
    "orca": orca.HANDLERS,
    "git": git.HANDLERS,
}
_UNVERIFIED_SPEECH = "Tentei executar, mas não consegui confirmar o resultado."


class RouteError(Exception):
    """Erro de roteamento (vira HTTP): 404 agente/verbo, 503 desligado, 422 parâmetros."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def resolve(agent_id: str, verb: str, manifest: LoadedManifest | None = None) -> tuple[AgentSpec, Capability]:
    """Localiza agente e verbo e confere as flags. Levanta `RouteError`."""
    loaded = manifest or get_manifest()
    spec = loaded.agents.get(agent_id)
    capability = spec.capability(verb) if spec else None
    if spec is None or capability is None or verb not in _EXECUTORS.get(agent_id, {}):
        raise RouteError(404, "Agente ou verbo local desconhecido.")
    reason = registry.disabled_reason(spec)
    if reason:
        raise RouteError(503, reason)
    return spec, capability


def check_params(capability: Capability, params: object) -> dict:
    problem = validate_params(capability.params, params)
    if problem:
        raise RouteError(422, problem)
    assert isinstance(params, dict)
    return params


def _missing_evidence(capability: Capability, evidence: dict) -> list[str]:
    return [key for key in capability.evidence if evidence.get(key) is None]


def _result(spec: AgentSpec, capability: Capability, started: float, **fields) -> models.LocalActionResult:
    return models.LocalActionResult(
        agent=spec.id,
        verb=capability.verb,
        risk=capability.risk,
        untrusted=capability.untrusted_output,
        elapsed_ms=int((time.monotonic() - started) * 1000),
        **fields,
    )


async def execute(spec: AgentSpec, capability: Capability, params: dict) -> models.LocalActionResult:
    """Roda o executor com timeout do verbo e converte qualquer desfecho em resultado tipado."""
    started = time.monotonic()
    handler = _EXECUTORS[spec.id][capability.verb]
    try:
        async with asyncio.timeout(capability.timeout_ms / 1000):
            outcome = await handler(spec, params)
    except models.LocalActionError as exc:
        result = _result(spec, capability, started, status=exc.status, speech=exc.message, error_code=exc.code)
    except TimeoutError:
        result = _result(
            spec, capability, started, status="timeout", speech="A ação demorou demais.", error_code=models.TIMEOUT
        )
    except Exception as exc:  # noqa: BLE001 - nenhum erro de executor pode virar 500 com detalhe interno
        logger.error("host_local: falha inesperada em %s.%s (%s)", spec.id, capability.verb, type(exc).__name__)
        result = _result(
            spec, capability, started, status="error", speech="Falha interna ao executar.", error_code=models.INTERNAL
        )
    else:
        missing = _missing_evidence(capability, outcome.evidence)
        if missing:
            result = _result(
                spec,
                capability,
                started,
                status="unverified",
                evidence=outcome.evidence,
                speech=_UNVERIFIED_SPEECH,
                error_code=models.UNVERIFIED,
            )
        else:
            result = _result(spec, capability, started, status="ok", evidence=outcome.evidence, speech=outcome.speech)
    logger.info("host_local: %s.%s status=%s elapsed_ms=%s", spec.id, capability.verb, result.status, result.elapsed_ms)
    return result
