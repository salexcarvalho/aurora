"""Estúdio de Prompt (ADR 0027), v3: texto parcial do consolidador (Opus) pelo SSE, só em memória.

Durante a consolidação o `claude_cli` entrega o texto do modelo (um JSON `{"prompt": "...", ...}`) aos poucos. Este
módulo extrai só o valor de `prompt` (a parte que o usuário lê), mascara segredos, limita a taxa e o guarda num buffer
POR SESSÃO, em memória do processo. O SSE (`GET /sessions/{id}/events`) lê o buffer e envia `studio.partial_text` SEM
`id` (não entra em `Last-Event-ID`, não é reenviado no replay).

Garantias de privacidade (AC12): o parcial NUNCA vai ao banco, a `aurora_session_events`, ao `AuditLog`, a log ou a
`llm_usage`; some quando a chamada termina (sucesso, falha ou cancelamento). O texto oficial continua sendo o final,
persistido em `aurora_studio_rounds` por `studio_squad._complete`.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass

from app.config import get_settings
from app.schemas.aurora_studio import PROMPT_MAX_CHARS
from app.services import injection_guard

PARTIAL_EVENT = "studio.partial_text"
# Throttle: no máximo um parcial a cada 250 ms, salvo rajada (muito texto de uma vez passa na hora).
MIN_INTERVAL_SECONDS = 0.25
BURST_CHARS = 400
_FENCE = "```"
_WHITESPACE = " \t\r\n"
_VALUE_TOKENS = ("{", '"prompt"', ":", '"')


@dataclass(frozen=True)
class LivePartial:
    round_id: str
    seq: int
    text: str


_live: dict[str, LivePartial] = {}


# --------------------------------------------------------------------------- extração do campo `prompt`


def _skip_space(text: str, index: int) -> int:
    while index < len(text) and text[index] in _WHITESPACE:
        index += 1
    return index


def _value_start(raw: str) -> int | None:
    """Índice logo depois da aspa que abre o valor de `"prompt"` (1ª chave do objeto); `None` se ainda não chegou."""
    index = _skip_space(raw, 0)
    if raw.startswith(_FENCE, index):  # cerca ```json ... ```
        newline = raw.find("\n", index)
        if newline < 0:
            return None
        index = newline + 1
    for token in _VALUE_TOKENS:
        index = _skip_space(raw, index)
        if not raw.startswith(token, index):
            return None
        index += len(token)
    return index


def _escape_width(text: str, index: int) -> int:
    """Tamanho da sequência de escape em `text[index] == "\\"`; 0 se ela ainda está incompleta (fim do texto)."""
    if index + 1 >= len(text):
        return 0
    if text[index + 1] != "u":
        return 2
    return 6 if len(text) >= index + 6 else 0


def _string_end(text: str, start: int) -> int:
    """Fim do trecho bem formado do valor: a aspa de fechamento ou o ponto antes de um escape incompleto."""
    index = start
    while index < len(text):
        char = text[index]
        if char == '"':
            return index
        if char != "\\":
            index += 1
            continue
        width = _escape_width(text, index)
        if width == 0:
            return index
        index += width
    return index


def extract_prompt_text(raw: str) -> str | None:
    """Texto decodificado de `"prompt"` no JSON parcial `raw`; `None` se o campo ainda não começou ou não decodifica."""
    start = _value_start(raw)
    if start is None:
        return None
    end = _string_end(raw, start)
    try:
        decoded = json.loads(f'"{raw[start:end]}"', strict=False)
    except ValueError:
        return None
    # Par substituto cortado ao meio (emoji): descarta o que não codifica em UTF-8.
    return str(decoded).encode("utf-8", errors="ignore").decode("utf-8")


# --------------------------------------------------------------------------- buffer ao vivo


def snapshot(session_id: str) -> LivePartial | None:
    return _live.get(session_id)


def clear(session_id: str, round_id: str | None = None) -> None:
    """Apaga o parcial da sessão (e, se `round_id` vier, só se for dessa rodada)."""
    current = _live.get(session_id)
    if current is not None and (round_id is None or current.round_id == round_id):
        _live.pop(session_id, None)


class PartialPublisher:
    """Recebe o JSON acumulado do Opus e publica o texto de `prompt` com taxa limitada (uma instância por chamada)."""

    def __init__(
        self,
        session_id: str,
        round_id: str,
        *,
        clock: Callable[[], float] = time.monotonic,
        min_interval: float = MIN_INTERVAL_SECONDS,
        burst_chars: int = BURST_CHARS,
    ) -> None:
        self._session_id = session_id
        self._round_id = round_id
        self._clock = clock
        self._min_interval = min_interval
        self._burst_chars = burst_chars
        self._last_at: float | None = None
        self._last_raw = 0
        self._last_text_len = -1
        self._seq = 0

    def _throttled(self, raw: str) -> bool:
        if self._last_at is None:
            return False
        recent = self._clock() - self._last_at < self._min_interval
        return recent and len(raw) - self._last_raw < self._burst_chars

    def feed(self, raw: str) -> None:
        """Chamado a cada delta com o texto bruto acumulado; publica só quando o throttle permite e há texto novo.

        Texto vazio é o sinal de "recomeço" (queda para a chamada sem stream): apaga o parcial anterior.
        """
        if not raw:
            self._reset()
            return
        if self._throttled(raw):
            return
        text = extract_prompt_text(raw)
        if text is None or len(text) == self._last_text_len:
            return
        self._last_at = self._clock()
        self._last_raw = len(raw)
        self._last_text_len = len(text)
        self._seq += 1
        safe = injection_guard.redact_secrets(text)[:PROMPT_MAX_CHARS]
        _live[self._session_id] = LivePartial(self._round_id, self._seq, safe)

    def _reset(self) -> None:
        clear(self._session_id, self._round_id)
        self._last_at = None
        self._last_raw = 0
        self._last_text_len = -1

    def close(self) -> None:
        clear(self._session_id, self._round_id)


def open_publisher(session_id: str, round_id: str) -> PartialPublisher | None:
    """Publicador da rodada, ou `None` com o streaming desligado (`STUDIO_STREAM_PARTIAL_ENABLED=false`)."""
    if not get_settings().studio_stream_partial_enabled:
        return None
    return PartialPublisher(session_id, round_id)
