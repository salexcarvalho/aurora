"""Aurora V4 · bot do Telegram (long polling, sem webhook e sem porta aberta).

Fluxo: `getUpdates` -> allowlist -> texto/voz/comando/botão -> serviços da Aurora (sem HTTP interno).

  * Allowlist: só chat E remetente em `TELEGRAM_ALLOWED_CHAT_IDS` são atendidos. O resto é ignorado,
    sem resposta, e vira uma linha de auditoria (ids apenas; o conteúdo da mensagem nunca é lido nem logado).
  * Texto vira `aurora_chat.chat(channel="telegram")`, com uma sessão por chat guardada em `telegram_state`.
  * Voz (ogg) -> `stt.transcribe` -> chat -> resposta em texto (começa com o que foi entendido, em itálico)
    e em voz (`tts_engine.synthesize_ogg_opus`; sem voz disponível, só texto).
  * Plano pendente no retorno do chat -> botões Aprovar / Ajustar / Recusar. O `callback_data` é assinado
    (HMAC-SHA256 truncado + expiração de 30 min) e a decisão passa por `aurora_plan_decision.decide`
    com origem "telegram", o mesmo serviço do cockpit.
  * Alertas: lê `alerts.jsonl` e envia os níveis importante/urgente. Das 22h às 7h (America/Sao_Paulo, pelo
    horário do alerta) só "urgente" sai; os demais desse período são DESCARTADOS (continuam no sino do cockpit).
    O cursor fica em `telegram_state`; na primeira execução parte do fim do arquivo (não despeja histórico).

O token vai na URL da API do Telegram: nada aqui loga URL, e o logger do httpx é filtrado.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import html
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import db as db_module
from app.config import get_settings
from app.models import AuroraPlan, OrcaRun, Project, TelegramState, User
from app.services import (
    agenda_sync,
    aurora_alert_feed,
    aurora_chat,
    aurora_plan_decision,
    aurora_tools,
    auth,
    llm,
    morning_briefing,
    stt,
    weather_sync,
)

logger = logging.getLogger(__name__)

API_BASE = "https://api.telegram.org"
CHANNEL = "telegram"
MAX_MESSAGE_CHARS = 4096
HEARD_MAX_CHARS = 500
VOICE_MAX_CHARS = 1200
FILE_MAX_BYTES = 20 * 1024 * 1024
LOCAL_TZ = ZoneInfo("America/Sao_Paulo")

# callback_data (limite do Telegram: 64 bytes): "<ação>.<expiração base36>.<plan_id>.<mac>"
CALLBACK_TTL_SECONDS = 30 * 60
CALLBACK_MAC_BYTES = 12
CALLBACK_MAX_BYTES = 64
CALLBACK_PARTS = 4
ACTION_APPROVE = "a"
ACTION_ADJUST = "j"
ACTION_REJECT = "r"
ACTIONS = (ACTION_APPROVE, ACTION_ADJUST, ACTION_REJECT)
REASON_INVALID = "invalid"
REASON_EXPIRED = "expired"

# estado (tabela telegram_state)
K_OFFSET = "offset"
K_ALERT_CURSOR = "alert_cursor"
SESSION_PREFIX = "session:"
ADJUST_PREFIX = "adjust:"

# alertas
ALERT_LEVELS = ("importante", "urgente")
LEVEL_URGENT = "urgente"
QUIET_START_HOUR = 22
QUIET_END_HOUR = 7
ALERT_MAX_AGE = timedelta(hours=12)

DENY_AUDIT_INTERVAL_S = 60.0
DENY_CACHE_MAX = 256
MAX_BACKOFF_S = 60.0
K_CALLBACK_QUERY = "callback_query"
K_SESSION_ID = "session_id"
K_CHAT_ID = "chat_id"
K_ERROR = "error"
K_MESSAGE = "message"
K_UPDATE_ID = "update_id"
K_REASON = "reason"
K_VOICE = "voice"
UPDATE_TYPES = [K_MESSAGE, K_CALLBACK_QUERY]

HELP_TEXT = (
    "Comandos da Aurora:\n"
    "/checkin - resumo rápido do momento\n"
    "/agenda - agenda de hoje\n"
    "/clima - clima e alertas\n"
    "/execucoes - últimas execuções no Orca\n"
    "/bomdia - resumo da manhã\n"
    "/ajuda - esta lista\n\n"
    "Texto ou áudio: converse normalmente."
)
MSG_NO_OWNER = "A Aurora ainda não tem um dono configurado."
MSG_UNAVAILABLE = "A Aurora não conseguiu responder agora. Tente de novo em instantes."
MSG_VOICE_FAIL = "Não consegui entender o áudio. Tente de novo ou escreva a mensagem."
MSG_VOICE_EMPTY = "Não entendi nada nesse áudio."
MSG_ADJUST_ASK = "Certo. Mande a próxima mensagem com o ajuste que você quer no plano."
MSG_PLAN_PENDING = "Plano aguardando aprovação no cockpit."
CALLBACK_REJECTED = {
    REASON_INVALID: "Botão inválido.",
    REASON_EXPIRED: "Botão expirado. Peça o plano de novo.",
}
DECISION_ERRORS: dict[type[Exception], str] = {
    aurora_plan_decision.PlanNotFound: "Plano não encontrado.",
    aurora_plan_decision.PlanAlreadyDecided: "Esse plano já foi decidido.",
    aurora_plan_decision.FallbackNotApprovable: "Esse plano exige decisão fora do bot.",
    aurora_plan_decision.PolicyDenied: "A política negou esse plano (repositório restrito). Só dá para recusar.",
}

_TOKEN_IN_URL = re.compile(r"bot\d+:[A-Za-z0-9_-]+")


class _RedactTokenFilter(logging.Filter):
    """O httpx loga a URL das requisições, e a URL da API do Telegram carrega o token."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if "bot" in message:
            record.msg = _TOKEN_IN_URL.sub("bot<redacted>", message)
            record.args = ()
        return True


for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).addFilter(_RedactTokenFilter())


# ------------------------------------------------------------------ formatação


def escape(text: str) -> str:
    return html.escape(text, quote=False)


def _fit_prefix(line: str, limit: int) -> int:
    """Maior tamanho de prefixo de `line` cujo HTML escapado cabe em `limit` (prefere cortar em espaço)."""
    size = min(len(line), limit)
    while size > 1:
        overflow = len(escape(line[:size])) - limit
        if overflow <= 0:
            break
        size = max(1, size - overflow)
    if size < len(line):
        space = line.rfind(" ", 0, size)
        if space > size // 2:
            size = space + 1
    return size


class _Chunker:
    """Junta linhas já escapadas em blocos de até `limit` caracteres."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.chunks: list[str] = []
        self._lines: list[str] = []
        self._used = 0

    def flush(self) -> None:
        if self._lines:
            self.chunks.append("\n".join(self._lines))
        self._lines, self._used = [], 0

    def add_line(self, escaped: str) -> None:
        extra = len(escaped) + (1 if self._lines else 0)
        if self._lines and self._used + extra > self.limit:
            self.flush()
            extra = len(escaped)
        self._lines.append(escaped)
        self._used += extra

    def add_block(self, escaped: str) -> None:
        """Bloco que já ocupa um envio inteiro (pedaço de linha maior que o limite)."""
        self.flush()
        self.chunks.append(escaped)


def split_message(text: str, limit: int = MAX_MESSAGE_CHARS) -> list[str]:
    """Quebra texto puro em blocos HTML (já escapados) de até `limit` caracteres.

    Quebra em fim de linha; linha maior que o limite quebra em espaço (ou no limite). Como o escape
    acontece depois do corte, nenhuma entidade (`&amp;`) é partida ao meio, e não há tags para fechar.
    """
    chunker = _Chunker(limit)
    for line in text.split("\n"):
        rest = line
        while len(escape(rest)) > limit:
            size = _fit_prefix(rest, limit)
            chunker.add_block(escape(rest[:size]))
            rest = rest[size:]
        chunker.add_line(escape(rest))
    chunker.flush()
    return [chunk.strip("\n") for chunk in chunker.chunks if chunk.strip()] or [""]


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _speakable(text: str) -> str:
    plain = text.translate({ord(c): None for c in "*_`#"})
    if len(plain) <= VOICE_MAX_CHARS:
        return plain
    cut = plain[:VOICE_MAX_CHARS]
    end = cut.rfind(". ")
    return cut[: end + 1] if end > VOICE_MAX_CHARS // 2 else cut


def _plain_from_markdown(markdown: str) -> str:
    lines: list[str] = []
    for raw in markdown.splitlines():
        line = raw.rstrip()
        if line.startswith("#"):
            line = line.lstrip("#").strip()
        elif line.startswith("- "):
            line = "• " + line[2:]
        elif len(line) > 2 and line.startswith("_") and line.endswith("_"):
            line = line[1:-1]
        lines.append(line)
    return "\n".join(lines).strip()


# ------------------------------------------------------------------ botões assinados


def _b36(value: int) -> str:
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while True:
        value, rest = divmod(value, 36)
        out = digits[rest] + out
        if value == 0:
            return out


def _mac(secret: str, action: str, expires: str, plan_id: str, chat_id: int) -> str:
    message = f"{action}|{expires}|{plan_id}|{chat_id}".encode()
    digest = hmac.new(secret.encode(), message, hashlib.sha256).digest()[:CALLBACK_MAC_BYTES]
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def sign_callback(secret: str, action: str, plan_id: str, chat_id: int, now: float | None = None) -> str | None:
    """`callback_data` assinado; `None` se não couber nos 64 bytes do Telegram."""
    expires = _b36(int((time.time() if now is None else now) + CALLBACK_TTL_SECONDS))
    data = f"{action}.{expires}.{plan_id}.{_mac(secret, action, expires, plan_id, chat_id)}"
    return data if len(data.encode()) <= CALLBACK_MAX_BYTES else None


@dataclass(frozen=True)
class CallbackCheck:
    reason: str | None  # None = válido
    action: str = ""
    plan_id: str = ""


def verify_callback(secret: str, data: str, chat_id: int, now: float | None = None) -> CallbackCheck:
    parts = data.split(".")
    if len(parts) != CALLBACK_PARTS or parts[0] not in ACTIONS:
        return CallbackCheck(REASON_INVALID)
    action, expires, plan_id, given = parts
    expected = _mac(secret, action, expires, plan_id, chat_id)
    if not hmac.compare_digest(expected.encode(), given.encode()):
        return CallbackCheck(REASON_INVALID)
    try:
        deadline = int(expires, 36)
    except ValueError:
        return CallbackCheck(REASON_INVALID)
    if (time.time() if now is None else now) > deadline:
        return CallbackCheck(REASON_EXPIRED)
    return CallbackCheck(None, action, plan_id)


# ------------------------------------------------------------------ cliente da API


class TelegramError(RuntimeError):
    """Falha na API do Telegram. A mensagem nunca carrega URL nem token."""


class TelegramClient:
    def __init__(self, token: str, http: httpx.AsyncClient) -> None:
        self._token = token
        self._http = http

    async def _call(
        self,
        method: str,
        *,
        body: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> Any:
        # `timeout=None` DESLIGA o timeout no httpx: sem prazo explícito vale o padrão do cliente.
        options: dict[str, Any] = {} if timeout is None else {"timeout": timeout}
        try:
            response = await self._http.post(
                f"{API_BASE}/bot{self._token}/{method}", json=body, data=data, files=files, **options
            )
            payload = response.json()
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise TelegramError(f"{method}: {type(exc).__name__}") from None
        except ValueError:
            raise TelegramError(f"{method}: resposta inválida") from None
        if not isinstance(payload, dict) or not payload.get("ok"):
            code = payload.get("error_code") if isinstance(payload, dict) else None
            raise TelegramError(f"{method}: erro {code}")
        return payload.get("result")

    async def get_updates(self, offset: int | None, poll_timeout: int) -> list[dict[str, Any]]:
        body: dict[str, Any] = {"timeout": poll_timeout, "allowed_updates": UPDATE_TYPES}
        if offset is not None:
            body["offset"] = offset
        result = await self._call("getUpdates", body=body, timeout=poll_timeout + 15.0)
        return result if isinstance(result, list) else []

    async def send_message(self, chat_id: int, html_text: str, reply_markup: dict | None = None) -> None:
        body: dict[str, Any] = {
            K_CHAT_ID: chat_id,
            "text": html_text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup:
            body["reply_markup"] = reply_markup
        await self._call("sendMessage", body=body)

    async def send_voice(self, chat_id: int, audio: bytes) -> None:
        await self._call(
            "sendVoice",
            data={K_CHAT_ID: str(chat_id)},
            files={K_VOICE: ("aurora.ogg", audio, "audio/ogg")},
        )

    async def send_action(self, chat_id: int, action: str) -> None:
        await self._call("sendChatAction", body={K_CHAT_ID: chat_id, "action": action})

    async def answer_callback(self, callback_id: str, text: str = "", alert: bool = False) -> None:
        body: dict[str, Any] = {"callback_query_id": callback_id, "text": text[:200], "show_alert": alert}
        await self._call("answerCallbackQuery", body=body)

    async def clear_keyboard(self, chat_id: int, message_id: int) -> None:
        body = {K_CHAT_ID: chat_id, "message_id": message_id, "reply_markup": {"inline_keyboard": []}}
        await self._call("editMessageReplyMarkup", body=body)

    async def file_path(self, file_id: str) -> str:
        result = await self._call("getFile", body={"file_id": file_id})
        path = result.get("file_path") if isinstance(result, dict) else None
        if not isinstance(path, str) or not path:
            raise TelegramError("getFile: sem file_path")
        return path

    async def download(self, file_path: str) -> bytes:
        try:
            response = await self._http.get(f"{API_BASE}/file/bot{self._token}/{file_path}")
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise TelegramError(f"download: {type(exc).__name__}") from None
        if response.status_code != httpx.codes.OK or len(response.content) > FILE_MAX_BYTES:
            raise TelegramError("download: arquivo indisponível")
        return response.content


# ------------------------------------------------------------------ estado


async def _get_state(key: str) -> str | None:
    async with db_module.SessionLocal() as session:
        row = await session.get(TelegramState, key)
        return row.value if row else None


async def _set_state(key: str, value: str) -> None:
    async with db_module.SessionLocal() as session:
        row = await session.get(TelegramState, key)
        if row is None:
            session.add(TelegramState(key=key, value=value))
        else:
            row.value = value
        await session.commit()


async def _del_state(key: str) -> None:
    async with db_module.SessionLocal() as session:
        row = await session.get(TelegramState, key)
        if row is not None:
            await session.delete(row)
            await session.commit()


# ------------------------------------------------------------------ comandos (texto puro)


def _hhmm(iso: str | None) -> str:
    try:
        return datetime.fromisoformat(iso or "").strftime("%H:%M")
    except ValueError:
        return "--:--"


def format_agenda(view: dict[str, Any]) -> str:
    day = datetime.fromisoformat(view["date"]).strftime("%d/%m")
    events = view.get("events") or []
    if not events:
        return f"Agenda de {day}: sem compromissos."
    lines = [f"Agenda de {day}:"]
    for event in events:
        when = "dia todo" if event.get("all_day") else f"{_hhmm(event.get('start'))}-{_hhmm(event.get('end'))}"
        flag = " (conflito)" if event.get("conflict") else ""
        lines.append(f"{when}  {event.get('title') or '(sem título)'}{flag}")
    return "\n".join(lines)


def format_weather(data: dict[str, Any]) -> str:
    current = data.get("current")
    place = (data.get("location") or {}).get("name", "")
    lines = []
    if current:
        lines.append(f"{place}: {current.get('description')}, {round(current.get('temperature_c') or 0)} °C")
    for day in (data.get("daily") or [])[:3]:
        lines.append(
            f"{str(day.get('date'))[-5:]}: {round(day.get('t_min') or 0)}-{round(day.get('t_max') or 0)} °C, "
            f"{day.get('description')}"
        )
    lines.extend(f"Alerta ({alert.get('color')}): {alert.get('event')}" for alert in data.get("alerts") or [])
    return "\n".join(lines) or "Sem dados de clima no momento."


def format_runs(rows: list[tuple[OrcaRun, str | None]]) -> str:
    if not rows:
        return "Nenhuma execução registrada."
    lines = ["Últimas execuções:"]
    for run, project in rows:
        line = f"{project or 'sem projeto'} · {run.state} · {run.branch}"
        lines.append(f"{line}\n{run.pr_url}" if run.pr_url else line)
    return "\n".join(lines)


def format_alert(alert: aurora_alert_feed.FeedAlert) -> str:
    head = f"[{alert.level.upper()}] {alert.title}"
    return f"{head}\n{alert.body}" if alert.body else head


# ------------------------------------------------------------------ alertas (regras puras)


def in_quiet_hours(moment: datetime) -> bool:
    hour = moment.astimezone(LOCAL_TZ).hour
    return hour >= QUIET_START_HOUR or hour < QUIET_END_HOUR


def should_forward(alert: aurora_alert_feed.FeedAlert, now: datetime) -> bool:
    if alert.level not in ALERT_LEVELS or now - alert.at > ALERT_MAX_AGE:
        return False
    return alert.level == LEVEL_URGENT or not in_quiet_hours(alert.at)


def _is_after(alert: aurora_alert_feed.FeedAlert, cursor_at: datetime, cursor_ids: set[str]) -> bool:
    return alert.at > cursor_at or (alert.at == cursor_at and alert.id not in cursor_ids)


def _cursor_json(moment: datetime, ids: set[str]) -> str:
    return json.dumps({"at": moment.isoformat(), "ids": sorted(ids)})


def _parse_cursor(raw: str | None) -> tuple[datetime, set[str]] | None:
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return datetime.fromisoformat(data["at"]), {str(i) for i in data.get("ids", [])}
    except (ValueError, KeyError, TypeError):
        return None


def _advance(cursor: tuple[datetime, set[str]], seen: list[aurora_alert_feed.FeedAlert]) -> tuple[datetime, set[str]]:
    moment, ids = cursor
    for alert in seen:
        if alert.at > moment:
            moment, ids = alert.at, {alert.id}
        elif alert.at == moment:
            ids.add(alert.id)
    return moment, ids


# ------------------------------------------------------------------ bot


class TelegramBot:
    def __init__(self, client: TelegramClient) -> None:
        self.client = client
        self._offset: int | None = None
        self._offset_loaded = False
        self._denied_at: dict[tuple[Any, Any], float] = {}
        self._warned_no_secret = False

    # ---- polling

    async def poll_once(self) -> int:
        """Um ciclo de long polling. Devolve quantos updates foram tratados."""
        if not self._offset_loaded:
            raw = await _get_state(K_OFFSET)
            self._offset = int(raw) if raw and raw.isdigit() else None
            self._offset_loaded = True
        updates = await self.client.get_updates(self._offset, get_settings().telegram_poll_timeout_seconds)
        for update in updates:
            await self.handle_update(update)
            update_id = update.get(K_UPDATE_ID)
            if isinstance(update_id, int):
                self._offset = update_id + 1
                await _set_state(K_OFFSET, str(self._offset))
        return len(updates)

    async def handle_update(self, update: dict[str, Any]) -> None:
        try:
            if isinstance(update.get(K_CALLBACK_QUERY), dict):
                await self._on_callback(update[K_CALLBACK_QUERY])
            elif isinstance(update.get(K_MESSAGE), dict):
                await self._on_message(update[K_MESSAGE])
        except Exception:  # noqa: BLE001 - um update ruim não derruba o laço
            logger.exception("telegram_update_failed", extra={K_UPDATE_ID: update.get(K_UPDATE_ID)})

    # ---- acesso

    @staticmethod
    def _allowed(chat_id: Any, sender_id: Any) -> bool:
        allowed = get_settings().telegram_allowed_chats
        return isinstance(chat_id, int) and chat_id in allowed and sender_id in allowed

    async def _deny(self, chat_id: Any, sender_id: Any, kind: str) -> None:
        """Ignora em silêncio e audita (no máximo 1x por minuto por origem; só ids, nunca conteúdo)."""
        key = (chat_id, sender_id)
        now = time.monotonic()
        if now - self._denied_at.get(key, -DENY_AUDIT_INTERVAL_S) < DENY_AUDIT_INTERVAL_S:
            return
        if len(self._denied_at) >= DENY_CACHE_MAX:
            self._denied_at.clear()
        self._denied_at[key] = now
        async with db_module.SessionLocal() as session:
            await auth.audit(
                session,
                "telegram.denied",
                None,
                resource=f"chat:{chat_id}",
                status_value="denied",
                metadata={K_CHAT_ID: chat_id, "from_id": sender_id, "kind": kind},
            )

    @staticmethod
    async def _owner(session: AsyncSession) -> User | None:
        owner_id = await agenda_sync.owner_user_id(session)
        return await session.get(User, owner_id) if owner_id else None

    # ---- envio

    async def _send(self, chat_id: int, text: str, *, header_html: str = "", markup: dict | None = None) -> None:
        chunks = split_message(text, MAX_MESSAGE_CHARS - len(header_html))
        for index, chunk in enumerate(chunks):
            is_last = index == len(chunks) - 1
            body = header_html + chunk if index == 0 else chunk
            await self.client.send_message(chat_id, body, markup if is_last else None)

    async def _safe_send(self, chat_id: int, text: str) -> None:
        try:
            await self._send(chat_id, text)
        except TelegramError as exc:
            logger.warning("telegram_send_failed", extra={K_ERROR: str(exc)})

    async def _typing(self, chat_id: int) -> None:
        with contextlib.suppress(TelegramError):
            await self.client.send_action(chat_id, "typing")

    @staticmethod
    async def _synthesize(text: str) -> bytes | None:
        try:
            from app.services import tts_engine  # noqa: PLC0415 - contrato de voz do outro módulo, carga preguiçosa

            return await tts_engine.synthesize_ogg_opus(text)
        except ImportError:
            return None
        except Exception as exc:  # noqa: BLE001 - qualquer falha de voz cai para só texto
            logger.info("telegram_voice_skipped", extra={K_ERROR: type(exc).__name__})
            return None

    async def _send_voice(self, chat_id: int, text: str) -> None:
        audio = await self._synthesize(_speakable(text))
        if not audio:
            return
        try:
            await self.client.send_voice(chat_id, audio)
        except TelegramError as exc:
            logger.warning("telegram_voice_send_failed", extra={K_ERROR: str(exc)})

    # ---- mensagens

    async def _on_message(self, msg: dict[str, Any]) -> None:
        chat_id = (msg.get("chat") or {}).get("id")
        sender_id = (msg.get("from") or {}).get("id")
        if not self._allowed(chat_id, sender_id):
            await self._deny(chat_id, sender_id, K_MESSAGE)
            return
        async with db_module.SessionLocal() as session:
            user = await self._owner(session)
            if user is None:
                await self._safe_send(chat_id, MSG_NO_OWNER)
                return
            await self._route(session, user, chat_id, msg)

    async def _route(self, session: AsyncSession, user: User, chat_id: int, msg: dict[str, Any]) -> None:
        text = msg.get("text")
        if isinstance(msg.get(K_VOICE), dict):
            await self._on_voice(session, user, chat_id, msg[K_VOICE])
        elif isinstance(text, str) and text.startswith("/"):
            await self._on_command(session, user, chat_id, text)
        elif isinstance(text, str) and text.strip():
            await self._converse(session, user, chat_id, text)

    async def _on_voice(self, session: AsyncSession, user: User, chat_id: int, voice: dict[str, Any]) -> None:
        await self._typing(chat_id)
        heard = await self._transcribe(chat_id, voice)
        if heard:
            await self._converse(session, user, chat_id, heard, heard=heard)

    async def _transcribe(self, chat_id: int, voice: dict[str, Any]) -> str | None:
        limit = get_settings().local_stt_max_audio_bytes
        file_id = voice.get("file_id")
        if not isinstance(file_id, str) or (voice.get("file_size") or 0) > limit:
            await self._safe_send(chat_id, MSG_VOICE_FAIL)
            return None
        try:
            data = await self.client.download(await self.client.file_path(file_id))
            result = await stt.transcribe(data, suffix=".ogg")
        except (TelegramError, stt.STTUnavailable, stt.STTTimeout, stt.STTInvalidAudio) as exc:
            logger.info("telegram_stt_failed", extra={K_ERROR: type(exc).__name__})
            await self._safe_send(chat_id, MSG_VOICE_FAIL)
            return None
        text = (result.text or "").strip()
        if not text:
            await self._safe_send(chat_id, MSG_VOICE_EMPTY)
        return text or None

    async def _converse(
        self, session: AsyncSession, user: User, chat_id: int, text: str, *, heard: str | None = None
    ) -> None:
        await self._typing(chat_id)
        adjusting = await _get_state(f"{ADJUST_PREFIX}{chat_id}")
        if adjusting:
            await _del_state(f"{ADJUST_PREFIX}{chat_id}")
            text = f"Ajuste para o plano {adjusting}: {text}\nCrie um novo plano com esse ajuste."
        result = await self._chat(session, user, chat_id, text)
        if result is None:
            return
        reply = result["reply"]
        markup, hint = self._approval_markup(chat_id, result.get("plan_id"))
        header = f"<i>{escape(_truncate(heard, HEARD_MAX_CHARS))}</i>\n\n" if heard else ""
        await self._send(chat_id, f"{reply}\n\n{hint}" if hint else reply, header_html=header, markup=markup)
        if heard:
            await self._send_voice(chat_id, reply)

    async def _chat(self, session: AsyncSession, user: User, chat_id: int, text: str) -> dict[str, Any] | None:
        key = f"{SESSION_PREFIX}{chat_id}"
        session_id = await _get_state(key)
        try:
            try:
                result = await aurora_chat.chat(session, user, text=text, channel=CHANNEL, session_id=session_id)
            except aurora_chat.ConversationNotFound:
                result = await aurora_chat.chat(session, user, text=text, channel=CHANNEL, session_id=None)
        except aurora_chat.InvalidMessage as exc:
            await self._safe_send(chat_id, str(exc))
            return None
        except llm.BudgetExhausted as exc:
            await self._safe_send(chat_id, str(exc))
            return None
        except llm.LLMUnavailable:
            await self._safe_send(chat_id, MSG_UNAVAILABLE)
            return None
        if result.get(K_SESSION_ID) and result[K_SESSION_ID] != session_id:
            await _set_state(key, result[K_SESSION_ID])
        return result

    # ---- botões de aprovação

    def _approval_markup(self, chat_id: int, plan_id: str | None) -> tuple[dict | None, str]:
        """(teclado, aviso). Sem segredo ou sem plano não há botões."""
        if not plan_id:
            return None, ""
        secret = get_settings().telegram_callback_secret.get_secret_value()
        if not secret:
            if not self._warned_no_secret:
                self._warned_no_secret = True
                logger.info("telegram_buttons_disabled", extra={K_REASON: "TELEGRAM_CALLBACK_SECRET vazio"})
            return None, MSG_PLAN_PENDING
        labels = ((ACTION_APPROVE, "✅ Aprovar"), (ACTION_ADJUST, "✏️ Ajustar"), (ACTION_REJECT, "❌ Recusar"))
        row = []
        for action, label in labels:
            data = sign_callback(secret, action, plan_id, chat_id)
            if data is None:
                return None, MSG_PLAN_PENDING
            row.append({"text": label, "callback_data": data})
        return {"inline_keyboard": [row]}, ""

    async def _on_callback(self, query: dict[str, Any]) -> None:
        message = query.get(K_MESSAGE) or {}
        chat_id = (message.get("chat") or {}).get("id")
        sender_id = (query.get("from") or {}).get("id")
        if not self._allowed(chat_id, sender_id):
            await self._deny(chat_id, sender_id, "callback")
            return
        callback_id = str(query.get("id"))
        secret = get_settings().telegram_callback_secret.get_secret_value()
        check = (
            verify_callback(secret, str(query.get("data") or ""), chat_id) if secret else CallbackCheck(REASON_INVALID)
        )
        if check.reason:
            await self._answer(callback_id, CALLBACK_REJECTED[check.reason], alert=True)
            await self._audit_callback_rejected(chat_id, check.reason)
            return
        answer = await self._apply_action(chat_id, check.action, check.plan_id)
        await self._answer(callback_id, answer)
        message_id = message.get("message_id")
        if isinstance(message_id, int):
            with contextlib.suppress(TelegramError):
                await self.client.clear_keyboard(chat_id, message_id)
        await self._safe_send(chat_id, answer)

    async def _answer(self, callback_id: str, text: str, alert: bool = False) -> None:
        with contextlib.suppress(TelegramError):
            await self.client.answer_callback(callback_id, text, alert)

    @staticmethod
    async def _audit_callback_rejected(chat_id: int, reason: str) -> None:
        async with db_module.SessionLocal() as session:
            await auth.audit(
                session,
                "telegram.callback.rejected",
                None,
                resource=f"chat:{chat_id}",
                status_value="denied",
                metadata={K_REASON: reason},
            )

    async def _apply_action(self, chat_id: int, action: str, plan_id: str) -> str:
        if action == ACTION_ADJUST:
            await _set_state(f"{ADJUST_PREFIX}{chat_id}", plan_id)
            return MSG_ADJUST_ASK
        decision = "approved" if action == ACTION_APPROVE else "rejected"
        async with db_module.SessionLocal() as session:
            user = await self._owner(session)
            if user is None:
                return MSG_NO_OWNER
            try:
                result = await aurora_plan_decision.decide(
                    session,
                    user,
                    plan_id,
                    decision,
                    note="decisão via Telegram",
                    source=aurora_plan_decision.SOURCE_TELEGRAM,
                )
            except tuple(DECISION_ERRORS) as exc:
                return DECISION_ERRORS[type(exc)]
        if decision == "rejected":
            return "Plano recusado."
        if result.push is not None:
            if result.push.ok:
                return "Push aprovado e publicado."
            return f"Push aprovado, mas falhou: {result.push.reason}."
        if result.run is not None:
            return f"Plano aprovado. Execução no Orca: {result.run.state}."
        return "Plano aprovado."

    # ---- comandos

    async def _on_command(self, session: AsyncSession, user: User, chat_id: int, text: str) -> None:
        name = text.split()[0][1:].split("@")[0].lower()
        handlers: dict[str, Callable[[AsyncSession, User], Awaitable[str]]] = {
            "checkin": self._cmd_checkin,
            "agenda": self._cmd_agenda,
            "clima": self._cmd_clima,
            "execucoes": self._cmd_runs,
            "bomdia": self._cmd_bomdia,
        }
        handler = handlers.get(name)
        if handler is None:
            await self._safe_send(chat_id, HELP_TEXT)
            return
        await self._typing(chat_id)
        try:
            reply = await handler(session, user)
        except Exception as exc:  # noqa: BLE001 - comando com falha vira aviso, não derruba o bot
            logger.warning("telegram_command_failed", extra={"command": name, K_ERROR: type(exc).__name__})
            reply = "Não consegui executar esse comando agora."
        await self._safe_send(chat_id, reply)

    @staticmethod
    async def _cmd_checkin(session: AsyncSession, user: User) -> str:
        return (await aurora_chat.checkin(session, user))["text"]

    @staticmethod
    async def _cmd_agenda(session: AsyncSession, user: User) -> str:
        ctx = aurora_tools.ToolContext(session=session, actor_id=user.id, channel=CHANNEL)
        return format_agenda(await aurora_tools.REGISTRY["agenda"].handler(ctx, {}))

    @staticmethod
    async def _cmd_clima(session: AsyncSession, _user: User) -> str:
        return format_weather(await weather_sync.build_response(session))

    @staticmethod
    async def _cmd_runs(session: AsyncSession, user: User) -> str:
        query = (
            select(OrcaRun, Project.name)
            .join(AuroraPlan, AuroraPlan.id == OrcaRun.plan_id)
            .outerjoin(Project, Project.id == OrcaRun.project_id)
            .where(AuroraPlan.requester_user_id == user.id)
            .order_by(OrcaRun.created_at.desc())
            .limit(5)
        )
        return format_runs([(run, name) for run, name in (await session.execute(query)).all()])

    @staticmethod
    async def _cmd_bomdia(_session: AsyncSession, _user: User) -> str:
        return _plain_from_markdown(morning_briefing.render_markdown(await morning_briefing.generate()))

    # ---- alertas

    async def forward_alerts(self, now: datetime | None = None) -> int:
        """Envia os alertas novos (importante/urgente) aos chats da allowlist. Devolve quantos saíram."""
        moment = now or datetime.now(timezone.utc)
        alerts = await aurora_alert_feed.read_alerts()
        cursor = _parse_cursor(await _get_state(K_ALERT_CURSOR))
        if cursor is None:
            # Primeira execução: parte do fim do arquivo, sem despejar histórico.
            start = _advance((moment - timedelta(seconds=1), set()), alerts)
            await _set_state(K_ALERT_CURSOR, _cursor_json(*start))
            return 0
        fresh = sorted((a for a in alerts if _is_after(a, *cursor)), key=lambda a: a.at)
        if not fresh:
            return 0
        sent = 0
        for alert in fresh:
            if should_forward(alert, moment):
                sent += await self._broadcast(format_alert(alert))
        await _set_state(K_ALERT_CURSOR, _cursor_json(*_advance(cursor, fresh)))
        return sent

    async def _broadcast(self, text: str) -> int:
        delivered = 0
        for chat_id in sorted(get_settings().telegram_allowed_chats):
            try:
                await self._send(chat_id, text)
                delivered += 1
            except TelegramError as exc:
                logger.warning("telegram_alert_send_failed", extra={K_ERROR: str(exc)})
        return delivered


# ------------------------------------------------------------------ worker


class TelegramDispatcher:
    """Dois laços: long polling de updates e envio de alertas. Sem token, nada é iniciado."""

    def __init__(self) -> None:
        self._tasks: list[asyncio.Task] = []
        self._stop = asyncio.Event()
        self._http: httpx.AsyncClient | None = None
        self.bot: TelegramBot | None = None
        self._logged_disabled = False

    async def start(self) -> None:
        settings = get_settings()
        token = settings.telegram_bot_token.get_secret_value().strip()
        if not token:
            if not self._logged_disabled:
                self._logged_disabled = True
                logger.info("telegram_bot_disabled", extra={K_REASON: "TELEGRAM_BOT_TOKEN vazio"})
            return
        if self.is_alive():
            return
        self._stop.clear()
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))
        self.bot = TelegramBot(TelegramClient(token, self._http))
        self._tasks = [asyncio.create_task(self._poll_loop(), name="telegram-poll")]
        if settings.telegram_alerts_enabled:
            self._tasks.append(asyncio.create_task(self._alerts_loop(), name="telegram-alerts"))
        logger.info("telegram_bot_started", extra={"allowed_chats": len(settings.telegram_allowed_chats)})

    def is_alive(self) -> bool:
        return any(not task.done() for task in self._tasks)

    async def stop(self) -> None:
        self._stop.set()
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    async def _sleep(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)

    async def _poll_loop(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            try:
                await self.bot.poll_once()
                backoff = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - rede/Telegram fora do ar: tenta de novo com espera
                error = str(exc) if isinstance(exc, TelegramError) else type(exc).__name__
                logger.warning("telegram_poll_failed", extra={K_ERROR: error})
                await self._sleep(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_S)

    async def _alerts_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self.bot.forward_alerts()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("telegram_alerts_failed", extra={K_ERROR: type(exc).__name__})
            await self._sleep(get_settings().telegram_alerts_poll_seconds)


dispatcher = TelegramDispatcher()
