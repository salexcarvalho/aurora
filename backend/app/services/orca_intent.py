"""Pergunta sobre o que está rodando no Orca (projetos, worktrees, sessões, CLI), em texto livre ou voz.

Quando casa, a Aurora consulta o Orca de verdade (`sessoes_orca`, R0) ANTES do LLM e entrega o resultado no turno,
em vez de depender de o modelo lembrar de chamar a ferramenta. O STT erra o nome ("Orcas", "horca", "orka") e
costuma acrescentar ruído ("Orca 151" por "Orca CLI"), por isso casamos o nome sozinho. Janelas limitadas
(`{0,40}` sobre classe negada): sem backtracking em entrada longa. Espelha `frontend/src/lib/orcaIntent.ts`.
"""

from __future__ import annotations

import re
import unicodedata

_NAME = re.compile(r"\b(?:h?orcas?|orkas?)\b")
_WORKTREE = re.compile(r"\bwork ?trees?\b")
_UNIT = r"(?:projetos?|sessoes|sessao|worktrees?)"
_STATE = r"(?:rodando|executando|em execucao|ativos?|ativas?|abertos?|abertas?)"
_UNIT_THEN_STATE = re.compile(rf"\b{_UNIT}\b[^.?!]{{0,40}}\b{_STATE}\b")
_STATE_THEN_UNIT = re.compile(rf"\b{_STATE}\b[^.?!]{{0,40}}\b{_UNIT}\b")
_SELF_RUNNING = re.compile(r"\b(?:estou|estamos)\s+(?:executando|rodando)\b")
_PATTERNS = (_NAME, _WORKTREE, _UNIT_THEN_STATE, _STATE_THEN_UNIT, _SELF_RUNNING)


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def wants_orca(text: str) -> bool:
    plain = _plain(text)
    return any(pattern.search(plain) for pattern in _PATTERNS)
