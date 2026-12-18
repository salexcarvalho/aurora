"""Catálogo versionado de squads temporários.

As definições descrevem composição e limites; identidade, prompts permanentes e
ferramentas continuam nas fontes canônicas dos agentes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache

from app.config import get_settings


class SquadDefinitionError(RuntimeError):
    pass


@dataclass(frozen=True)
class SquadStepDefinition:
    id: str
    title: str
    agent_id: str
    instruction: str
    checkpoint_after: bool
    max_attempts: int


@dataclass(frozen=True)
class SquadDefinition:
    id: str
    version: int
    name: str
    description: str
    category: str
    color: str
    max_steps: int
    max_output_tokens: int
    steps: tuple[SquadStepDefinition, ...]

    @property
    def agent_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(step.agent_id for step in self.steps))


def _required_text(item: dict, field: str, owner: str, max_length: int = 4000) -> str:
    value = str(item.get(field) or "").strip()
    if not value or len(value) > max_length:
        raise SquadDefinitionError(f"{owner}: campo {field} ausente ou inválido")
    return value


@lru_cache(maxsize=1)
def load_squads() -> dict[str, SquadDefinition]:
    path = get_settings().reference_path / "configs" / "squads.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SquadDefinitionError("Não foi possível carregar squads.json") from exc
    if not isinstance(raw, list) or not raw:
        raise SquadDefinitionError("squads.json deve conter uma lista não vazia")

    definitions: dict[str, SquadDefinition] = {}
    for item in raw:
        if not isinstance(item, dict):
            raise SquadDefinitionError("Cada squad deve ser um objeto")
        squad_id = _required_text(item, "id", "squad", 80)
        if squad_id in definitions or not squad_id.replace("-", "").isalnum():
            raise SquadDefinitionError(f"squad id inválido ou duplicado: {squad_id}")
        raw_steps = item.get("steps")
        if not isinstance(raw_steps, list) or not raw_steps:
            raise SquadDefinitionError(f"{squad_id}: steps deve ser uma lista não vazia")
        max_steps = int(item.get("max_steps") or 0)
        max_tokens = int(item.get("max_output_tokens") or 0)
        if len(raw_steps) > max_steps or not 1 <= max_steps <= 8:
            raise SquadDefinitionError(f"{squad_id}: max_steps incompatível")
        if not 512 <= max_tokens <= 8192:
            raise SquadDefinitionError(f"{squad_id}: max_output_tokens fora do limite")

        steps: list[SquadStepDefinition] = []
        seen_steps: set[str] = set()
        for raw_step in raw_steps:
            if not isinstance(raw_step, dict):
                raise SquadDefinitionError(f"{squad_id}: passo inválido")
            step_id = _required_text(raw_step, "id", squad_id, 80)
            if step_id in seen_steps or not step_id.replace("-", "").isalnum():
                raise SquadDefinitionError(f"{squad_id}: step id inválido ou duplicado")
            seen_steps.add(step_id)
            attempts = int(raw_step.get("max_attempts") or 1)
            if attempts not in {1, 2}:
                raise SquadDefinitionError(f"{squad_id}/{step_id}: max_attempts inválido")
            steps.append(
                SquadStepDefinition(
                    id=step_id,
                    title=_required_text(raw_step, "title", f"{squad_id}/{step_id}", 160),
                    agent_id=_required_text(raw_step, "agent_id", f"{squad_id}/{step_id}", 80),
                    instruction=_required_text(raw_step, "instruction", f"{squad_id}/{step_id}"),
                    checkpoint_after=bool(raw_step.get("checkpoint_after", False)),
                    max_attempts=attempts,
                )
            )

        definitions[squad_id] = SquadDefinition(
            id=squad_id,
            version=int(item.get("version") or 1),
            name=_required_text(item, "name", squad_id, 160),
            description=_required_text(item, "description", squad_id, 800),
            category=_required_text(item, "category", squad_id, 80),
            color=_required_text(item, "color", squad_id, 40),
            max_steps=max_steps,
            max_output_tokens=max_tokens,
            steps=tuple(steps),
        )
    return definitions


def list_squads() -> list[SquadDefinition]:
    return list(load_squads().values())


def get_squad(squad_id: str) -> SquadDefinition:
    try:
        return load_squads()[squad_id]
    except KeyError as exc:
        raise SquadDefinitionError("Squad não encontrado") from exc
