"""Orquestração dos agentes locais no backend (ADR 0026, D-05): política, execução, pendência e auditoria.

O backend nunca fala com o desktop: ele resolve o pedido, aplica `aurora_policy` (R0-R3), chama o host agent
por `desktop_host.local_action` e audita. Verbo R0/R1 executa direto; R2 só grava uma pendência (60 s) com o
preview montado a partir do manifesto (determinístico, sem LLM) e executa depois do "confirma", com a
aprovação assinada ligada a caminho + corpo.

Privacidade: o `AuditLog` guarda risco, duração, status, códigos e tamanhos. Nunca texto lido, OCR, parâmetros
livres da fala nem URL com caminho/query (só o host). A pendência guarda só parâmetros validados.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.host_local import models, registry
from app.host_local.manifest import AgentSpec, Capability, LoadedManifest, get_manifest
from app.host_local.params import validate_params
from app.models import AuditLog, LocalActionPending
from app.services import approval_token, aurora_policy, desktop_host, injection_guard
from app.services import local_agent_resolver as resolver

logger = logging.getLogger(__name__)

AUDIT_PREFIX = "aurora.local."
STATE_PENDING = "pending"
STATE_APPROVED = "approved"
STATE_DENIED = "denied"
STATUS_DENIED = "denied"
_ELAPSED_MS = "elapsed_ms"
STATE_EXPIRED = "expired"
STATE_EXECUTED = "executed"
HOST_TIMEOUT_R0 = 10.0
HOST_TIMEOUT_R2 = 30.0
HOST_TIMEOUT_MARGIN = 10.0  # folga sobre o `timeout_ms` de verbo lento (ex.: hermes.agenda.sync)
_PREVIEW_VALUE_CHARS = 80

SPEECH_HOST_DOWN = "Não consegui falar com o agente local do seu computador. Confira se o host agent está ligado."
SPEECH_HOST_ERROR = "O agente local recusou ou falhou nessa ação."
SPEECH_DENIED_BY_POLICY = "A política de segurança não permite essa ação."
SPEECH_CANCELLED = "Cancelado, não fiz nada."
SPEECH_EXPIRED = "O pedido expirou, não fiz nada. Peça de novo se quiser."
SPEECH_GONE = "Esse pedido não está mais pendente."
SPEECH_ECHO = "Não entendi isso como uma confirmação."
SPEECH_TOO_EARLY = "Ainda estava falando; espere o fim da pergunta e responda."
SPEECH_NEGATED = "Entendi uma negativa. Diga a frase de confirmação sem negar, ou use o botão Negar."
SPEECH_PHRASE_HINT = "Para isso, diga a frase de confirmação mostrada na tela."
QUESTION_CLOSING = "Posso executar?"  # sem palavras de aprovação ("sim", "confirma"): o eco não vira resposta
PHRASE_CLOSING = "Para confirmar, diga a frase de confirmação mostrada na tela."
_NEGATION_WORDS = frozenset({"nao", "nunca", "jamais", "nem"})
SPEECH_TAMPERED = "O pedido mudou depois da prévia, então não executei."


class LocalAgentsError(Exception):
    """Falha de uso (vira 4xx/503 no router ou erro controlado da ferramenta)."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass
class Decision:
    state: str
    speech: str
    result: models.LocalActionResult | None = None
    pending: LocalActionPending | None = None


@dataclass
class ActionOutcome:
    """Resultado de `run_action`: o resultado tipado e, em R2, a pendência criada."""

    result: models.LocalActionResult
    pending: LocalActionPending | None = None
    findings: list = field(default_factory=list)


# ---------------------------------------------------------------- manifesto


def ensure_enabled() -> None:
    if not registry.master_enabled():
        raise LocalAgentsError(503, registry.disabled_reason_master())


def lookup(agent_id: str, verb: str, manifest: LoadedManifest | None = None) -> tuple[AgentSpec, Capability]:
    """Agente e verbo do manifesto, com as flags conferidas (503 acionável quando desligado)."""
    ensure_enabled()
    loaded = manifest or get_manifest()
    spec = loaded.agents.get(agent_id)
    capability = spec.capability(verb) if spec else None
    if spec is None or capability is None:
        raise LocalAgentsError(404, "Agente ou verbo local desconhecido.")
    reason = registry.disabled_reason(spec)
    if reason:
        raise LocalAgentsError(503, reason)
    return spec, capability


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- resultado


def _result(
    agent: str, verb: str, risk: str, status: models.Status, speech: str, *, code: str | None = None, **extra
) -> models.LocalActionResult:
    return models.LocalActionResult(
        agent=agent, verb=verb, risk=risk, status=status, speech=speech, error_code=code, **extra
    )


def _from_host(data: dict, elapsed_ms: int) -> models.LocalActionResult:
    result = models.LocalActionResult.model_validate(data)
    return result.model_copy(update={_ELAPSED_MS: elapsed_ms})


async def _call_host(
    spec: AgentSpec, capability: Capability, params: dict, *, approved: bool
) -> models.LocalActionResult:
    """Chama o host agent. Falha de rede/recusa vira resultado honesto (nunca sucesso)."""
    started = time.monotonic()
    action = f"local.{spec.id}.{capability.verb}"
    timeout = HOST_TIMEOUT_R2 if approved else HOST_TIMEOUT_R0
    if capability.timeout_ms / 1000 > HOST_TIMEOUT_R2:  # verbo lento: o cliente espera mais que o verbo
        timeout = capability.timeout_ms / 1000 + HOST_TIMEOUT_MARGIN
    args = (spec.id, capability.verb, params)
    try:
        if approved:
            with approval_token.user_confirmed(action):
                data = await desktop_host.local_action(*args, approved=True, timeout=timeout)
        else:
            data = await desktop_host.local_action(*args, timeout=timeout)
    except desktop_host.DesktopHostUnavailable:
        return _result(
            spec.id, capability.verb, capability.risk, "unavailable", SPEECH_HOST_DOWN, code=models.HOST_UNAVAILABLE
        )
    except desktop_host.DesktopHostError:
        return _result(spec.id, capability.verb, capability.risk, "error", SPEECH_HOST_ERROR, code=models.INTERNAL)
    elapsed = int((time.monotonic() - started) * 1000)
    try:
        return _from_host(data, elapsed)
    except ValueError:
        logger.warning("local_agents: resposta inválida do host em %s.%s", spec.id, capability.verb)
        return _result(spec.id, capability.verb, capability.risk, "error", SPEECH_HOST_ERROR, code=models.INTERNAL)


# ---------------------------------------------------------------- auditoria


def _target_host(params: dict) -> str | None:
    url = params.get("url")
    return urlsplit(url).hostname if isinstance(url, str) else None


def _audit_metadata(result: models.LocalActionResult, params: dict, via: str) -> dict:
    return {
        "risk": result.risk,
        "result_status": result.status,
        _ELAPSED_MS: result.elapsed_ms,
        "error_code": result.error_code,
        "via": via,
        "param_keys": sorted(params),
        "target_host": _target_host(params),
        "evidence_sizes": {key: len(str(value)) for key, value in result.evidence.items()},
    }


async def _audit(
    session: AsyncSession, actor_id: str | None, result: models.LocalActionResult, params: dict, via: str = "voz"
) -> None:
    session.add(
        AuditLog(
            actor_user_id=actor_id,
            action=f"{AUDIT_PREFIX}{result.agent}.{result.verb}",
            resource=result.agent,
            status=result.status,
            metadata_json=_audit_metadata(result, params, via),
        )
    )
    await session.commit()


async def _guard_untrusted(session: AsyncSession, actor_id: str | None, result: models.LocalActionResult):
    """Conteúdo lido de terceiros (RF-13): varre injeção; achado esconde o texto e audita o achado."""
    findings = injection_guard.scan_data(result.evidence) if result.untrusted else []
    if not findings:
        return result, []
    await injection_guard.audit_findings(session, actor_id, f"local.{result.agent}", findings)
    notice = injection_guard.downgrade_notice(findings)
    return result.model_copy(update={"evidence": {"aviso_injecao": notice}, "speech": notice}), findings


# ---------------------------------------------------------------- pendência


class _SafeValues(dict):
    def __missing__(self, key: str) -> str:
        return "?"


def _clean_value(value: object) -> str:
    text = "".join(char for char in str(value) if char.isprintable())
    return text[:_PREVIEW_VALUE_CHARS]


def render_preview(template: str, params: dict, labels: dict[str, str] | None = None) -> str:
    """Texto da prévia: o `preview_template` do manifesto preenchido só com parâmetros validados (sem LLM)."""
    values = _SafeValues({key: _clean_value(value) for key, value in params.items()})
    values.update({key: _clean_value(value) for key, value in (labels or {}).items()})
    return template.format_map(values)


def _preview_hash(agent: str, verb: str, params: dict, preview: str) -> str:
    return approval_token.payload_hash({"agent": agent, "verb": verb, "params": params, "preview": preview})


def spoken_question(preview: str, *, needs_phrase: bool = False) -> str:
    """Fala da pergunta. A frase obrigatória NUNCA é falada (o microfone captaria o eco): só aparece no cartão."""
    return f"{preview}. {PHRASE_CLOSING if needs_phrase else QUESTION_CLOSING}"


def spoken_text(row: LocalActionPending, manifest: LoadedManifest | None = None) -> str:
    return spoken_question(row.preview, needs_phrase=bool(requires_phrase(row, manifest)))


async def _cancel_previous(session: AsyncSession, actor_id: str | None) -> None:
    await session.execute(
        update(LocalActionPending)
        .where(LocalActionPending.user_id == actor_id, LocalActionPending.state == STATE_PENDING)
        .values(state=STATE_DENIED, decided_at=_now())
    )


async def _create_pending(
    session: AsyncSession,
    actor_id: str | None,
    spec: AgentSpec,
    capability: Capability,
    params: dict,
    *,
    labels: dict[str, str] | None,
    conversation_id: str | None,
    template: str | None = None,
) -> LocalActionPending:
    preview = render_preview(template or capability.preview_template or capability.summary, params, labels)
    await _cancel_previous(session, actor_id)
    ttl = get_settings().local_agent_pending_ttl_seconds
    row = LocalActionPending(
        user_id=actor_id,
        conversation_id=conversation_id,
        agent=spec.id,
        verb=capability.verb,
        params=params,
        preview=preview,
        preview_hash=_preview_hash(spec.id, capability.verb, params, preview),
        state=STATE_PENDING,
        expires_at=_now() + timedelta(seconds=ttl),
    )
    session.add(row)
    await session.commit()
    return row


def requires_phrase(row: LocalActionPending, manifest: LoadedManifest | None = None) -> str | None:
    spec = (manifest or get_manifest()).agents.get(row.agent)
    capability = spec.capability(row.verb) if spec else None
    return capability.confirm_phrase if capability else None


def pending_view(row: LocalActionPending, manifest: LoadedManifest | None = None) -> dict:
    return {
        "id": row.id,
        "agent": row.agent,
        "verb": row.verb,
        "preview": row.preview,
        "speech": spoken_text(row, manifest),
        "expires_at": _aware(row.expires_at).isoformat(),
        "requires_phrase": requires_phrase(row, manifest),
    }


async def current_pending(session: AsyncSession, actor_id: str | None) -> LocalActionPending | None:
    """Pendência viva do usuário (a expirada é marcada como `expired` e some)."""
    row = (
        (
            await session.execute(
                select(LocalActionPending)
                .where(LocalActionPending.user_id == actor_id, LocalActionPending.state == STATE_PENDING)
                .order_by(LocalActionPending.created_at.desc())
            )
        )
        .scalars()
        .first()
    )
    if row is not None and _aware(row.expires_at) <= _now():
        row.state, row.decided_at = STATE_EXPIRED, _now()
        await session.commit()
        return None
    return row


# ---------------------------------------------------------------- execução


def _validate(capability: Capability, params: object) -> dict:
    problem = validate_params(capability.params, params)
    if problem:
        raise LocalAgentsError(422, problem)
    assert isinstance(params, dict)
    return params


def _policy(spec: AgentSpec, capability: Capability, downgraded: bool) -> aurora_policy.Decision:
    return aurora_policy.check(
        f"{aurora_policy.HOST_PREFIX}{aurora_policy.LOCAL_PREFIX}{spec.id}.{capability.verb}",
        aurora_policy.PolicyContext(declared_risk=capability.risk, downgraded=downgraded),
    )


_FORCED_TEMPLATE = "{summary}: {host}"


def _forced_preview(capability: Capability, params: dict) -> tuple[str, dict[str, str]]:
    """Prévia de um verbo R0 que o caminho do LLM mandou aprovar: mostra o destino (só o host da URL)."""
    template = capability.preview_template or _FORCED_TEMPLATE.replace("{summary}", capability.summary)
    return template, {"host": _target_host(params) or "?"}


async def _pending_outcome(
    session: AsyncSession,
    actor_id: str | None,
    spec: AgentSpec,
    capability: Capability,
    params: dict,
    *,
    risk: str,
    labels: dict[str, str] | None,
    conversation_id: str | None,
    forced: bool,
) -> tuple[models.LocalActionResult, LocalActionPending]:
    template, extra = _forced_preview(capability, params) if forced else (None, {})
    pending = await _create_pending(
        session,
        actor_id,
        spec,
        capability,
        params,
        labels={**(labels or {}), **extra},
        conversation_id=conversation_id,
        template=template,
    )
    speech = spoken_question(pending.preview, needs_phrase=bool(capability.confirm_phrase))
    result = _result(spec.id, capability.verb, risk, "needs_approval", speech, pending_id=pending.id)
    return result, pending


async def run_action(
    session: AsyncSession,
    actor_id: str | None,
    agent_id: str,
    verb: str,
    params: dict,
    *,
    labels: dict[str, str] | None = None,
    conversation_id: str | None = None,
    downgraded: bool = False,
    scan: bool = True,
    via: str = "voz",
    force_approval: bool = False,
) -> ActionOutcome:
    """Valida, aplica a política e executa (R0/R1) ou registra a pendência (R2). Sempre audita.

    `force_approval` manda também um verbo R0 pelo portão de aprovação (ex.: URL que veio do LLM, não do usuário).
    """
    started = time.monotonic()
    spec, capability = lookup(agent_id, verb)
    clean = _validate(capability, params)
    decision = _policy(spec, capability, downgraded)
    pending: LocalActionPending | None = None
    findings: list = []
    if decision.denied:
        result = _result(
            spec.id, verb, decision.risk.value, STATUS_DENIED, SPEECH_DENIED_BY_POLICY, code=models.POLICY_DENIED
        )
    elif decision.needs_approval or force_approval:
        result, pending = await _pending_outcome(
            session,
            actor_id,
            spec,
            capability,
            clean,
            risk=decision.risk.value,
            labels=labels,
            conversation_id=conversation_id,
            forced=not decision.needs_approval,
        )
    else:
        result = await _call_host(spec, capability, clean, approved=False)
        if scan:
            result, findings = await _guard_untrusted(session, actor_id, result)
    result = result.model_copy(update={_ELAPSED_MS: int((time.monotonic() - started) * 1000)})
    await _audit(session, actor_id, result, clean, via)
    return ActionOutcome(result, pending, findings)


# Verbos que o botão "Aprovar e executar" (confirmação fora da fala) pode disparar.
CONFIRMED_VERBS: frozenset[tuple[str, str]] = frozenset({("vscode", "claude.open"), ("git", "worktree.add")})


async def run_confirmed(
    session: AsyncSession, actor_id: str | None, agent_id: str, verb: str, params: dict, *, via: str
) -> models.LocalActionResult:
    """Executa um verbo R2 cuja confirmação humana JÁ aconteceu fora da fala (ex.: botão "Aprovar e executar").

    Mesmo portão da pendência: manifesto/flags, parâmetros validados, política (R3 e rebaixamento negam) e aprovação
    assinada ligada a caminho + corpo, emitida só dentro de `user_confirmed`. O chamador é quem garante o gesto humano.
    Só aceita verbo da allowlist `CONFIRMED_VERBS` e que a política mande aprovar (nunca contorna R0/R1 por aqui).
    Verbo com frase de confirmação ou destrutivo exige a frase falada: é recusado aqui, sem chamar o host.
    Sempre audita (sem parâmetros livres).
    """
    started = time.monotonic()
    spec, capability = lookup(agent_id, verb)
    clean = _validate(capability, params)
    decision = _policy(spec, capability, False)
    if (
        (agent_id, verb) not in CONFIRMED_VERBS
        or capability.confirm_phrase
        or capability.destructive
        or decision.denied
        or not decision.needs_approval
    ):
        result = _result(
            spec.id, verb, decision.risk.value, STATUS_DENIED, SPEECH_DENIED_BY_POLICY, code=models.POLICY_DENIED
        )
    else:
        result = await _call_host(spec, capability, clean, approved=True)
    result = result.model_copy(update={_ELAPSED_MS: int((time.monotonic() - started) * 1000)})
    await _audit(session, actor_id, result, clean, via)
    return result


# ---------------------------------------------------------------- decisão


def _flat(text: str) -> str:
    return resolver.flatten(text)


def _word_run(haystack: list[str], needle: list[str]) -> bool:
    """`needle` é uma sequência contígua de palavras de `haystack`."""
    size = len(needle)
    return 0 < size <= len(haystack) and any(haystack[i : i + size] == needle for i in range(len(haystack) - size + 1))


def _assistant_texts(row: LocalActionPending) -> list[str]:
    """Tudo o que a Aurora pode ter falado sobre esta pendência (o microfone pode captar de volta)."""
    return [_flat(text) for text in (row.preview, spoken_text(row), SPEECH_PHRASE_HINT, SPEECH_NEGATED, PHRASE_CLOSING)]


def _is_echo(spoken: str, row: LocalActionPending) -> bool:
    """Eco do TTS (RF-21): a fala é trecho do que a Aurora disse, ou contém o que ela disse."""
    heard = _flat(spoken).split()
    if not heard:
        return True
    for text in _assistant_texts(row):
        words = text.split()
        if _word_run(words, heard) or _word_run(heard, words):
            return True
    return False


def _is_negated(spoken: str) -> bool:
    return bool(_NEGATION_WORDS.intersection(_flat(spoken).split()))


def _phrase_missing(spoken: str | None, phrase: str | None) -> bool:
    """Frase específica: a fala inteira tem de ser a frase (só pontuação/caixa/acento toleradas)."""
    return bool(phrase) and spoken is not None and _flat(spoken) != _flat(phrase or "")


def approval_window_seconds(row: LocalActionPending) -> float:
    """Tempo mínimo entre criar a pendência e aceitar uma aprovação por voz: duração estimada da fala + folga."""
    settings = get_settings()
    speech_seconds = len(spoken_text(row)) / settings.local_agent_speech_chars_per_second
    return speech_seconds + settings.local_agent_approval_grace_seconds


def _too_early(row: LocalActionPending) -> bool:
    return (_now() - _aware(row.created_at)).total_seconds() < approval_window_seconds(row)


def _voice_refusal(row: LocalActionPending, spoken: str, phrase: str | None) -> str | None:
    """Motivo (fala) para recusar uma aprovação por voz, ou None se ela vale."""
    if _too_early(row):
        return SPEECH_TOO_EARLY
    if _is_negated(spoken):
        return SPEECH_NEGATED
    if _is_echo(spoken, row):
        return SPEECH_ECHO
    if _phrase_missing(spoken, phrase):
        return SPEECH_PHRASE_HINT
    return None


async def _claim(session: AsyncSession, row: LocalActionPending, new_state: str) -> bool:
    """Transição atômica `pending -> new_state`: só uma decisão vence (duplo clique/voz+botão)."""
    outcome = await session.execute(
        update(LocalActionPending)
        .where(LocalActionPending.id == row.id, LocalActionPending.state == STATE_PENDING)
        .values(state=new_state, decided_at=_now())
    )
    await session.commit()
    await session.refresh(row)
    return outcome.rowcount == 1


async def _load_owned(session: AsyncSession, actor_id: str | None, pending_id: str) -> LocalActionPending:
    row = (
        await session.execute(
            select(LocalActionPending).where(
                LocalActionPending.id == pending_id, LocalActionPending.user_id == actor_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise LocalAgentsError(404, "Pedido pendente não encontrado.")
    return row


async def _execute_approved(
    session: AsyncSession, actor_id: str | None, row: LocalActionPending
) -> models.LocalActionResult:
    started = time.monotonic()
    spec, capability = lookup(row.agent, row.verb)
    if row.preview_hash != _preview_hash(row.agent, row.verb, row.params, row.preview):
        result = _result(spec.id, row.verb, capability.risk, STATUS_DENIED, SPEECH_TAMPERED, code=models.POLICY_DENIED)
    else:
        result = await _call_host(spec, capability, dict(row.params), approved=True)
        result, _findings = await _guard_untrusted(session, actor_id, result)
    result = result.model_copy(update={_ELAPSED_MS: int((time.monotonic() - started) * 1000)})
    await _audit(session, actor_id, result, dict(row.params), "aprovacao")
    return result


async def decide(
    session: AsyncSession, actor_id: str | None, pending_id: str, *, approve: bool, spoken: str | None = None
) -> Decision:
    """Aprova ou nega a pendência. `spoken` é a fala (voz); ausente = botão do cockpit/Telegram."""
    ensure_enabled()
    row = await _load_owned(session, actor_id, pending_id)
    if row.state != STATE_PENDING:
        return Decision(row.state, SPEECH_GONE, pending=row)
    if _aware(row.expires_at) <= _now():
        await _claim(session, row, STATE_EXPIRED)
        return Decision(STATE_EXPIRED, SPEECH_EXPIRED, pending=row)
    if not approve:
        await _claim(session, row, STATE_DENIED)
        return Decision(STATE_DENIED, SPEECH_CANCELLED, pending=row)
    if spoken is not None:
        refusal = _voice_refusal(row, spoken, requires_phrase(row))
        if refusal:
            return Decision(STATE_PENDING, refusal, pending=row)
    if not await _claim(session, row, STATE_APPROVED):
        return Decision(row.state, SPEECH_GONE, pending=row)
    try:
        result = await _execute_approved(session, actor_id, row)
    except LocalAgentsError as exc:  # agente desligado entre a prévia e o "confirma"
        await _claim_executed(session, row, STATE_DENIED)
        return Decision(STATE_DENIED, exc.detail, pending=row)
    await _claim_executed(session, row, STATE_EXECUTED)
    return Decision(STATE_EXECUTED, result.speech, result, row)


async def _claim_executed(session: AsyncSession, row: LocalActionPending, state: str) -> None:
    row.state, row.decided_at = state, _now()
    await session.commit()


# ---------------------------------------------------------------- fala


@dataclass
class TextOutcome:
    handled: bool
    speech: str = ""
    result: models.LocalActionResult | None = None
    pending: LocalActionPending | None = None
    options: list[str] = field(default_factory=list)


async def handle_text(
    session: AsyncSession, actor_id: str | None, text: str, *, conversation_id: str | None = None
) -> TextOutcome:
    """RF-05 passo 2: resolvedor determinístico (sem LLM). Não casou = `handled=False` (segue para o chat)."""
    ensure_enabled()
    resolution = await resolver.resolve(text, get_manifest(), session=session)
    if resolution is None:
        return TextOutcome(False)
    if isinstance(resolution, resolver.Clarify):
        return TextOutcome(True, resolution.question, options=resolution.options)
    if isinstance(resolution, resolver.Refused):
        denied = _result(
            resolution.agent, resolution.verb, "R3", STATUS_DENIED, resolution.reason, code=models.POLICY_DENIED
        )
        await _audit(session, actor_id, denied, {})
        return TextOutcome(True, resolution.reason, denied)
    outcome = await run_action(
        session,
        actor_id,
        resolution.agent,
        resolution.verb,
        resolution.params,
        labels=resolution.labels,
        conversation_id=conversation_id,
    )
    return TextOutcome(True, outcome.result.speech, outcome.result, outcome.pending)


# ---------------------------------------------------------------- catálogo


async def catalog() -> dict:
    """Manifestos + disponibilidade informada pelo host agent (RF-04). Host fora = `unavailable`."""
    ensure_enabled()
    loaded = get_manifest()
    try:
        host = await desktop_host.local_agents_catalog()
        reason = None
    except desktop_host.DesktopHostError:
        host, reason = {}, SPEECH_HOST_DOWN
    state = {item["id"]: item for item in host.get("agents", []) if isinstance(item, dict) and "id" in item}
    agents = []
    for spec in loaded.agents.values():
        info = state.get(spec.id, {})
        agents.append(
            {
                "id": spec.id,
                "name": spec.name,
                "aliases": spec.aliases,
                "enabled": registry.agent_enabled(spec),
                "availability": info.get("availability", "unavailable"),
                "reason": info.get("reason") or reason,
                "capabilities": [
                    {
                        "verb": cap.verb,
                        "summary": cap.summary,
                        "risk": cap.risk,
                        "approval": cap.approval,
                        "destructive": cap.destructive,
                    }
                    for cap in spec.capabilities
                ],
            }
        )
    return {"enabled": True, "agents": agents, "errors": loaded.errors}
