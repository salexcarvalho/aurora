"""Tabela de preços por modelo e cálculo local de custo.

A Anthropic não devolve custo na resposta da Messages API; ele é calculado
aqui a partir de `usage` (input, output, leitura e escrita de cache) e da
tabela versionada em `app/resources/llm_prices.yaml` (sobrescrevível por
`LLM_PRICES_FILE`). Modelo desconhecido → custo `None`, nunca um chute.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from app.config import PROJECT_ROOT, get_settings

logger = logging.getLogger(__name__)

DEFAULT_PRICES_FILE = Path(__file__).resolve().parents[1] / "resources" / "llm_prices.yaml"
_PER_MILLION = 1_000_000


@dataclass(frozen=True)
class ModelPrice:
    input: float
    output: float
    cache_write: float
    cache_read: float
    long_context_threshold: int | None = None
    long_context: ModelPrice | None = None


def prices_path() -> Path:
    configured = get_settings().llm_prices_file.strip()
    if not configured:
        return DEFAULT_PRICES_FILE
    path = Path(configured).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


def _parse_price(raw: dict) -> ModelPrice:
    input_price = float(raw["input"])
    long_raw = raw.get("long_context")
    long_context = None
    threshold = None
    if isinstance(long_raw, dict):
        threshold = int(long_raw["threshold_tokens"])
        long_context = _parse_price({k: v for k, v in long_raw.items() if k != "threshold_tokens"})
    return ModelPrice(
        input=input_price,
        output=float(raw["output"]),
        # Sem valor explícito, aplica os multiplicadores padrão da Anthropic
        # (escrita 1,25x e leitura 0,1x do input).
        cache_write=float(raw.get("cache_write", input_price * 1.25)),
        cache_read=float(raw.get("cache_read", input_price * 0.1)),
        long_context_threshold=threshold,
        long_context=long_context,
    )


@lru_cache(maxsize=4)
def _load(path: str) -> dict[str, dict[str, ModelPrice]]:
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    table: dict[str, dict[str, ModelPrice]] = {}
    for provider, models in data.items():
        if not isinstance(models, dict):
            continue
        table[str(provider).lower()] = {
            str(model): _parse_price(raw) for model, raw in models.items() if isinstance(raw, dict)
        }
    return table


def load_prices() -> dict[str, dict[str, ModelPrice]]:
    try:
        return _load(str(prices_path()))
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        logger.warning("llm_prices_unavailable", extra={"error": exc.__class__.__name__})
        return {}


def clear_cache() -> None:
    _load.cache_clear()


def price_for(provider: str, model: str) -> ModelPrice | None:
    models = load_prices().get(provider.strip().lower(), {})
    if model in models:
        return models[model]
    # Snapshot datado (claude-opus-5-5-20261001) → prefixo mais longo.
    candidates = [name for name in models if model.startswith(f"{name}-")]
    if not candidates:
        return None
    return models[max(candidates, key=len)]


def compute_cost(
    provider: str,
    model: str,
    *,
    input_tokens: int | None,
    output_tokens: int | None,
    cache_read_tokens: int | None = None,
    cache_write_tokens: int | None = None,
) -> float | None:
    """Custo em USD de UMA requisição. `None` quando o modelo não tem preço."""
    price = price_for(provider, model)
    if price is None:
        return None
    fresh = max(0, input_tokens or 0)
    read = max(0, cache_read_tokens or 0)
    write = max(0, cache_write_tokens or 0)
    out = max(0, output_tokens or 0)
    if price.long_context and price.long_context_threshold and fresh + read + write > price.long_context_threshold:
        price = price.long_context
    cost = (
        fresh * price.input + write * price.cache_write + read * price.cache_read + out * price.output
    ) / _PER_MILLION
    return round(cost, 8)
