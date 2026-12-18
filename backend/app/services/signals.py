"""Aurora F · sinais externos (contrato `storage/signals/*.jsonl`).

Produtores externos (Hermes, Iara, scripts) gravam uma linha JSON por sinal em
`storage/signals/<source>.jsonl`. Este módulo é o lado do backend: valida, lê de forma
tolerante e grava com `flock`. O contrato completo está em `docs/aurora/sinais.md`.

Linha: ``{at, source, kind, severity, title, body, dedupe_key, data}``

  * `severity` ∈ info|warning|critical (no `alerts.jsonl` viram info|importante|urgente);
  * linhas inválidas (JSON quebrado, campos obrigatórios ausentes, severidade desconhecida)
    são puladas e só a contagem é devolvida, nunca o conteúdo;
  * `source=outlook` nunca carrega corpo de e-mail: `data` passa por allowlist e `body`
    é descartado se parecer HTML ou truncado em `OUTLOOK_BODY_MAX`.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from app.config import get_settings

logger = logging.getLogger(__name__)

SEVERITIES = ("info", "warning", "critical")
SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}
ALERT_LEVEL_BY_SEVERITY = {"info": "info", "warning": "importante", "critical": "urgente"}
SOURCE_OUTLOOK = "outlook"
MAX_LINES_PER_FILE = 5000
ROTATE_BYTES = 5 * 1024 * 1024
TITLE_MAX = 200
BODY_MAX = 1000
OUTLOOK_BODY_MAX = 300
FIELD_MAX = 120
DATA_MAX_BYTES = 4096
# Para `source=outlook`: só estas chaves de `data` sobrevivem (remetente, assunto, motivo, link).
OUTLOOK_DATA_ALLOWLIST = frozenset(
    {"from", "sender", "remetente", "subject", "assunto", "reason", "motivo", "url", "action_url", "importance"}
)
HTML_MARKERS = ("<html", "<body", "<div", "<p>", "<br", "<table", "<span", "</")
_TZ = ZoneInfo("America/Sao_Paulo")
_STATE_NAMES = frozenset({".heartbeat-state.json"})


@dataclass(frozen=True)
class Signal:
    at: datetime
    source: str
    kind: str
    severity: str
    title: str
    body: str
    dedupe_key: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {
            "at": self.at.isoformat(timespec="seconds"),
            "source": self.source,
            "kind": self.kind,
            "severity": self.severity,
            "title": self.title,
            "body": self.body,
            "dedupe_key": self.dedupe_key,
            "data": self.data,
        }


@dataclass
class ReadResult:
    signals: list[Signal]
    skipped: int = 0


class SignalError(ValueError):
    """Sinal inválido na gravação (a leitura nunca levanta: só conta e pula)."""


def signals_dir() -> Path:
    return get_settings().signals_path


def to_aware(value: datetime) -> datetime:
    """Sem offset = horário de Brasília (como o resto da Aurora)."""
    return value if value.tzinfo else value.replace(tzinfo=_TZ)


def _text(value: Any, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _looks_like_html(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in HTML_MARKERS)


def _clean_body(source: str, raw: Any) -> str:
    body = _text(raw, BODY_MAX)
    if source != SOURCE_OUTLOOK:
        return body
    if _looks_like_html(body):
        return ""
    return body[:OUTLOOK_BODY_MAX]


def _clean_data(source: str, raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    data = {str(k): v for k, v in raw.items()}
    if source == SOURCE_OUTLOOK:
        data = {k: v for k, v in data.items() if k.lower() in OUTLOOK_DATA_ALLOWLIST}
        data = {k: (v[: FIELD_MAX * 2] if isinstance(v, str) else v) for k, v in data.items()}
    try:
        size = len(json.dumps(data, ensure_ascii=False))
    except (TypeError, ValueError):
        return {"truncated": True}
    return data if size <= DATA_MAX_BYTES else {"truncated": True}


def derive_dedupe_key(source: str, kind: str, title: str, at: datetime) -> str:
    raw = f"{source}|{kind}|{title}|{at.isoformat()}"
    return "auto:" + hashlib.sha1(raw.encode(), usedforsecurity=False).hexdigest()[:16]


def normalize(raw: Any) -> Signal:
    """Valida e saneia um sinal bruto. Levanta `SignalError` com o motivo (sem eco do conteúdo)."""
    if not isinstance(raw, dict):
        raise SignalError("linha não é um objeto JSON")
    source = _text(raw.get("source"), FIELD_MAX).lower()
    kind = _text(raw.get("kind"), FIELD_MAX)
    title = _text(raw.get("title"), TITLE_MAX)
    if not (source and kind and title):
        raise SignalError("source, kind e title são obrigatórios")
    if not all(ch.isalnum() or ch in "-_." for ch in source):
        raise SignalError("source inválido (use letras, números, '-', '_' e '.')")
    severity = raw.get("severity")
    if severity not in SEVERITIES:
        raise SignalError("severity deve ser info, warning ou critical")
    at_raw = raw.get("at")
    if not isinstance(at_raw, str):
        raise SignalError("at ausente")
    try:
        at = to_aware(datetime.fromisoformat(at_raw))
    except ValueError as exc:
        raise SignalError("at não é ISO8601") from exc
    key = _text(raw.get("dedupe_key"), FIELD_MAX) or derive_dedupe_key(source, kind, title, at)
    return Signal(
        at=at,
        source=source,
        kind=kind,
        severity=severity,
        title=title,
        body=_clean_body(source, raw.get("body")),
        dedupe_key=key,
        data=_clean_data(source, raw.get("data")),
    )


def parse_line(line: str) -> Signal | None:
    """Uma linha do JSONL -> `Signal`, ou None se inválida (nunca levanta)."""
    try:
        return normalize(json.loads(line))
    except (SignalError, ValueError, TypeError, RecursionError):
        return None


def _read_file(path: Path) -> tuple[list[Signal], int]:
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            lines = deque((ln for ln in handle if ln.strip()), maxlen=MAX_LINES_PER_FILE)
    except OSError:
        return [], 0
    signals: list[Signal] = []
    skipped = 0
    for line in lines:
        signal = parse_line(line)
        if signal is None:
            skipped += 1
        else:
            signals.append(signal)
    return signals, skipped


def read_signals(directory: Path | None = None, since: datetime | None = None) -> ReadResult:
    """Lê todos os `*.jsonl` do diretório; mais recentes primeiro. Nunca levanta."""
    base = directory or signals_dir()
    try:
        files = sorted(p for p in base.glob("*.jsonl") if p.is_file() and p.name not in _STATE_NAMES)
    except OSError:
        return ReadResult([])
    cutoff = to_aware(since) if since else None
    result = ReadResult([])
    for path in files:
        signals, skipped = _read_file(path)
        result.skipped += skipped
        result.signals.extend(s for s in signals if cutoff is None or s.at >= cutoff)
    result.signals.sort(key=lambda s: s.at, reverse=True)
    if result.skipped:
        logger.warning("signals_lines_skipped", extra={"count": result.skipped})
    return result


def _rotate_if_needed(path: Path) -> None:
    try:
        if path.stat().st_size < ROTATE_BYTES:
            return
    except OSError:
        return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    path.replace(path.with_name(f"{path.stem}.{stamp}.jsonl.old"))


def append_signal(raw: dict[str, Any] | Signal, directory: Path | None = None) -> Signal:
    """Valida e grava `<dir>/<source>.jsonl` com `flock` exclusivo. Levanta `SignalError`/`OSError`."""
    signal = raw if isinstance(raw, Signal) else normalize(raw)
    base = directory or signals_dir()
    base.mkdir(parents=True, exist_ok=True)
    target = base / f"{signal.source}.jsonl"
    line = json.dumps(signal.to_json(), ensure_ascii=False) + "\n"
    fd = os.open(base / f"{signal.source}.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            _rotate_if_needed(target)
            with target.open("a", encoding="utf-8") as handle:
                handle.write(line)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
    return signal
