"""Interface estável do catálogo de squads do núcleo Aurora e catálogo ativo do runtime.

O orquestrador depende apenas de `SquadCatalog`. `get_catalog()` devolve o catálogo versionado
carregado de `config/aurora-catalog` (cache em memória, invalidável por `invalidate_catalog()` /
`reload_catalog()`); se o YAML estiver ausente ou inválido, cai no catálogo seed e registra o erro.
`set_catalog()` fixa um catálogo explícito (testes).
"""

from __future__ import annotations

import logging
from typing import Protocol

from app.schemas.aurora_orchestrator import Squad
from app.seed.aurora_squads import SEED_CATALOG_VERSION, SEED_SQUADS
from app.services.aurora_catalog_yaml import CatalogLoadError, load_yaml_catalog

logger = logging.getLogger(__name__)


class SquadCatalog(Protocol):
    version: str

    def list_squads(self) -> list[Squad]: ...

    def get(self, squad_id: str) -> Squad | None: ...


class SeedSquadCatalog:
    """Catálogo seed local, imutável e ordenado por id (determinístico)."""

    def __init__(self) -> None:
        self.version = SEED_CATALOG_VERSION
        squads = [Squad.model_validate(item) for item in SEED_SQUADS]
        self._squads = sorted(squads, key=lambda squad: squad.id)

    def list_squads(self) -> list[Squad]:
        return [squad.model_copy(deep=True) for squad in self._squads if squad.enabled]

    def get(self, squad_id: str) -> Squad | None:
        for squad in self._squads:
            if squad.id == squad_id and squad.enabled:
                return squad.model_copy(deep=True)
        return None


_catalog: SquadCatalog | None = None


def _load_active() -> SquadCatalog:
    try:
        return load_yaml_catalog()
    except CatalogLoadError as exc:
        logger.error("catálogo Aurora inválido; usando o seed provisório: %s", exc)
        return SeedSquadCatalog()


def get_catalog() -> SquadCatalog:
    """Catálogo ativo (YAML versionado; seed só como fallback). Carrega sob demanda e mantém em cache."""
    global _catalog
    if _catalog is None:
        _catalog = _load_active()
    return _catalog


def invalidate_catalog() -> None:
    """Descarta o cache: a próxima `get_catalog()` relê os arquivos."""
    global _catalog
    _catalog = None


def reload_catalog() -> SquadCatalog:
    """Invalida e recarrega agora (uso administrativo após editar o catálogo)."""
    invalidate_catalog()
    return get_catalog()


def set_catalog(catalog: SquadCatalog) -> None:
    """Fixa um catálogo explícito (testes). `invalidate_catalog()` volta ao YAML."""
    global _catalog
    _catalog = catalog
