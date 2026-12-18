"""Contratos operacionais declarativos dos agentes.

As identidades continuam vindo do banco/``agent_identity``. Este módulo carrega
somente o contrato de execução: fronteiras, ferramentas permitidas, orçamento e
formato de saída. O arquivo de referência é versionado e não contém segredos.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache

from app.config import get_settings


class AgentManifestError(RuntimeError):
    """Manifesto ausente ou estruturalmente inválido."""


@dataclass(frozen=True)
class AgentManifest:
    agent_id: str
    capability_group: str
    responsibilities: tuple[str, ...]
    exclusions: tuple[str, ...]
    tool_ids: tuple[str, ...]
    output_contract: str
    max_output_tokens: int
    max_actions: int
    quality_gate: bool = False

    def chat_contract(self) -> str:
        """Contrato enxuto para conversa direta: sem 'fora de escopo' nem lista de ferramentas.

        Esses trechos faziam o modelo concluir que não pode executar nada ("só planejo e priorizo"),
        quando as ações do cockpit (abrir app/site, ler a tela) existem e rodam fora do agente.
        """
        responsibilities = "; ".join(self.responsibilities)
        return f"Grupo de capacidade: {self.capability_group}. Foco: {responsibilities}."

    def prompt_contract(self) -> str:
        responsibilities = "\n".join(f"- {item}" for item in self.responsibilities)
        exclusions = "\n".join(f"- {item}" for item in self.exclusions)
        tools = ", ".join(self.tool_ids) or "nenhuma ferramenta ao vivo"
        return (
            f"Grupo de capacidade: {self.capability_group}.\n"
            f"Responsabilidades exclusivas:\n{responsibilities}\n\n"
            f"Fora de escopo:\n{exclusions}\n\n"
            f"Ferramentas permitidas: {tools}.\n"
            f"Contrato de saída: {self.output_contract}; no máximo {self.max_actions} ações."
        )


def _as_non_empty_strings(value: object, field: str, agent_id: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise AgentManifestError(f"{agent_id}: campo {field} deve ser uma lista não vazia")
    items = tuple(str(item).strip() for item in value if str(item).strip())
    if len(items) != len(value):
        raise AgentManifestError(f"{agent_id}: campo {field} contém valor vazio")
    return items


@lru_cache(maxsize=1)
def load_manifests() -> dict[str, AgentManifest]:
    path = get_settings().reference_path / "configs" / "agent-manifests.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AgentManifestError(f"Não foi possível carregar {path.name}") from exc
    if not isinstance(raw, list):
        raise AgentManifestError("agent-manifests.json deve conter uma lista")

    manifests: dict[str, AgentManifest] = {}
    for item in raw:
        if not isinstance(item, dict):
            raise AgentManifestError("Cada manifesto deve ser um objeto")
        agent_id = str(item.get("agent_id") or "").strip()
        if not agent_id or agent_id in manifests:
            raise AgentManifestError(f"agent_id ausente ou duplicado: {agent_id or '<vazio>'}")
        max_tokens = int(item.get("max_output_tokens") or 0)
        max_actions = int(item.get("max_actions") or 0)
        if not 64 <= max_tokens <= 4096:
            raise AgentManifestError(f"{agent_id}: max_output_tokens fora do intervalo")
        if not 1 <= max_actions <= 5:
            raise AgentManifestError(f"{agent_id}: max_actions fora do intervalo")
        tool_ids = tuple(str(tool).strip() for tool in item.get("tool_ids") or [])
        if any(not tool for tool in tool_ids) or len(tool_ids) != len(set(tool_ids)):
            raise AgentManifestError(f"{agent_id}: tool_ids inválido ou duplicado")
        manifests[agent_id] = AgentManifest(
            agent_id=agent_id,
            capability_group=str(item.get("capability_group") or "").strip(),
            responsibilities=_as_non_empty_strings(item.get("responsibilities"), "responsibilities", agent_id),
            exclusions=_as_non_empty_strings(item.get("exclusions"), "exclusions", agent_id),
            tool_ids=tool_ids,
            output_contract=str(item.get("output_contract") or "agent_result_v1").strip(),
            max_output_tokens=max_tokens,
            max_actions=max_actions,
            quality_gate=bool(item.get("quality_gate", False)),
        )
    quality_gates = [item.agent_id for item in manifests.values() if item.quality_gate]
    if len(quality_gates) != 1:
        raise AgentManifestError("Deve existir exatamente um agente quality gate")
    return manifests


def manifest_for(agent_id: str) -> AgentManifest:
    try:
        return load_manifests()[agent_id]
    except KeyError as exc:
        raise AgentManifestError(f"Manifesto ausente para o agente {agent_id}") from exc


def quality_gate_agent_id() -> str:
    return next(item.agent_id for item in load_manifests().values() if item.quality_gate)


def validate_agent_set(agent_ids: list[str]) -> list[str]:
    """Retorna erros sem lançar, útil no healthcheck/testes de configuração."""
    manifests = load_manifests()
    expected = set(agent_ids)
    actual = set(manifests)
    errors = [f"manifesto ausente:{agent_id}" for agent_id in sorted(expected - actual)]
    errors.extend(f"manifesto órfão:{agent_id}" for agent_id in sorted(actual - expected))
    return errors
