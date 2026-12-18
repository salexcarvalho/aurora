"""Aurora V2 · conversa multi-turno com ferramentas e check-in determinístico.

`chat` guarda cada turno em `aurora_messages`, monta o histórico com corte por tokens
(estimativa chars/4) e, quando a janela estoura, resume as mensagens antigas com o
modelo `fast` (sem ferramentas). O resumo entra como contexto no primeiro turno do
histórico, nunca no system prompt, para o prefixo cacheado da identidade continuar estável.

`checkin` monta até 6 linhas sem LLM, só com ferramentas R0, e guarda o resultado 10 min por usuário.

Nada aqui registra o texto das conversas em log.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.models import AuroraConversation, AuroraMessage, User
from app.services import (
    agenda_view,
    aurora_chat_orca,
    aurora_context,
    aurora_identity,
    aurora_tools,
    llm,
    orca_intent,
    security_guard,
)
from app.services.aurora_tools import ToolContext
from app.services.project_visibility import STATUS_DISCOVERED

logger = logging.getLogger(__name__)

SUMMARY_MAX_TOKENS = 400
VOICE_MAX_TOKENS = 300
SUMMARY_SYSTEM = (
    "Você resume conversas entre o usuário e a Aurora (assistente pessoal). Escreva em português, em até "
    "12 linhas, só fatos úteis para continuar: decisões, pendências, nomes de projetos, pedidos em aberto "
    "e preferências. Sem saudações, sem inventar nada, sem copiar segredos. Responda apenas com o resumo."
)
SUMMARY_HEADER = "[Resumo da conversa até aqui]"
VOICE_HINT = "[canal: voz. Responda em 1 ou 2 frases curtas, sem listas nem markdown.]\n\n"
SENSITIVE_HINT = (
    "\n\n[aviso do guarda de segurança: o pedido cita uma operação sensível. Não execute nada; "
    "se for o caso, proponha um plano para aprovação humana.]"
)
ORCA_TOOL = "sessoes_orca"
ORCA_HEADER = "[Consulta ao Orca feita agora, antes de responder (leitura R0). Fonte primária do que roda nele.]"
ORCA_RULES = (
    "[Regras: se `consultado` for false (ou houver `error`), diga em UMA frase o `motivo` real; NUNCA diga "
    "'nenhum projeto' nem 'não há projetos' por causa de falha. Com `total` > 0, liste os projetos e worktrees "
    "ativos. Com `total` 0 confirmado, siga `proximo_passo`. Não chame `sessoes_orca` de novo neste turno.]\n"
    "[fim da consulta ao Orca]"
)
TIMEOUT_REPLY = "Demorei demais para responder agora. Tente de novo em instantes."
EMPTY_REPLY = "Não consegui formular uma resposta agora."
CHECKIN_QUESTION = "Em qual vamos andar agora?"
CHECKIN_TTL_SECONDS = 600.0
CHECKIN_WINDOW_HOURS = 6
CHECKIN_SCAN_PROJECTS = 8
CHECKIN_MAX_PROJECTS = 3
CHECKIN_MAX_LINES = 6
LINE_MAX_CHARS = 110
TITLE_MAX_CHARS = 60
K_LINES = "lines"
K_TEXT = "text"
K_EVENTS = "events"
K_ALL_DAY = "all_day"
ROLE_USER = "user"
ROLE_ASSISTANT = "assistant"
CHANNEL_VOICE = "voz"
CHANNEL_COCKPIT = "cockpit"


class ConversationNotFound(LookupError):
    """Sessão inexistente ou de outro usuário (indistinguíveis para o cliente)."""


class InvalidMessage(ValueError):
    """Texto vazio ou acima do limite configurado."""


@dataclass(frozen=True)
class _Window:
    tail: list[AuroraMessage]
    older: list[AuroraMessage]


def estimate_tokens(text: str) -> int:
    return len(text) // 4 + 1


def _clean(text: str, limit: int) -> str:
    flat = " ".join(text.replace("\x00", " ").split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def validate_text(text: str) -> str:
    cleaned = (text or "").replace("\x00", "").strip()
    if not cleaned:
        raise InvalidMessage("Mensagem vazia.")
    limit = get_settings().aurora_chat_max_chars
    if len(cleaned) > limit:
        raise InvalidMessage(f"Mensagem acima de {limit} caracteres.")
    return cleaned


# ------------------------------------------------------------------ conversa


async def _load_conversation(session: AsyncSession, user: User, session_id: str) -> AuroraConversation:
    row = (
        await session.execute(select(AuroraConversation).where(AuroraConversation.session_id == session_id))
    ).scalar_one_or_none()
    if row is None or row.user_id != user.id:
        raise ConversationNotFound("Conversa não encontrada.")
    return row


async def _active_messages(session: AsyncSession, conversation: AuroraConversation) -> list[AuroraMessage]:
    query = select(AuroraMessage).where(AuroraMessage.conversation_id == conversation.id)
    if conversation.summarized_upto_id is not None:
        query = query.where(AuroraMessage.id > conversation.summarized_upto_id)
    rows = (await session.execute(query.order_by(AuroraMessage.id))).scalars().all()
    # run_update é texto gerado a partir do host (não confiável): fora do histórico, do resumo e do LLM.
    return [m for m in rows if not aurora_chat_orca.is_run_update(m)]


def _split_window(messages: list[AuroraMessage], pending_tokens: int, limit: int) -> _Window:
    """Separa o que fica no histórico (`tail`) do que vira resumo (`older`).

    Só corta quando passar do limite; a cauda ocupa até metade dele e começa numa mensagem do usuário.
    """
    if sum(m.tokens_est for m in messages) + pending_tokens <= limit:
        return _Window(tail=messages, older=[])
    budget, used, start = limit // 2, 0, len(messages)
    for index in range(len(messages) - 1, -1, -1):
        used += messages[index].tokens_est
        if used > budget:
            break
        start = index
    while start < len(messages) and messages[start].role != ROLE_USER:
        start += 1
    return _Window(tail=messages[start:], older=messages[:start])


async def _summarize(conversation: AuroraConversation, older: list[AuroraMessage]) -> float | None:
    """Atualiza o resumo com `older` usando o modelo fast. Devolve o custo; None se falhar."""
    parts = [f"Resumo anterior:\n{conversation.summary}"] if conversation.summary else []
    parts.extend(f"{'Usuário' if m.role == ROLE_USER else 'Aurora'}: {m.content}" for m in older)
    try:
        result = await llm.converse(
            system=SUMMARY_SYSTEM, user="\n\n".join(parts), role="fast", max_tokens=SUMMARY_MAX_TOKENS
        )
    except llm.LLMUnavailable:
        logger.warning("aurora_chat_summary_unavailable")
        return None
    text = result.text.strip()
    if not text:
        return None
    conversation.summary = text
    conversation.summarized_upto_id = older[-1].id
    return result.usage.cost_usd or 0.0


def _compose(summary: str | None, tail: list[AuroraMessage], text: str) -> tuple[list[dict], str]:
    """Histórico (role/content) e a mensagem atual; o resumo vai no primeiro turno do usuário."""
    history = [{"role": m.role, "content": m.content} for m in tail]
    if not summary:
        return history, text
    prefix = f"{SUMMARY_HEADER}\n{summary}\n[fim do resumo]\n\n"
    if history:
        history[0]["content"] = prefix + history[0]["content"]
        return history, text
    return history, prefix + text


# -------------------------------------------------------------------- chat


def _prepare_user_turn(
    text: str, channel: str, internal_context: str | None = None, now: datetime | None = None
) -> str:
    """Turno do usuário: dica de canal + texto + data local + contexto interno (nada disso vai ao system)."""
    turn = VOICE_HINT + text if channel == CHANNEL_VOICE else text
    if security_guard.review([text]).has_block:
        turn += SENSITIVE_HINT
    if now is not None:
        turn += "\n\n" + aurora_context.now_line(now)
    if internal_context:
        turn += "\n" + internal_context
    return turn


async def _internal_context(session: AsyncSession, user: User, text: str, now: datetime) -> str | None:
    """System-first: agenda/tarefas internas entram no turno antes do LLM. Falha aqui nunca derruba o chat."""
    try:
        return await aurora_context.build_context(session, user.id, text, now)
    except Exception:
        logger.warning("aurora_internal_context_failed", exc_info=True)
        return None


async def _orca_context(ctx: ToolContext) -> str | None:
    """Pergunta sobre o Orca: consulta o host agent ANTES do LLM (ferramenta R0, auditada) e entrega o resultado."""
    if not orca_intent.wants_orca(ctx.user_text or ""):
        return None
    result = await aurora_tools.execute(ctx, ORCA_TOOL, {})
    return "\n".join([ORCA_HEADER, aurora_tools.model_output(result, ORCA_TOOL), ORCA_RULES])


async def _turn_context(session: AsyncSession, user: User, ctx: ToolContext, text: str, now: datetime) -> str | None:
    """Contexto interno (agenda/tarefas) mais, se a pergunta for sobre o Orca, a consulta real a ele."""
    parts = [await _internal_context(session, user, text, now), await _orca_context(ctx)]
    return "\n".join(part for part in parts if part) or None


async def _open_conversation(
    session: AsyncSession, user: User, session_id: str | None, channel: str
) -> tuple[AuroraConversation, bool]:
    if session_id:
        return await _load_conversation(session, user, session_id), False
    conversation = AuroraConversation(user_id=user.id, channel=channel)
    session.add(conversation)
    await session.flush()
    return conversation, True


async def _discard(session: AsyncSession, conversation: AuroraConversation) -> None:
    await session.delete(conversation)
    await session.commit()


def _add_turn(
    session: AsyncSession, conversation: AuroraConversation, text: str, reply: str, ctx: ToolContext, cost: float | None
) -> None:
    calls = [{"name": c.name, "args_resumo": c.args_resumo, "ok": c.ok} for c in ctx.calls]
    session.add(
        AuroraMessage(conversation_id=conversation.id, role=ROLE_USER, content=text, tokens_est=estimate_tokens(text))
    )
    session.add(
        AuroraMessage(
            conversation_id=conversation.id,
            role=ROLE_ASSISTANT,
            content=reply,
            tool_calls_json=calls or None,
            plan_id=ctx.plan_ids[-1] if ctx.plan_ids else None,
            tokens_est=estimate_tokens(reply),
            cost_usd=cost,
        )
    )
    conversation.updated_at = datetime.now(timezone.utc)


def _max_tokens(configured: int, channel: str) -> int:
    """Voz responde em 1-2 frases: teto menor encurta a geração (só vale na API; o CLI não tem max_tokens)."""
    return min(configured, VOICE_MAX_TOKENS) if channel == CHANNEL_VOICE else configured


def _is_timeout(exc: Exception) -> bool:
    return isinstance(exc, TimeoutError) or (isinstance(exc, llm.SubscriptionError) and exc.kind == "timeout")


async def _converse(
    settings: Settings, ctx: ToolContext, history: list[dict], user_turn: str, channel: str
) -> llm.ConverseResult | None:
    """Uma chamada ao LLM com timeout curto por rodada. Estouro de tempo devolve None (resposta amigável)."""
    voice = channel == CHANNEL_VOICE
    try:
        return await llm.converse(
            system=aurora_identity.system_prompt(),
            user=user_turn,
            history=history,
            role="agent",
            # allow_gated: oferece `executar_plano` (R2), que só pede a aprovação humana e não executa nada.
            tools=aurora_tools.tool_specs(ctx, allow_gated=True),
            max_iterations=settings.aurora_voice_max_iterations if voice else None,
            max_tokens=_max_tokens(settings.aurora_chat_max_tokens, channel),
            timeout=settings.aurora_chat_timeout_seconds,
        )
    except Exception as exc:
        if _is_timeout(exc):
            logger.warning("aurora_chat_timeout channel=%s", channel)
            return None
        raise


def _cost_payload(result: llm.ConverseResult | None, total: float | None, settings: Settings) -> dict:
    if result is None:
        source = "api" if settings.aurora_llm_provider == "anthropic_api" else "cli"
        return {"usd": None, "input_tokens": 0, "output_tokens": 0, "source": source}
    return {
        "usd": total,
        "input_tokens": result.usage.input_tokens or 0,
        "output_tokens": result.usage.output_tokens or 0,
        "source": result.source,
    }


async def chat(session: AsyncSession, user: User, *, text: str, channel: str, session_id: str | None = None) -> dict:
    """Um turno da conversa. Levanta ConversationNotFound, InvalidMessage, LLMUnavailable ou BudgetExhausted.

    Estouro do tempo por rodada (`AURORA_CHAT_TIMEOUT_SECONDS`) não levanta: devolve uma frase curta de erro.
    """
    settings = get_settings()
    clean = validate_text(text)
    started = time.perf_counter()
    conversation, is_new = await _open_conversation(session, user, session_id, channel)
    try:
        window = _split_window(
            await _active_messages(session, conversation),
            estimate_tokens(clean),
            settings.aurora_chat_history_tokens,
        )
        summary_cost = await _summarize(conversation, window.older) if window.older else None
        now = datetime.now(agenda_view.LOCAL_TZ)
        ctx = ToolContext(
            session=session, actor_id=user.id, channel=channel, conversation_id=conversation.id, user_text=clean
        )
        internal_context = await _turn_context(session, user, ctx, clean, now)
        history, user_turn = _compose(
            conversation.summary, window.tail, _prepare_user_turn(clean, channel, internal_context, now)
        )
        llm_started = time.perf_counter()
        result = await _converse(settings, ctx, history, user_turn, channel)
    except Exception:
        if is_new:
            await _discard(session, conversation)
        raise
    reply = TIMEOUT_REPLY if result is None else (result.text.strip() or EMPTY_REPLY)
    logger.info(
        "aurora_chat_timing channel=%s context_ms=%d llm_ms=%d",
        channel,
        int((llm_started - started) * 1000),
        int((time.perf_counter() - llm_started) * 1000),
    )
    chat_cost = result.usage.cost_usd if result else None
    total = None if chat_cost is None else chat_cost + (summary_cost or 0.0)
    _add_turn(session, conversation, clean, reply, ctx, total)
    await session.commit()
    plan_id = ctx.plan_ids[-1] if ctx.plan_ids else None
    return {
        "session_id": conversation.session_id,
        "reply": reply,
        "tool_calls": [{"name": c.name, "args_resumo": c.args_resumo, "ok": c.ok} for c in ctx.calls],
        "plan_id": plan_id,
        "plan": await aurora_chat_orca.plan_card(session, plan_id, user.id),
        "cost": _cost_payload(result, total, settings),
    }


# ------------------------------------------------------- atualizações de runs


async def run_updates(session: AsyncSession, user: User, session_id: str, after_id: int) -> dict:
    """Mensagens `run_update` da conversa (404 se a sessão não é do usuário)."""
    conversation = await _load_conversation(session, user, session_id)
    return {"messages": await aurora_chat_orca.list_updates(session, conversation, after_id)}


# ----------------------------------------------------------------- check-in

_checkin_cache: dict[str, tuple[float, dict]] = {}


def clear_checkin_cache() -> None:
    _checkin_cache.clear()


def _agenda_line(data: dict, now: datetime) -> str | None:
    if not data.get(K_EVENTS) and not data.get("captured_at"):
        return None  # sem snapshot sincronizado: não afirmar agenda vazia
    horizon = now + timedelta(hours=CHECKIN_WINDOW_HOURS)
    upcoming: list[str] = []
    for event in data.get(K_EVENTS) or []:
        if event.get(K_ALL_DAY) or not event.get("start"):
            continue
        start = datetime.fromisoformat(event["start"]).astimezone(agenda_view.LOCAL_TZ)
        if now <= start <= horizon:
            upcoming.append(f"{start:%H:%M} {_clean(str(event.get('title') or 'sem título'), TITLE_MAX_CHARS)}")
    if not upcoming:
        return f"Agenda: nada marcado nas próximas {CHECKIN_WINDOW_HOURS} horas."
    return "Agenda: " + "; ".join(upcoming[:3]) + "."


def _alert_line(data: dict, _now: datetime) -> str | None:
    alerts = data.get("alerts") or []
    if not alerts:
        return None
    first = alerts[0]
    area = f" ({_clean(str(first['area']), 40)})" if first.get("area") else ""
    return f"Alerta: {_clean(str(first.get('event') or 'alerta ativo'), LINE_MAX_CHARS)}{area}."


async def _project_lines(ctx: ToolContext) -> list[str]:
    listing = await aurora_tools.execute(ctx, "listar_projetos", {})
    if not listing.get("ok"):
        return []
    scored: list[tuple[int, str]] = []
    projects = [
        p
        for p in listing["data"].get("projetos", [])
        if not p.get(aurora_tools.K_RESTRITO) and p.get("status") != STATUS_DISCOVERED  # descoberto: fora (D-03)
    ]
    for project in projects[:CHECKIN_SCAN_PROJECTS]:
        result = await aurora_tools.execute(ctx, "o_que_falta", {aurora_tools.K_ALIAS: project["id"]})
        data = result.get("data") or {}
        if not result.get("ok") or not data.get(aurora_tools.K_PROXIMA):
            continue
        line = f"{project['nome']}: {_clean(str(data[aurora_tools.K_PROXIMA]), LINE_MAX_CHARS)}"
        scored.append((len(data.get(aurora_tools.K_PENDENCIAS) or []), line))
    scored.sort(key=lambda item: -item[0])
    return [line for _, line in scored[:CHECKIN_MAX_PROJECTS]]


async def _safe_line(name: str, ctx: ToolContext, builder: Callable[[dict, datetime], str | None], now: datetime):
    """Linha do check-in a partir de uma ferramenta; ferramenta ou parse falhando omite a linha."""
    result = await aurora_tools.execute(ctx, name, {})
    if not result.get("ok"):
        return None
    try:
        return builder(result["data"], now)
    except (KeyError, TypeError, ValueError):
        logger.warning("aurora_checkin_parse_failed", extra={"tool": name})
        return None


async def _build_checkin(session: AsyncSession, user: User) -> list[str]:
    ctx = ToolContext(session=session, actor_id=user.id, channel=CHANNEL_COCKPIT)
    now = datetime.now(agenda_view.LOCAL_TZ)
    lines = [
        await _safe_line("agenda", ctx, _agenda_line, now),
        await _safe_line("clima_e_alertas", ctx, _alert_line, now),
    ]
    found = [line for line in lines if line]
    found.extend(await _project_lines(ctx))
    return [*found, CHECKIN_QUESTION]


def _runs_line(count: int) -> str:
    return f"{count} execução em andamento." if count == 1 else f"{count} execuções em andamento."


def _with_runs(lines: list[str], active: int) -> list[str]:
    """Insere a linha de execuções antes da pergunta final, mantendo o teto de 6 linhas (corta projetos)."""
    if active <= 0:
        return lines
    body = lines[:-1][: CHECKIN_MAX_LINES - 2]
    return [*body, _runs_line(active), lines[-1]]


async def checkin(session: AsyncSession, user: User) -> dict:
    """Resumo de até 6 linhas, sem LLM. Cache de 10 min por usuário.

    A linha "N execuções em andamento" nunca vai para o cache: é consultada a cada chamada.
    """
    active = await aurora_chat_orca.count_active_runs(session, user.id)
    cached = _checkin_cache.get(user.id)
    if cached and time.monotonic() - cached[0] < CHECKIN_TTL_SECONDS:
        lines = _with_runs(cached[1][K_LINES], active)
        return {**cached[1], K_LINES: lines, K_TEXT: "\n".join(lines), "cached": True}
    base = await _build_checkin(session, user)
    payload = {
        K_TEXT: "\n".join(base),
        K_LINES: base,
        "cached": False,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    _checkin_cache[user.id] = (time.monotonic(), payload)
    lines = _with_runs(base, active)
    return {**payload, K_LINES: lines, K_TEXT: "\n".join(lines)}
