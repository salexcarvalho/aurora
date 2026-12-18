"""Carregador do catálogo versionado da Aurora (config/aurora-catalog) para o runtime.

Lê `catalog.yaml` (manifesto), `capabilities/*.yaml`, `squads.yaml` e `policies.yaml`, valida com
pydantic e entrega um `YamlSquadCatalog` (Protocol `SquadCatalog`). A versão é
`catalog-v<manifesto>+<sha256[:8]>` do conteúdo lido: muda sempre que um arquivo muda.

Somente leitura. A validação estrutural completa continua em `scripts/validate_aurora_catalog.py`;
aqui só se exige o que o runtime consome e qualquer inconsistência levanta `CatalogLoadError`.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import PROJECT_ROOT
from app.schemas.aurora_orchestrator import Capability, CapabilityGate, Squad

CATALOG_DIR_ENV = "AURORA_CATALOG_DIR"
MANIFEST_NAME = "catalog.yaml"
INACTIVE_STATUSES = frozenset({"duplicate", "out_of_scope"})
HASH_LENGTH = 8
GATE_NONE = "none"

ModelT = TypeVar("ModelT", bound=BaseModel)


class CatalogLoadError(ValueError):
    """Catálogo ausente, malformado ou inconsistente (referência cruzada quebrada)."""


class _Loose(BaseModel):
    model_config = ConfigDict(extra="ignore")


class RiskEntry(_Loose):
    level: str


class CapabilityEntry(_Loose):
    id: str
    name: str
    status: str
    human_gate: str = GATE_NONE
    risk: RiskEntry
    context_class: str = "generic_reusable"
    duplicates_of: str | None = None
    merged_from: list[dict[str, Any]] = Field(default_factory=list)


class MemberEntry(_Loose):
    capability: str
    role: str = ""


class ExtensionsEntry(_Loose):
    activation: str
    members: list[MemberEntry] = Field(default_factory=list)


class RoutingCapability(_Loose):
    id: str
    label: str
    keywords: list[str] = Field(default_factory=list)


class RoutingEntry(_Loose):
    domains: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    capabilities: list[RoutingCapability] = Field(default_factory=list)
    external_context: bool = False
    sensitive_actions: list[str] = Field(default_factory=list)


class SquadEntry(_Loose):
    id: str
    name: str
    purpose: str = ""
    lead: str
    members: list[MemberEntry]
    restricted_extensions: ExtensionsEntry | None = None
    human_gates: list[str] = Field(default_factory=list)
    routing: RoutingEntry


class ManifestEntry(_Loose):
    version: int
    includes: list[str]
    squads_file: str
    policies_file: str


def catalog_dir() -> Path:
    override = os.environ.get(CATALOG_DIR_ENV, "").strip()
    return Path(override).expanduser() if override else PROJECT_ROOT / "config" / "aurora-catalog"


def _read(path: Path, digest: Any) -> Any:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise CatalogLoadError(f"arquivo do catálogo ilegível: {path.name}") from exc
    digest.update(path.name.encode("utf-8") + b"\0" + raw + b"\0")
    try:
        return yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise CatalogLoadError(f"YAML inválido em {path.name}: {exc.__class__.__name__}") from exc


def _validated(model: type[ModelT], data: Any, where: str) -> ModelT:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise CatalogLoadError(f"{where}: {exc.error_count()} erro(s) de validação") from exc


def _rows(document: Any, key: str, where: str) -> list[Any]:
    rows = document.get(key) if isinstance(document, dict) else None
    if not isinstance(rows, list):
        raise CatalogLoadError(f"{where}: chave '{key}' ausente ou não é lista")
    return rows


def _load_capabilities(base: Path, manifest: ManifestEntry, digest: Any) -> dict[str, CapabilityEntry]:
    capabilities: dict[str, CapabilityEntry] = {}
    for include in manifest.includes:
        document = _read(base / include, digest)
        for row in _rows(document, "capabilities", include):
            entry = _validated(CapabilityEntry, row, include)
            if entry.id in capabilities:
                raise CatalogLoadError(f"{include}: id de capacidade duplicado '{entry.id}'")
            capabilities[entry.id] = entry
    return capabilities


def _gated(capability_id: str, capabilities: dict[str, CapabilityEntry], restricted: bool) -> CapabilityGate | None:
    capability = capabilities[capability_id]
    if capability.human_gate == GATE_NONE:
        return None
    return CapabilityGate(
        id=capability.id,
        gate=capability.human_gate,  # type: ignore[arg-type]
        risk_level=capability.risk.level,
        restricted=restricted,
    )


def _member_ids(entry: SquadEntry, capabilities: dict[str, CapabilityEntry]) -> list[tuple[str, bool]]:
    pairs = [(member.capability, False) for member in entry.members]
    if entry.restricted_extensions:
        pairs += [(member.capability, True) for member in entry.restricted_extensions.members]
    missing = sorted({cid for cid, _ in pairs if cid not in capabilities} | ({entry.lead} - set(capabilities)))
    if missing:
        raise CatalogLoadError(f"squad {entry.id}: capacidade(s) inexistente(s) {missing}")
    inactive = sorted(cid for cid, _ in pairs if capabilities[cid].status in INACTIVE_STATUSES)
    if inactive:
        raise CatalogLoadError(f"squad {entry.id}: membro(s) duplicado/fora de escopo {inactive}")
    return pairs


def _build_squad(entry: SquadEntry, capabilities: dict[str, CapabilityEntry]) -> Squad:
    gated: list[CapabilityGate] = []
    seen: set[str] = set()
    for capability_id, restricted in _member_ids(entry, capabilities):
        if capability_id in seen:
            continue
        seen.add(capability_id)
        gate = _gated(capability_id, capabilities, restricted)
        if gate:
            gated.append(gate)
    routing = entry.routing
    return Squad(
        id=entry.id,
        name=entry.name,
        description=entry.purpose.strip(),
        domains=routing.domains,
        capabilities=[Capability(id=c.id, label=c.label, keywords=c.keywords) for c in routing.capabilities],
        keywords=routing.keywords,
        external_context=routing.external_context,
        sensitive_actions=routing.sensitive_actions,
        lead=entry.lead,
        human_gates=entry.human_gates,
        gated_capabilities=sorted(gated, key=lambda item: item.id),
    )


class YamlSquadCatalog:
    """Catálogo carregado do YAML: imutável, ordenado por id e com `version` derivada do conteúdo."""

    def __init__(self, version: str, squads: list[Squad], capability_count: int) -> None:
        self.version = version
        self.capability_count = capability_count
        self._squads = sorted(squads, key=lambda squad: squad.id)

    def list_squads(self) -> list[Squad]:
        return [squad.model_copy(deep=True) for squad in self._squads if squad.enabled]

    def get(self, squad_id: str) -> Squad | None:
        for squad in self._squads:
            if squad.id == squad_id and squad.enabled:
                return squad.model_copy(deep=True)
        return None


def load_yaml_catalog(base: Path | None = None) -> YamlSquadCatalog:
    """Lê e valida o catálogo. Levanta `CatalogLoadError` em qualquer problema."""
    root = base or catalog_dir()
    digest = hashlib.sha256()
    manifest = _validated(ManifestEntry, _read(root / MANIFEST_NAME, digest), MANIFEST_NAME)
    capabilities = _load_capabilities(root, manifest, digest)
    squads_doc = _read(root / manifest.squads_file, digest)
    _read(root / manifest.policies_file, digest)
    entries = [_validated(SquadEntry, row, manifest.squads_file) for row in _rows(squads_doc, "squads", "squads")]
    ids = [entry.id for entry in entries]
    if len(ids) != len(set(ids)):
        raise CatalogLoadError(f"{manifest.squads_file}: ids de squad duplicados")
    squads = [_build_squad(entry, capabilities) for entry in entries]
    version = f"catalog-v{manifest.version}+{digest.hexdigest()[:HASH_LENGTH]}"
    return YamlSquadCatalog(version, squads, len(capabilities))
