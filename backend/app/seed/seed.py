"""Seed idempotente — popula agents/projects/tasks a partir de docs/reference.

Ver docs/specs/01-data-model.md e 03-agents.md.

Uso:  python -m app.seed.seed
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path

from sqlalchemy import select

# Pasta de referência (override por REFERENCE_DIR em container).
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal
from app.models import Agent, Project, Task
from app.seed.projects import seed_projects
from app.services import agent_manifests, branding
from app.services.project_aliases import resolve_project

REF = str(get_settings().reference_path)

AGENT_FILES = {
    "aurora": "01-aurora.md",
    "bussola": "02-bussola.md",
    "atlas": "03-atlas.md",
    "pilar": "04-pilar.md",
    "crivo": "05-crivo.md",
    "farol": "06-farol.md",
    "eco": "07-eco.md",
    "cume": "08-cume.md",
    "alicerce": "09-alicerce.md",
    "sentinela": "10-sentinela.md",
    "vigia": "11-vigia.md",
    "acervo": "12-acervo.md",
    "lume": "13-lume.md",
    "sonda": "14-sonda.md",
    "orbita": "15-orbita.md",
    "engrenagem": "16-engrenagem.md",
}


def _load_json(name: str) -> list | dict:
    path = os.path.join(REF, "configs", name)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _extract_section(md: str, header: str) -> str:
    """Pega o conteúdo de uma seção ## até a próxima ## ."""
    pattern = rf"##\s*{re.escape(header)}\s*\n(.*?)(?=\n##\s|\Z)"
    m = re.search(pattern, md, re.DOTALL | re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _build_system_prompt(name: str, role: str, md: str, agent_id: str | None = None) -> str:
    """Persona + responsabilidades + limites de SEGURANÇA reais.

    As exclusões de escopo do manifesto (`exclusions`) não entram aqui: no briefing elas já chegam por
    `AgentManifest.prompt_contract()`, e na conversa direta o `chat_contract()` as omite de propósito.
    Gravá-las neste prompt as tornaria "obrigatórias" também na conversa e anularia esse contrato.
    """
    profile = branding.active_profile()
    manifest = agent_manifests.manifest_for(agent_id) if agent_id else None
    responsibilities = (
        "\n".join(f"- {item}" for item in manifest.responsibilities)
        if manifest
        else _extract_section(md, "Responsabilidades") or "- Participar do briefing diário."
    )
    return (
        f'Você é {name}, agente "{role}" do {profile.app_name}.\n\n'
        f"Responsabilidades:\n{responsibilities}\n\n"
        "Limites de segurança (obrigatórios):\n"
        "- Nunca fazer push, merge, deploy ou envio externo sem aprovação explícita do usuário.\n"
        "- Não expor segredos (tokens, senhas, .env, chaves) nem dados de clientes.\n"
        "- Não inventar dados: use o contexto e os dados de ferramentas fornecidos; se faltar dado, diga que falta.\n\n"
        "Você receberá o contexto do dia (projetos, tarefas abertas, agenda de hoje e amanhã, metas).\n"
        "Responda SOMENTE com JSON válido no formato:\n"
        '{ "status": "OK|Atenção|Crítico|Pendente", "summary": "...", '
        '"suggested_actions": ["...", "...", "..."] }'
    )


def _project_id_for(projects: list[Project], name: str | None) -> str | None:
    match = resolve_project(name, projects) if name else None
    return match.id if match else None


async def seed() -> None:
    agents_cfg = _load_json("agents.json")
    tasks_cfg = _load_json("tasks.json")

    async with SessionLocal() as session:
        # --- Agents ---
        for order, a in enumerate(agents_cfg):
            presentation = branding.presentation_for(a["id"], a["name"], a["role"])
            existing = await session.get(Agent, a["id"])
            md_path = os.path.join(REF, "agents", AGENT_FILES.get(a["id"], ""))
            md = ""
            if md_path and os.path.exists(md_path):
                with open(md_path, encoding="utf-8") as f:
                    md = f.read()
            system_prompt = _build_system_prompt(
                presentation.name,
                presentation.role,
                md,
                a["id"],
            )
            if existing:
                existing.name = presentation.name
                existing.system_prompt = system_prompt
                existing.order = order
                existing.color = a["color"]
                existing.role = presentation.role
            else:
                session.add(
                    Agent(
                        id=a["id"],
                        name=presentation.name,
                        role=presentation.role,
                        color=a["color"],
                        enabled=a.get("enabled", True),
                        order=order,
                        system_prompt=system_prompt,
                    )
                )

        # --- Projects: catálogo real (config/projects.yaml); apaga os fictícios do seed antigo ---
        await seed_projects(session, Path(REF))
        await session.flush()

        # --- Tasks (idempotente por id) ---
        projects = (await session.execute(select(Project))).scalars().all()
        for t in tasks_cfg:
            existing = await session.get(Task, t["id"])
            if existing:
                continue
            session.add(
                Task(
                    id=t["id"],
                    title=t["title"],
                    priority=t.get("priority", "medium"),
                    status=t.get("status", "open"),
                    project_name=t.get("project"),
                    project_id=_project_id_for(projects, t.get("project")),
                )
            )

        await session.commit()
    print(f"Seed concluído (referência: {REF}).")


if __name__ == "__main__":
    asyncio.run(seed())
