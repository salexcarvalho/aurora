"""Gerador de relatório Markdown do briefing — ver docs/specs/04-briefing-engine.md.

Formato baseado em docs/reference/examples/briefing-output-example.md.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

from app.config import get_settings
from app.services import branding

_settings = get_settings()


def render_markdown(
    *,
    agent_names: dict[str, str],
    messages: list[dict],
    consolidation: str | None,
) -> str:
    """messages: list de {agent_id, status, summary, suggested_actions}."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    brand = branding.active_profile()
    lines: list[str] = [f"# Briefing diário — {today}", ""]
    lines.append(f"## {brand.orchestrator_name}\n\nIniciando {brand.protocol_name}.\n")

    for m in messages:
        name = agent_names.get(m["agent_id"], m["agent_id"])
        lines.append(f"## {name}")
        lines.append(f"**Status:** {m['status']}")
        lines.append("")
        lines.append(m["summary"].strip() or "—")
        actions = m.get("suggested_actions") or []
        if actions:
            lines.append("")
            lines.append("Ações sugeridas:")
            for i, a in enumerate(actions, 1):
                lines.append(f"{i}. {a}")
        lines.append("")

    lines.append(f"## {brand.orchestrator_name} — Consolidação\n")
    lines.append((consolidation or "Sem consolidação.").strip())
    lines.append("")
    return "\n".join(lines)


def write_to_disk(markdown: str) -> str:
    """Grava o relatório em storage/reports/AAAA-MM-DD.md e retorna o caminho."""
    os.makedirs(_settings.reports_path, exist_ok=True)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    path = os.path.join(_settings.reports_path, f"{today}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(markdown)
    return path
