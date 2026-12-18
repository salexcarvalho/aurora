"""Validador mínimo de parâmetros (subconjunto de JSON Schema usado pelo manifesto).

Defesa em profundidade: o host agent valida de novo o que o backend já validou. Suporta
`type` (string/integer/boolean), `enum`, `minLength`, `maxLength`, `pattern`, `required` e
`additionalProperties: false`. Texto com caracteres de controle ou iniciado por `-` é sempre
recusado, para que nenhum parâmetro vire flag de binário.
"""

from __future__ import annotations

import re
from typing import Any

_TYPES: dict[str, type | tuple[type, ...]] = {"string": str, "integer": int, "boolean": bool}


def _is_control(char: str) -> bool:
    return ord(char) < 32 or ord(char) == 127


def _check_string(name: str, value: str, rules: dict[str, Any]) -> str | None:
    if any(_is_control(char) for char in value):
        return f"'{name}' contém caracteres de controle."
    if value.startswith("-"):
        return f"'{name}' não pode começar com '-'."
    if len(value) < rules.get("minLength", 0) or len(value) > rules.get("maxLength", 2000):
        return f"'{name}' fora do tamanho permitido."
    pattern = rules.get("pattern")
    if pattern and not re.search(pattern, value):
        return f"'{name}' em formato inválido."
    return None


def _check_value(name: str, value: Any, rules: dict[str, Any]) -> str | None:
    expected = _TYPES.get(rules.get("type", "string"))
    if expected is None or not isinstance(value, expected) or (expected is int and isinstance(value, bool)):
        return f"'{name}' com tipo inválido."
    if "enum" in rules and value not in rules["enum"]:
        return f"'{name}' fora dos valores permitidos."
    if isinstance(value, str):
        return _check_string(name, value, rules)
    return None


def validate_params(schema: dict[str, Any], params: Any) -> str | None:
    """Devolve a mensagem do primeiro problema, ou None se os parâmetros são válidos."""
    if not isinstance(params, dict):
        return "Os parâmetros devem ser um objeto JSON."
    properties: dict[str, Any] = schema.get("properties", {})
    unknown = sorted(set(params) - set(properties))
    if unknown:
        return f"Parâmetro não permitido: {unknown[0]}."
    missing = [name for name in schema.get("required", []) if name not in params]
    if missing:
        return f"Parâmetro obrigatório ausente: {missing[0]}."
    for name, value in params.items():
        problem = _check_value(name, value, properties[name])
        if problem:
            return problem
    return None
