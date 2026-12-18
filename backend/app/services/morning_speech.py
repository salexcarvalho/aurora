"""Texto falado (pt-BR) do Bom dia: determinístico, curto (cerca de 60 s de TTS) e sem LLM.

Ordem: saudação (pela hora real) > clima > reuniões e gravação > Azure DevOps > negócio (no máximo 2 números)
> deploy/CI com falha > sugestão de projeto.
Se passar do limite, descarta do fim para o começo, mantendo sempre a saudação. Dados externos
(títulos do Azure, nomes de reunião) são encurtados e sem quebras de linha.
"""

from __future__ import annotations

import re
from typing import Any

from app.services import metrics_sources

MAX_CHARS = 900  # ~150 palavras: cabe em ~60 s de fala
TITLE_MAX = 60
TOP_AZURE = 3
TOP_MISSING = 3
SPACES_RE = re.compile(r"\s+")
PERIOD_RE = re.compile(r"^(\d{1,2})h-(\d{1,2})h$")
TOP_BUSINESS = 2
TOP_CI = 2
SALES_KEY = "vendas_valor"
CI_WORDS = {"deploy": "o deploy", "ci": "o CI"}


def greeting_for_hour(hour: int) -> str:
    if hour < 12:
        return "Bom dia"
    return "Boa tarde" if hour < 18 else "Boa noite"


def _short(text: str) -> str:
    clean = SPACES_RE.sub(" ", text).strip()
    return clean if len(clean) <= TITLE_MAX else clean[: TITLE_MAX - 1].rstrip() + "…"


def _join(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " e " + names[-1]


def _deg(value: float) -> str:
    return f"{round(value)} graus"


def _period_words(period: str) -> str:
    match = PERIOD_RE.match(period)
    return f"das {match.group(1)} às {match.group(2)} horas" if match else period


def _plural(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


def weather_line(weather: dict[str, Any], tomorrow: bool) -> str | None:
    if not weather.get("available"):
        return None
    parts = []
    low, high, now = weather.get("temp_min"), weather.get("temp_max"), weather.get("temp_now")
    if tomorrow and low is not None and high is not None:
        parts.append(f"Amanhã deve ficar entre {_deg(low)} e {_deg(high)}.")
    elif now is not None:
        range_text = (
            f", com mínima de {_deg(low)} e máxima de {_deg(high)}" if low is not None and high is not None else ""
        )
        parts.append(f"Agora estão {_deg(now)}{range_text}.")
    rain = weather.get("rain") or {}
    if rain.get("periods"):
        parts.append(f"Chuva prevista {_join([_period_words(p) for p in rain['periods']])}.")
    elif rain.get("will_rain"):
        parts.append("Há chance de chuva ao longo do dia.")
    alerts = weather.get("alerts") or []
    if alerts:
        parts.append(f"Atenção: alerta {alerts[0]['level']} de {_short(alerts[0]['event'])}.")
    return " ".join(parts) or None


def meetings_line(meetings: dict[str, Any], tomorrow: bool, afternoon: bool) -> str | None:
    if "total" not in meetings:
        return None
    total = meetings["total"]
    when = "amanhã" if tomorrow else "hoje"
    if total == 0:
        return f"Sem reuniões {when}."
    suffix = "restantes hoje" if afternoon else when
    text = f"Você tem {_plural(total, 'reunião', 'reuniões')} {suffix}."
    missing = [_short(m["title"]) for m in meetings.get("missing_recording") or []]
    if meetings.get("available") and missing:
        shown, extra = missing[:TOP_MISSING], len(missing) - TOP_MISSING
        names = _join(shown) + (f" e mais {extra}" if extra > 0 else "")
        verb = "não está configurada" if len(missing) == 1 else "não estão configuradas"
        text += f" Atenção: {names} {verb} para gravar."
    return text


def azure_line(azure: dict[str, Any]) -> str | None:
    if not azure.get("available") or not azure.get("configured"):
        return None
    if azure.get("error"):
        return "Não consegui consultar o Azure DevOps."
    count = azure.get("count", 0)
    if count == 0:
        return "Nenhuma atividade pendente na sprint do Azure."
    top = [_short(i["title"]) for i in (azure.get("items") or [])[:TOP_AZURE]]
    return f"No Azure você tem {_plural(count, 'atividade', 'atividades')} na sprint: {_join(top)}."


def format_brl(value: float) -> str:
    """Reais no padrão pt-BR: `R$ 1.234,56` (milhar com ponto, centavos com vírgula)."""
    text = f"{abs(value):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{'-' if value < 0 else ''}R$ {text}"


def _metric_text(metric: dict[str, Any]) -> str:
    value = metric["value"]
    shown = format_brl(value) if metric["unit"] == "BRL" else str(value).replace(".", ",")
    return f"{metric['label']}: {shown}"


def _rank(metric: dict[str, Any]) -> tuple[float, float, str]:
    return (-abs(metric.get("delta_pct") or 0), -metric["value"], metric["key"])


def pick_business(business: dict[str, Any], limit: int = TOP_BUSINESS) -> list[tuple[str, dict[str, Any]]]:
    """Até `limit` métricas (fonte, métrica) para a fala: vendas > 0 primeiro, depois a maior |delta_pct|.

    Fontes com erro, velhas (`stale`) ou sem métricas ficam de fora.
    """
    candidates = [
        (s["name"], m)
        for s in business.get("sources") or []
        if metrics_sources.usable(s)
        for m in s["metrics"]
        if m["value"] or m.get("delta_pct")
    ]
    sales = sorted((c for c in candidates if c[1]["key"] == SALES_KEY and c[1]["value"] > 0), key=lambda c: _rank(c[1]))
    chosen = sales[:1]
    rest = sorted((c for c in candidates if c not in chosen), key=lambda c: _rank(c[1]))
    return (chosen + rest)[:limit]


def business_line(business: dict[str, Any]) -> str | None:
    if not business.get("available"):
        return None
    by_source: dict[str, list[str]] = {}
    for source, metric in pick_business(business):
        by_source.setdefault(source, []).append(_metric_text(metric))
    if not by_source:
        return None
    return " ".join(f"Ontem, {_short(name)}: {_join(items)}." for name, items in by_source.items())


def ci_line(projects: dict[str, Any]) -> str | None:
    """Aviso de deploy/CI com falhas seguidas (GitHub Actions) nos projetos do top."""
    if not projects.get("available"):
        return None
    sentences = [
        f"{CI_WORDS.get(alert['kind'], 'o CI')} do {_short(project['name'])} falhou nas "
        f"{alert['failures']} últimas execuções"
        for project in projects.get("top") or []
        for alert in project.get("ci_alerts") or []
    ][:TOP_CI]
    return " ".join(f"Atenção: {sentence}." for sentence in sentences) or None


def project_line(projects: dict[str, Any]) -> str | None:
    top = projects.get("top") or []
    if not projects.get("available") or not top:
        return None
    first = top[0]
    return f"Sobre {_short(first['name'])}: {first['suggestion']}"


def build_speech(
    *, greeting: str, name: str | None, sections: dict[str, dict[str, Any]], tomorrow: bool, afternoon: bool
) -> str:
    """Texto final falado; `name` é o nome de exibição do usuário (nunca fixo em código)."""
    head = f"{greeting}, {name}." if name else f"{greeting}."
    parts = [
        weather_line(sections.get("weather", {}), tomorrow),
        meetings_line(sections.get("meetings", {}), tomorrow, afternoon),
        azure_line(sections.get("azure_devops", {})),
        business_line(sections.get("business", {})),
        ci_line(sections.get("projects", {})),
        project_line(sections.get("projects", {})),
    ]
    text = head
    for part in parts:
        if part and len(text) + 1 + len(part) <= MAX_CHARS:
            text = f"{text} {part}"
    return text
