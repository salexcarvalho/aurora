"""Motor determinístico do Analista de Instagram.

Conteúdo importado é tratado exclusivamente como dado. Este módulo não chama
LLM, navegador, ferramentas ou a própria plataforma Instagram.
"""

from __future__ import annotations

import hashlib
import math
import re
import statistics
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from app.models import InstagramResearchPost, InstagramResearchProfile, InstagramResearchWorkspace

ENGINE_VERSION = "1.0"
IMMATURE_AGE = timedelta(hours=48)
LOOKBACK = timedelta(days=7)
MIN_CONFIDENCE_POSTS = 6
OUTLIER_THRESHOLD = 2.0

_CTA = re.compile(
    r"\b(comenta(?:\s+\w+)?|comente|responde\s+aqui|responda\s+aqui|manda\s+(?:no\s+)?direct|"
    r"me\s+chama\s+(?:no\s+)?direct|envia\s+(?:no\s+)?dm|digite\s+\w+)\b",
    re.I,
)
_CONTROVERSY = re.compile(
    r"\b(polemica|ningu[eé]m\s+te\s+conta|pare\s+de|voc[eê]\s+est[aá]\s+errado|"
    r"mito|mentira|fracasso|n[aã]o\s+fa[cç]a|contraintuitivo)\b",
    re.I,
)
_PROMISE = re.compile(
    r"\b(como\s+|aprenda|descubra|guia|passo\s+a\s+passo|em\s+\d+\s+(?:minutos?|passos?)|"
    r"vai\s+te\s+ajudar|melhore|aumente|economize)\b",
    re.I,
)
_STORY = re.compile(
    r"\b(eu\s+|quando\s+eu|minha\s+hist[oó]ria|aconteceu\s+comigo|depois\s+de|"
    r"bastidores|hoje\s+eu)\b",
    re.I,
)
_DATE = re.compile(
    r"\b(?:\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?|\d{4}|janeiro|fevereiro|mar[cç]o|abril|"
    r"maio|junho|julho|agosto|setembro|outubro|novembro|dezembro|hoje|amanh[aã])\b",
    re.I,
)
_NUMBER_START = re.compile(r"^\s*(?:\d+|[①-⑳])\b")
_WORD = re.compile(r"[a-z0-9][a-z0-9+#.-]{2,}")

_STOPWORDS = {
    "ainda",
    "agora",
    "alguma",
    "algumas",
    "algum",
    "alguns",
    "antes",
    "aqui",
    "assim",
    "cada",
    "coisa",
    "como",
    "com",
    "contra",
    "das",
    "depois",
    "desde",
    "dessa",
    "desse",
    "esta",
    "este",
    "fazer",
    "isso",
    "mais",
    "menos",
    "mesmo",
    "muito",
    "nao",
    "nas",
    "nos",
    "nova",
    "novo",
    "onde",
    "para",
    "pela",
    "pelo",
    "porque",
    "por",
    "quando",
    "quem",
    "sem",
    "ser",
    "sobre",
    "tambem",
    "tem",
    "ter",
    "toda",
    "todo",
    "uma",
    "voce",
    "seu",
    "sua",
    "que",
    "dos",
    "comigo",
    "hoje",
}


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.lower())
    return "".join(char for char in normalized if not unicodedata.combining(char))


def source_key(
    *, handle: str, published_at: datetime, format: str, caption: str, link: str | None, external_id: str | None
) -> str:
    stable = external_id or link or "|".join([handle, utc(published_at).isoformat(), format, caption[:200]])
    return hashlib.sha256(stable.encode("utf-8")).hexdigest()


def _metric(post: InstagramResearchPost, signal: str) -> int | None:
    value = getattr(post, signal, None)
    return int(value) if isinstance(value, int) else None


def weighted_engagement(
    post: InstagramResearchPost,
    *,
    win_signals: list[str],
    weights: dict[str, float],
) -> tuple[float | None, list[str], str | None]:
    total = 0.0
    used: list[str] = []
    proxy: str | None = None
    for signal in win_signals:
        value = _metric(post, signal)
        if value is None and signal == "likes" and post.format == "reel" and post.views is not None:
            value = post.views
            proxy = "views_for_hidden_likes"
        if value is None:
            continue
        total += value * float(weights.get(signal, 0.0))
        used.append(signal)
    return (round(total, 4), used, proxy) if used else (None, [], proxy)


def _reach(
    post: InstagramResearchPost,
    profile: InstagramResearchProfile,
    engagement: float | None,
) -> tuple[str, float | None]:
    followers = post.followers_at_post if post.followers_at_post is not None else profile.followers
    if not followers or followers <= 0:
        return "faltante", None
    if post.format == "reel":
        if post.views is None:
            return "faltante", None
        ratio = post.views / followers
        label = "baixo" if ratio < 0.20 else "medio" if ratio < 0.75 else "alto"
        return label, round(ratio, 6)
    if engagement is None:
        return "faltante", None
    ratio = engagement / followers
    label = "baixo" if ratio < 0.01 else "medio" if ratio < 0.03 else "alto"
    return label, round(ratio, 6)


def _comment_badge(post: InstagramResearchPost, threshold: float) -> tuple[float | None, str | None]:
    if post.comments is None or post.likes is None:
        return None, None
    denominator = post.likes + post.comments
    rate = post.comments / denominator if denominator else 0.0
    if rate < threshold:
        return round(rate, 4), None
    return round(rate, 4), "GATE" if _CTA.search(post.caption_excerpt) else "POLÊMICA"


def _hook(caption: str) -> str:
    compact = caption.strip()
    if not compact:
        return "visual"
    if "?" in compact[:200]:
        return "pergunta"
    if _NUMBER_START.search(compact):
        return "numero"
    if _CONTROVERSY.search(compact):
        return "polemica"
    if _PROMISE.search(compact):
        return "promessa"
    if _STORY.search(compact):
        return "historia"
    if _DATE.search(compact):
        return "data"
    return "direto"


def _tokens(caption: str) -> list[str]:
    return [
        token for token in _WORD.findall(normalize_text(caption)) if token not in _STOPWORDS and not token.isdigit()
    ]


def derive_theme_candidates(posts: Iterable[InstagramResearchPost], suspected: list[str]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for theme in suspected:
        key = normalize_text(theme).strip()
        terms = [part for part in _tokens(theme) if part]
        if key and terms and key not in seen:
            candidates.append({"label": theme, "terms": terms, "source": "suspected"})
            seen.add(key)

    token_counts: Counter[str] = Counter()
    bigram_counts: Counter[str] = Counter()
    for post in posts:
        tokens = _tokens(post.caption_excerpt)
        token_counts.update(set(tokens))
        bigram_counts.update(set(" ".join(pair) for pair in zip(tokens, tokens[1:], strict=False)))

    derived: list[tuple[str, int]] = [(phrase, count) for phrase, count in bigram_counts.most_common() if count >= 2]
    derived.extend((token, count) for token, count in token_counts.most_common() if count >= 2)
    if len(derived) < 8:
        derived.extend((token, count) for token, count in token_counts.most_common() if count == 1)

    for phrase, _count in derived:
        key = normalize_text(phrase)
        terms = phrase.split()
        if key in seen or any(set(terms) <= set(item["terms"]) for item in candidates):
            continue
        candidates.append({"label": phrase.title(), "terms": terms, "source": "derived"})
        seen.add(key)
        if len(candidates) >= 8:
            break
    return candidates[:8]


def _theme_for(caption: str, candidates: list[dict[str, Any]]) -> str:
    tokens = set(_tokens(caption))
    if not tokens:
        return "Conteúdo visual"
    scored: list[tuple[int, int, str]] = []
    for candidate in candidates:
        overlap = len(tokens.intersection(candidate["terms"]))
        if overlap:
            scored.append((overlap, len(candidate["terms"]), candidate["label"]))
    return max(scored)[2] if scored else "Outros"


def _select_research_posts(
    profiles: list[InstagramResearchProfile],
    posts: list[InstagramResearchPost],
    as_of: datetime,
) -> list[InstagramResearchPost]:
    selected: list[InstagramResearchPost] = []
    by_profile: dict[str, list[InstagramResearchPost]] = defaultdict(list)
    for post in posts:
        if utc(post.published_at) <= as_of:
            by_profile[post.profile_id].append(post)
    for profile in profiles:
        ordered = sorted(by_profile.get(profile.id, []), key=lambda item: utc(item.published_at), reverse=True)
        recent_week = [post for post in ordered if utc(post.published_at) >= as_of - LOOKBACK]
        chosen = recent_week if len(recent_week) > 12 else ordered[:12]
        selected.extend(chosen)
    return selected


def _round(value: float | None, digits: int = 3) -> float | None:
    return round(value, digits) if value is not None and math.isfinite(value) else None


def analyze(
    *,
    workspace: InstagramResearchWorkspace,
    profiles: list[InstagramResearchProfile],
    posts: list[InstagramResearchPost],
    previous_report: dict[str, Any] | None = None,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    as_of = utc(as_of or datetime.now(timezone.utc))
    active_profiles = [profile for profile in profiles if profile.active]
    profile_by_id = {profile.id: profile for profile in active_profiles}
    selected = _select_research_posts(active_profiles, posts, as_of)
    immature_ids = {post.id for post in selected if as_of - utc(post.published_at) < IMMATURE_AGE}
    mature = [post for post in selected if post.id not in immature_ids]
    themes = derive_theme_candidates(mature, list(workspace.suspected_themes_json or []))
    win_signals = list(workspace.win_signals_json or [])
    weights = dict(workspace.signal_weights_json or {})

    calculations: dict[str, dict[str, Any]] = {}
    median_groups: dict[tuple[str, str], list[float]] = defaultdict(list)
    for post in mature:
        engagement, used, proxy = weighted_engagement(post, win_signals=win_signals, weights=weights)
        calculations[post.id] = {
            "engagement": engagement,
            "used_signals": used,
            "proxy": proxy,
        }
        if engagement is not None:
            median_groups[(post.profile_id, post.format)].append(engagement)
    medians = {group: float(statistics.median(values)) for group, values in median_groups.items()}

    ranked: list[dict[str, Any]] = []
    theme_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    format_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for post in mature:
        profile = profile_by_id.get(post.profile_id)
        if not profile:
            continue
        calc = calculations[post.id]
        median = medians.get((post.profile_id, post.format))
        engagement = calc["engagement"]
        score = engagement / median if engagement is not None and median and median > 0 else None
        reach, reach_ratio = _reach(post, profile, engagement)
        comment_rate, badge = _comment_badge(post, workspace.comment_rate_threshold)
        theme = _theme_for(post.caption_excerpt, themes)
        row = {
            "post_id": post.id,
            "handle": profile.handle,
            "published_at": utc(post.published_at).isoformat(),
            "format": post.format,
            "theme": theme,
            "hook": _hook(post.caption_excerpt),
            "engagement": _round(engagement, 4),
            "median": _round(median, 4),
            "score": _round(score),
            "reach": reach,
            "reach_ratio": _round(reach_ratio, 6),
            "comment_rate": _round(comment_rate, 4),
            "badge": badge,
            "proxy": calc["proxy"],
            "missing_signals": [signal for signal in win_signals if _metric(post, signal) is None],
            "link": post.link,
        }
        ranked.append(row)
        theme_rows[theme].append(row)
        format_rows[post.format].append(row)

    ranked.sort(key=lambda row: row["score"] if row["score"] is not None else -1, reverse=True)
    top_outliers: list[dict[str, Any]] = []
    for row in ranked:
        if row["score"] is None or row["score"] < OUTLIER_THRESHOLD:
            continue
        reasons = [f"{row['score']:.2f}× a mediana do próprio perfil/formato"]
        if row["reach"] in {"medio", "alto"}:
            reasons.append(f"alcance {row['reach']}")
        if row["badge"]:
            reasons.append(row["badge"])
        if row["hook"] not in {"direto", "visual"}:
            reasons.append(f"gancho de {row['hook']}")
        top_outliers.append({**row, "why": "; ".join(reasons)})
        if len(top_outliers) >= 10:
            break

    theme_stats: list[dict[str, Any]] = []
    for theme, rows in theme_rows.items():
        scores = [row["score"] for row in rows if row["score"] is not None]
        if not scores:
            continue
        theme_stats.append(
            {
                "theme": theme,
                "posts": len(rows),
                "median_score": _round(float(statistics.median(scores))),
                "outliers": sum(1 for score in scores if score >= OUTLIER_THRESHOLD),
                "high_reach": sum(1 for row in rows if row["reach"] == "alto"),
            }
        )
    theme_stats.sort(key=lambda item: (item["median_score"], item["outliers"]), reverse=True)
    winning_themes = [item for item in theme_stats if item["median_score"] >= 1.15 or item["outliers"] > 0]
    warm_themes = [item for item in theme_stats if item["median_score"] < 1.0]

    format_stats: list[dict[str, Any]] = []
    for format_name, rows in format_rows.items():
        scored = [row for row in rows if row["score"] is not None]
        opportunities = [
            row for row in scored if row["score"] >= OUTLIER_THRESHOLD and row["reach"] in {"medio", "alto"}
        ]
        rate = len(opportunities) / len(scored) if scored else 0.0
        reach_values = [row["reach_ratio"] for row in rows if row["reach_ratio"] is not None]
        format_stats.append(
            {
                "format": format_name,
                "posts": len(rows),
                "opportunities": len(opportunities),
                "opportunity_rate": _round(rate),
                "median_reach_ratio": _round(float(statistics.median(reach_values)) if reach_values else None, 6),
            }
        )
    format_stats.sort(
        key=lambda item: (item["opportunity_rate"], item["opportunities"], item["posts"]),
        reverse=True,
    )
    format_winner = format_stats[0] if format_stats else None

    hooks = Counter(row["hook"] for row in top_outliers)
    hook_stats = [{"hook": hook, "posts": count} for hook, count in hooks.most_common()]
    funnels = [row for row in ranked if row["badge"] == "GATE"]

    theme_counts = Counter(_theme_for(post.caption_excerpt, themes) for post in mature)
    gaps: list[dict[str, str]] = []
    for candidate in themes:
        count = theme_counts[candidate["label"]]
        stat = next((item for item in theme_stats if item["theme"] == candidate["label"]), None)
        if count == 0 and candidate["source"] == "suspected":
            gaps.append({"theme": candidate["label"], "reason": "tema suspeito ainda não testado"})
        elif 0 < count <= 2 and stat and stat["median_score"] >= 1.15:
            gaps.append({"theme": candidate["label"], "reason": "bom sinal com baixa oferta"})

    best_hooks = [item["hook"] for item in hook_stats] or ["pergunta", "promessa", "numero"]
    winner_format = format_winner["format"] if format_winner else None
    ideas: list[dict[str, Any]] = []
    idea_themes = winning_themes or theme_stats
    effort = {"image": 1, "carousel": 2, "reel": 3}
    for index, stat in enumerate(idea_themes[:5]):
        format_name = winner_format or (
            "carousel" if "carousel" in workspace.formats_json else workspace.formats_json[0]
        )
        payoff = float(stat["median_score"]) * (1 + stat["outliers"] * 0.5)
        ideas.append(
            {
                "priority": index + 1,
                "theme": stat["theme"],
                "format": format_name,
                "hook": best_hooks[index % len(best_hooks)],
                "payoff": _round(payoff / effort.get(format_name, 2)),
                "why": f"mediana {stat['median_score']:.2f}× em {stat['posts']} post(s)",
            }
        )

    selected_by_profile = Counter(post.profile_id for post in selected)
    mature_by_profile = Counter(post.profile_id for post in mature)
    alerts: list[dict[str, Any]] = []
    no_posts = [profile.handle for profile in active_profiles if selected_by_profile[profile.id] == 0]
    if no_posts:
        alerts.append({"type": "handles_without_posts", "handles": no_posts})
    low_confidence = [
        profile.handle for profile in active_profiles if 0 < mature_by_profile[profile.id] < MIN_CONFIDENCE_POSTS
    ]
    if low_confidence:
        alerts.append({"type": "low_confidence", "handles": low_confidence})
    if immature_ids:
        alerts.append({"type": "immature_posts", "count": len(immature_ids)})
    missing = Counter()
    for post in selected:
        for field in ["likes", "comments", "views", "saves", "shares", "dms"]:
            if getattr(post, field) is None:
                missing[field] += 1
    if missing:
        alerts.append({"type": "missing_data", "fields": dict(missing)})
    if len(themes) < 5:
        alerts.append({"type": "insufficient_themes", "count": len(themes)})

    period_start = min((utc(post.published_at) for post in selected), default=None)
    period_days = max(1.0, ((as_of - period_start).total_seconds() / 86400) if period_start else 7.0)
    cadence = {
        profile.handle: _round(selected_by_profile[profile.id] * 7 / period_days, 2) for profile in active_profiles
    }

    current_theme_map = {item["theme"]: item["median_score"] for item in theme_stats}
    old_theme_rows = []
    if previous_report:
        old_theme_rows = (
            previous_report.get("themes", {}).get("all", []) if isinstance(previous_report.get("themes"), dict) else []
        )
    old_theme_map = {item.get("theme"): item.get("median_score") for item in old_theme_rows}
    theme_deltas = []
    for theme, score in current_theme_map.items():
        old_score = old_theme_map.get(theme)
        theme_deltas.append(
            {
                "theme": theme,
                "current": score,
                "previous": old_score,
                "delta": _round(score - old_score) if isinstance(old_score, (int, float)) else None,
                "status": "new"
                if old_score is None
                else "up"
                if score > old_score
                else "down"
                if score < old_score
                else "stable",
            }
        )
    previous_ids = {item.get("post_id") for item in (previous_report or {}).get("top_outliers", [])}
    previous_gate_handles = {item.get("handle") for item in (previous_report or {}).get("funnels", [])}
    previous_cadence = (previous_report or {}).get("meta", {}).get("cadence", {})
    cadence_deltas = [
        {
            "handle": handle,
            "current": value,
            "previous": previous_cadence.get(handle),
            "delta": _round(value - previous_cadence[handle], 2)
            if isinstance(previous_cadence.get(handle), (int, float))
            else None,
        }
        for handle, value in cadence.items()
    ]

    frequency_days = {"weekly": 7, "biweekly": 14, "monthly": 30}.get(workspace.research_frequency, 7)
    next_start = as_of + timedelta(days=1)
    next_end = as_of + timedelta(days=frequency_days)
    report = {
        "meta": {
            "engine_version": ENGINE_VERSION,
            "generated_at": as_of.isoformat(),
            "period_start": period_start.isoformat() if period_start else None,
            "period_end": as_of.isoformat(),
            "selected_posts": len(selected),
            "mature_posts": len(mature),
            "immature_posts": len(immature_ids),
            "cadence": cadence,
            "win_signals": win_signals,
            "weights": weights,
        },
        "top_outliers": top_outliers,
        "themes": {"winning": winning_themes, "warm": warm_themes, "all": theme_stats},
        "funnels": funnels,
        "formats": {"winner": format_winner, "all": format_stats},
        "hooks": hook_stats,
        "gaps": gaps,
        "ideas": ideas,
        "alerts": alerts,
        "deltas": {
            "available": bool(previous_report),
            "themes": theme_deltas,
            "new_outliers": [row for row in top_outliers if row["post_id"] not in previous_ids],
            "new_gate_handles": sorted({row["handle"] for row in funnels} - previous_gate_handles),
            "cadence": cadence_deltas,
        },
        "next_round": {
            "handles": [profile.handle for profile in active_profiles],
            "period_start": next_start.date().isoformat(),
            "period_end": next_end.date().isoformat(),
            "frequency": workspace.research_frequency,
        },
        "methodology": {
            "outlier_threshold": OUTLIER_THRESHOLD,
            "comment_rate_threshold": workspace.comment_rate_threshold,
            "reel_reach": {"low_below": 0.20, "high_from": 0.75},
            "static_reach": {"low_below": 0.01, "high_from": 0.03},
            "minimum_confidence_posts": MIN_CONFIDENCE_POSTS,
            "immature_hours": 48,
        },
    }
    return report


def render_markdown(workspace: InstagramResearchWorkspace, report: dict[str, Any]) -> str:
    def safe(value: Any) -> str:
        return str(value if value is not None else "faltante").replace("|", "\\|")

    lines = [
        "# Analista de Instagram",
        "",
        f"**Nicho:** {safe(workspace.niche)}" + (f" / {safe(workspace.sub_niche)}" if workspace.sub_niche else ""),
        f"**Baseline:** @{safe(workspace.own_handle)}",
        f"**Período:** {safe(report['meta']['period_start'])} → {safe(report['meta']['period_end'])}",
        f"**Amostra:** {report['meta']['mature_posts']} maduros de {report['meta']['selected_posts']} selecionados",
        "",
        "## Top outliers",
        "",
    ]
    outliers = report["top_outliers"]
    if outliers:
        lines.extend(
            [
                "| Perfil | Conta | Alcance | Formato | Tema | Badge | Por quê |",
                "|---|---:|---|---|---|---|---|",
            ]
        )
        for row in outliers:
            account = (
                f"{row['engagement']:.2f} ÷ {row['median']:.2f} = {row['score']:.2f}×"
                if row["engagement"] is not None and row["median"] is not None
                else "faltante"
            )
            lines.append(
                "| "
                + " | ".join(
                    [
                        f"@{safe(row['handle'])}",
                        safe(account),
                        safe(row["reach"]),
                        safe(row["format"]),
                        safe(row["theme"]),
                        safe(row["badge"] or "—"),
                        safe(row["why"]),
                    ]
                )
                + " |"
            )
    else:
        lines.append("Nenhum post maduro atingiu score 2,0 com os dados disponíveis.")

    lines.extend(["", "## Temas que vencem", ""])
    winners = report["themes"]["winning"]
    lines.extend(
        [f"- {item['theme']}: mediana {item['median_score']:.2f}× ({item['posts']} posts)" for item in winners]
        or ["- Dados insuficientes para declarar um tema vencedor."]
    )
    lines.extend(["", "## Temas mornos/saturados", ""])
    lines.extend(
        [f"- {item['theme']}: mediana {item['median_score']:.2f}×" for item in report["themes"]["warm"]]
        or ["- Nenhum tema classificado com evidência suficiente."]
    )

    lines.extend(["", "## Funis expostos", ""])
    lines.extend(
        [
            f"- @{item['handle']} · {item['theme']} · comment rate {item['comment_rate']:.1%}"
            for item in report["funnels"]
        ]
        or ["- Nenhum comment-gate confirmado."]
    )
    winner = report["formats"]["winner"]
    lines.extend(["", "## Formato vencedor", ""])
    lines.append(
        f"{winner['format']} · {winner['opportunities']} oportunidades em {winner['posts']} posts."
        if winner
        else "Dados insuficientes."
    )
    lines.extend(["", "## Ganchos", ""])
    lines.extend([f"- {item['hook']}: {item['posts']}" for item in report["hooks"]] or ["- Dados insuficientes."])
    lines.extend(["", "## Lacunas e oportunidades", ""])
    lines.extend(
        [f"- {item['theme']}: {item['reason']}" for item in report["gaps"]]
        or ["- Nenhuma lacuna comprovada nesta rodada."]
    )
    lines.extend(["", "## Ideias priorizadas", ""])
    lines.extend(
        [
            f"{item['priority']}. **{item['theme']}** · {item['format']} · gancho {item['hook']} — {item['why']}"
            for item in report["ideas"]
        ]
        or ["Dados insuficientes para criar ideias baseadas em evidência."]
    )
    lines.extend(["", "## Alertas", ""])
    lines.extend([f"- {safe(item)}" for item in report["alerts"]] or ["- Nenhum alerta."])
    lines.extend(["", "## Próxima rodada", ""])
    next_round = report["next_round"]
    lines.append(
        f"Use @{', @'.join(next_round['handles'])}, de {next_round['period_start']} a "
        f"{next_round['period_end']}. Frequência: {next_round['frequency']}."
    )
    return "\n".join(lines).strip() + "\n"
