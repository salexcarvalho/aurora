"""Seção de clima do Bom dia: temperaturas, chuva por faixa horária e alertas do dia-alvo.

Lê o snapshot do Open-Meteo mantido por `weather_sync` (sem rede, salvo para refazer a previsão quando a
cidade efetiva mudou) e os alertas persistidos. O dia-alvo é hoje (manhã/tarde) ou amanhã (noite); à tarde
só contam as horas que ainda não passaram. A cidade vem de `weather_location` (usuário > ambiente).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import weather_location, weather_sync

TZ = ZoneInfo("America/Sao_Paulo")
K_PROB = "precipitation_probability"
K_TEMP = "temperature_c"
K_DESC = "description"
RAIN_PROB_MIN = 50  # % de probabilidade horária para contar a hora como chuvosa
RAIN_MM_MIN = 0.5  # ou precipitação prevista na hora (mm)
LEVEL_YELLOW = "amarelo"
LEVEL_ORANGE = "laranja"
LEVEL_RED = "vermelho"
LEVEL_BY_COLOR = {"yellow": LEVEL_YELLOW, "orange": LEVEL_ORANGE, "red": LEVEL_RED}
LEVEL_RANK = {LEVEL_YELLOW: 1, LEVEL_ORANGE: 2, LEVEL_RED: 3}


def _hour_of(item: dict[str, Any]) -> tuple[date, int] | None:
    raw = item.get("time")
    if not raw:
        return None
    moment = datetime.fromisoformat(raw).astimezone(TZ)
    return moment.date(), moment.hour


def _is_rainy(item: dict[str, Any]) -> bool:
    prob = item.get(K_PROB)
    mm = item.get("precipitation_mm")
    return (prob is not None and prob >= RAIN_PROB_MIN) or (mm is not None and mm >= RAIN_MM_MIN)


def day_hours(hourly: list[dict[str, Any]], day: date, from_hour: int = 0) -> list[tuple[int, dict[str, Any]]]:
    """(hora, item) do dia `day` a partir de `from_hour`, em ordem."""
    rows = []
    for item in hourly:
        key = _hour_of(item)
        if key is not None and key[0] == day and key[1] >= from_hour:
            rows.append((key[1], item))
    return sorted(rows, key=lambda row: row[0])


def rain_periods(hours: list[tuple[int, dict[str, Any]]]) -> list[str]:
    """Faixas contíguas de horas chuvosas: [(14, 15, 16)] -> "14h-17h" (fim exclusivo)."""
    periods: list[str] = []
    start: int | None = None
    last = -1
    for hour, item in hours:
        if not _is_rainy(item):
            continue
        if start is not None and hour == last + 1:
            last = hour
            continue
        if start is not None:
            periods.append(f"{start}h-{last + 1}h")
        start, last = hour, hour
    if start is not None:
        periods.append(f"{start}h-{last + 1}h")
    return periods


def rain_block(hourly: list[dict[str, Any]], day: date, daily: dict[str, Any] | None, from_hour: int) -> dict[str, Any]:
    hours = day_hours(hourly, day, from_hour)
    periods = rain_periods(hours)
    probs = [h[K_PROB] for _, h in hours if h.get(K_PROB) is not None]
    if probs:
        prob_max = max(probs)
        will_rain = bool(periods)
    else:  # sem previsão horária: usa o máximo diário
        prob_max = (daily or {}).get("precipitation_probability_max")
        will_rain = prob_max is not None and prob_max >= RAIN_PROB_MIN
    return {"will_rain": will_rain, "prob_max": prob_max, "periods": periods}


def _overlaps(alert: dict[str, Any], day: date) -> bool:
    start_day = datetime.combine(day, datetime.min.time(), tzinfo=TZ)
    end_day = start_day + timedelta(days=1)
    starts = datetime.fromisoformat(alert["starts_at"]) if alert.get("starts_at") else None
    ends = datetime.fromisoformat(alert["ends_at"]) if alert.get("ends_at") else None
    return (starts is None or starts < end_day) and (ends is None or ends > start_day)


def alerts_for(alerts: list[dict[str, Any]], day: date) -> list[dict[str, Any]]:
    """Alertas amarelo/laranja/vermelho que cobrem o dia-alvo, do mais grave ao menos grave."""
    out = []
    for alert in alerts:
        level = LEVEL_BY_COLOR.get(alert.get("color") or "")
        if level is None or not _overlaps(alert, day):
            continue
        out.append(
            {
                "level": level,
                "event": alert["event"],
                "start": alert.get("starts_at"),
                "end": alert.get("ends_at"),
                "color": alert["color"],
                "severity": alert.get("severity"),
            }
        )
    return sorted(out, key=lambda a: -LEVEL_RANK[a["level"]])


async def build(session: AsyncSession, now: datetime, day: date, *, today: bool, afternoon: bool) -> dict[str, Any]:
    """Seção `weather`. `today=False` = previsão de amanhã (sem temperatura atual)."""
    settings, location = await weather_location.effective_settings(session)
    if not weather_sync.snapshot_matches(settings):
        await weather_sync.refresh_forecast(settings, now)
    data = await weather_sync.build_response(session, now, settings)
    snapshot = weather_sync.get_snapshot() or {}
    current = data["current"] if today else None
    daily = next((d for d in data["daily"] if d["date"] == day.isoformat()), None)
    alerts = alerts_for(data["alerts"], day)
    if current is None and daily is None and not alerts:
        return {"available": False}
    local = now.astimezone(TZ)
    rain = rain_block(snapshot.get("hourly") or [], day, daily, local.hour if afternoon else 0)
    return {
        "location": data["location"]["name"],
        "city": location.as_dict(),
        "target_date": day.isoformat(),
        "temp_now": current[K_TEMP] if current else None,
        "temp_min": daily["t_min"] if daily else None,
        "temp_max": daily["t_max"] if daily else None,
        "rain": rain,
        "alerts": alerts,
        "has_yellow_alert": any(a["level"] == LEVEL_YELLOW for a in alerts),
        "max_alert_level": alerts[0]["level"] if alerts else None,
        # Chaves da versão anterior do contrato (mantidas para o cockpit atual).
        "current": {K_TEMP: current[K_TEMP], K_DESC: current[K_DESC]} if current else None,
        "today": {k: daily[k] for k in ("t_min", "t_max", "precipitation_probability_max", K_DESC)} if daily else None,
    }
