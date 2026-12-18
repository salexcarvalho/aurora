"""Checagem real das 3 fontes do L3 (clima e alertas). Não grava no banco.

Uso (dentro de backend/):  python scripts/check_weather_sources.py
Chama Open-Meteo, INMET e IDAP de verdade, roda os mesmos parsers do worker e
imprime os totais. Sai com código 1 se alguma fonte falhar.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.services import weather_alerts, weather_sync  # noqa: E402


async def main() -> int:
    settings = get_settings()
    failures = 0
    async with httpx.AsyncClient(timeout=weather_sync.HTTP_TIMEOUT, follow_redirects=False) as client:
        try:
            parsed = weather_sync.parse_open_meteo(await weather_sync.fetch_open_meteo(client, settings))
            current = parsed["current"] or {}
            print(f"Open-Meteo: temperatura atual = {current.get('temperature_c')} C ({current.get('description')})")
            print(f"Open-Meteo: {len(parsed['hourly'])} horas, {len(parsed['daily'])} dias")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"Open-Meteo: FALHOU ({exc.__class__.__name__}: {exc})")

        try:
            payload = await weather_sync.fetch_inmet(client)
            total = sum(len(payload.get(key) or []) for key in ("hoje", "futuro"))
            mine = weather_alerts.parse_inmet(payload, settings)
            print(f"INMET: {total} avisos ativos no Brasil; {len(mine)} do municipio ({settings.weather_city_name})")
            for alert in mine:
                print(f"  - {alert.external_id} {alert.event} [{alert.color}] ate {alert.ends_at}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"INMET: FALHOU ({exc.__class__.__name__}: {exc})")

        fd, path = tempfile.mkstemp(prefix="idap-check-", suffix=".xml")
        os.close(fd)
        try:
            size = await weather_sync.download_idap(client, path)
            entries, mine = await asyncio.to_thread(weather_alerts.parse_idap_file, path, settings)
            print(f"IDAP: {entries} entries ({size / 1_000_000:.1f} MB); {len(mine)} do municipio")
            for alert in mine:
                print(f"  - {alert.external_id} {alert.event} [{alert.color}] ate {alert.ends_at}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"IDAP: FALHOU ({exc.__class__.__name__}: {exc})")
        finally:
            Path(path).unlink(missing_ok=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
