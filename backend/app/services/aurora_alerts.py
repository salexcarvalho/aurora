"""Hook de alertas da Aurora.

O backend roda em container e não alcança o desktop do usuário. O contrato com
o host é um arquivo JSONL (`storage/alerts/alerts.jsonl`, montado no compose)
no mesmo formato que `~/.hermes/profiles/salex/scripts/aurora_alert.sh` grava:

    {"at": "...-03:00", "level": "info|importante|urgente", "title": "...", "body": "..."}

O cockpit/host consome esse arquivo depois. Quando o backend roda direto no
host e `AURORA_ALERT_SCRIPT` aponta para um executável, o script é chamado no
lugar (ele próprio notifica, toca o som e grava a mesma linha JSONL).
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import get_settings

logger = logging.getLogger(__name__)

LEVELS = ("info", "importante", "urgente")
ALERTS_FILENAME = "alerts.jsonl"
_TZ = ZoneInfo("America/Sao_Paulo")


def alerts_file() -> Path:
    return get_settings().alerts_path / ALERTS_FILENAME


def _script() -> str | None:
    configured = get_settings().aurora_alert_script.strip()
    if configured and os.path.isfile(configured) and os.access(configured, os.X_OK):
        return configured
    return None


def emit(level: str, title: str, body: str) -> dict:
    """Registra um alerta. Nunca levanta: alerta não pode derrubar a chamada."""
    level = level if level in LEVELS else "importante"
    entry = {
        "at": datetime.now(_TZ).isoformat(timespec="seconds"),
        "level": level,
        "title": title[:200],
        "body": body[:1000],
        "source": "aurora-backend",
    }
    script = _script()
    try:
        if script:
            # Lista de argumentos, sem shell. O script grava o JSONL sozinho.
            subprocess.Popen(  # noqa: S603 - executável configurado pelo dono da máquina
                [script, level, entry["title"], entry["body"]],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return entry
        target = alerts_file()
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as exc:
        logger.warning("aurora_alert_failed", extra={"error": exc.__class__.__name__})
    return entry
