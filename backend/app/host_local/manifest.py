"""Carga e validação do manifesto de agentes locais (`docs/reference/configs/local-agents.json`).

Agente inválido é desligado e registrado com o motivo; os demais seguem funcionando.
Regras duras: risco declarado nunca reduz o piso de `aurora_policy`; R3 não é declarável;
R2 exige aprovação por voz e `preview_template`; `params` precisa fechar com
`additionalProperties: false`.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.config import get_settings
from app.services import aurora_policy

logger = logging.getLogger(__name__)


def manifest_path() -> Path:
    """Mesmo mecanismo de `agent-manifests.json`/`squads.json`: `Settings.reference_path`.

    No container `REFERENCE_DIR=/app/docs/reference`; no host agent (fora do Docker) cai no repo.
    Não usar `PROJECT_ROOT`: no container o pacote vive em /app/app e a raiz vira "/".
    """
    return get_settings().reference_path / "configs" / "local-agents.json"


SCHEMA_VERSION = 1
_ID_RE = re.compile(r"^[a-z_]+$")
_VERB_RE = re.compile(r"^[a-z_]+(\.[a-z_]+)+$")
_FLAG_RE = re.compile(r"^LOCAL_AGENT_[A-Z_]+_ENABLED$")
APPROVAL_PHRASE = "voice_phrase"
_RISK_RANK = {"R0": 0, "R1": 1, "R2": 2}
# Teto de `timeout_ms` por verbo. Verbos de ação rápida ficam em segundos; só `hermes.agenda.sync` espera o job.
GLOBAL_TIMEOUT_MS = 180_000


class Capability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verb: str
    summary: str
    triggers: list[str] = Field(default_factory=list)
    params: dict[str, Any]
    risk: Literal["R0", "R1", "R2"]
    approval: Literal["none", "voice", "voice_phrase"]
    destructive: bool = False
    untrusted_output: bool = False
    mode: Literal["sync", "async"] = "sync"
    timeout_ms: int = Field(gt=0, le=GLOBAL_TIMEOUT_MS)
    evidence: list[str] = Field(min_length=1)
    preview_template: str | None = None
    # Frase falada que um verbo destrutivo exige no lugar do "sim" genérico (RF-19), ex.: "confirma push".
    confirm_phrase: str | None = None

    @model_validator(mode="after")
    def _coherent(self) -> Capability:
        if not _VERB_RE.fullmatch(self.verb):
            raise ValueError(f"verbo inválido: {self.verb}")
        if self.params.get("type") != "object" or self.params.get("additionalProperties") is not False:
            raise ValueError(f"{self.verb}: params precisa de type=object e additionalProperties=false")
        if self.risk == "R2":
            if self.approval == "none":
                raise ValueError(f"{self.verb}: R2 exige approval voice ou voice_phrase")
            if not self.preview_template:
                raise ValueError(f"{self.verb}: verbo R2 exige preview_template")
        elif self.approval != "none":
            raise ValueError(f"{self.verb}: R0/R1 usam approval=none")
        if (self.approval == APPROVAL_PHRASE) != bool(self.confirm_phrase):
            raise ValueError(f"{self.verb}: confirm_phrase é obrigatória (e só vale) com approval=voice_phrase")
        if self.destructive and self.approval != APPROVAL_PHRASE:
            raise ValueError(f"{self.verb}: verbo destrutivo exige approval=voice_phrase")
        return self


class AppSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["windows_app", "linux_bin", "cli", "protocol", "url_scheme"]
    executables: list[str] = Field(default_factory=list)
    protocol: str | None = None


class AvailabilityCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["powershell", "executable", "orca_cli"]
    name: str | None = None


class AgentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    app: AppSpec
    aliases: list[str] = Field(min_length=1)
    enabled_flag: str
    # Alvos permitidos de `app.open` (chave falada -> executável/protocolo). Só o manifesto escolhe binário.
    launch_targets: dict[str, str] = Field(default_factory=dict)
    availability: list[AvailabilityCheck] = Field(default_factory=list)
    capabilities: list[Capability] = Field(min_length=1)

    @model_validator(mode="after")
    def _coherent(self) -> AgentSpec:
        if not _ID_RE.fullmatch(self.id):
            raise ValueError(f"id inválido: {self.id}")
        if not _FLAG_RE.fullmatch(self.enabled_flag):
            raise ValueError(f"{self.id}: enabled_flag inválida")
        verbs = [cap.verb for cap in self.capabilities]
        if len(verbs) != len(set(verbs)):
            raise ValueError(f"{self.id}: verbos duplicados")
        for cap in self.capabilities:
            _check_policy_floor(self.id, cap)
        return self

    def capability(self, verb: str) -> Capability | None:
        return next((cap for cap in self.capabilities if cap.verb == verb), None)


def _check_policy_floor(agent_id: str, cap: Capability) -> None:
    floor = aurora_policy.LOCAL_HOST_RISK.get(f"{aurora_policy.LOCAL_PREFIX}{agent_id}.{cap.verb}")
    if floor is not None and _RISK_RANK[cap.risk] < floor.rank:
        raise ValueError(f"{agent_id}.{cap.verb}: risco {cap.risk} abaixo do piso {floor.value} da política")


@dataclass
class LoadedManifest:
    agents: dict[str, AgentSpec] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)


def parse_manifest(data: Any) -> LoadedManifest:
    loaded = LoadedManifest()
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        loaded.errors["manifest"] = f"schema_version != {SCHEMA_VERSION}"
        return loaded
    raw_agents = data.get("agents")
    if not isinstance(raw_agents, list):
        loaded.errors["manifest"] = "campo 'agents' ausente ou inválido"
        return loaded
    for index, raw in enumerate(raw_agents):
        label = str(raw.get("id", f"#{index}")) if isinstance(raw, dict) else f"#{index}"
        try:
            spec = AgentSpec.model_validate(raw)
        except ValidationError as exc:
            loaded.errors[label] = "; ".join(str(err["msg"]) for err in exc.errors())[:300]
            continue
        if spec.id in loaded.agents:
            loaded.errors[label] = "id duplicado"
            continue
        loaded.agents[spec.id] = spec
    return loaded


def load_manifest(path: Path | None = None) -> LoadedManifest:
    target = path or manifest_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("local-agents: manifesto ilegível (%s)", type(exc).__name__)
        return LoadedManifest(errors={"manifest": "arquivo ausente ou JSON inválido"})
    loaded = parse_manifest(data)
    for label, reason in loaded.errors.items():
        logger.warning("local-agents: agente '%s' desligado: %s", label, reason)
    return loaded


@lru_cache(maxsize=1)
def get_manifest() -> LoadedManifest:
    return load_manifest()
