"""Resolução de nome falado -> projeto (descoberta pelo disco, Fase 4). Funções puras: sem banco, rede ou LLM.

Camadas, na ordem (a primeira que decidir encerra a busca):

1. **exato**: igualdade do nome "compacto" (sem caixa, acento nem separadores) com id, nome ou alias. "scout manager"
   casa `ScoutManager`; `infra` casa o projeto `infra` e nunca `infravision`.
2. **tokens**: os tokens da fala (camelCase e separadores quebrados) estão todos nos tokens de um nome (igualdade ou
   prefixo de 3+ letras). Uma palavra só **nunca resolve sozinha** nesta camada (palavras genéricas como "plano" ou
   "mapa" pegavam um projeto sem querer): vira pergunta. Tokens que aparecem em muitos nomes (prefixo da organização)
   pesam pouco: não bastam para decidir.
3. **fuzzy**: `max(ratio(texto), ratio(fonético))` de `difflib`, com uma tabela fonética determinística para os
   erros típicos de STT ("SculptMainers" -> `ScoutManager`). Limiares da Fase 0: resolve com `>= 0,75` e margem
   `>= 0,15` sobre o 2º; pergunta de `0,60` a `0,75` ou com margem curta; abaixo de `0,60` não achou.

O módulo devolve só índices e pontuações; quem chama decide o que falar e o que abrir.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

RESOLVE_SCORE = 0.75
ASK_SCORE = 0.60
MARGIN = 0.15
MAX_OPTIONS = 3
PREFIX_MIN_CHARS = 3
COMMON_MIN_NAMES = 8  # abaixo disso não há "prefixo de organização" para medir
COMMON_SHARE = 0.25  # token presente em mais de 25% dos projetos pesa pouco

MATCH_NONE = "none"
MATCH_RESOLVED = "resolved"  # uma opção, pode abrir (avisando "entendi X" se não foi exato)
MATCH_CONFIRM = "confirm"  # pergunta "Você quis dizer X?" (uma ou mais opções)
MATCH_AMBIGUOUS = "ambiguous"  # vários casam igualmente: "qual deles?"
LAYER_EXACT = "exato"
LAYER_TOKENS = "tokens"
LAYER_FUZZY = "fuzzy"

_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_STOPWORDS = frozenset({"o", "a", "os", "as", "de", "do", "da", "dos", "das", "projeto", "repo", "repositorio"})
_VOWELS = "aeiou"
_PHONETIC_RULES: tuple[tuple[str, str], ...] = (
    ("ph", "f"),
    ("ck", "k"),
    ("qu", "k"),
    ("ou", "u"),
    ("sc", "s"),
    ("ch", "x"),
    ("sh", "x"),
    ("th", "t"),
    ("ss", "s"),
    ("w", "u"),
    ("y", "i"),
    ("z", "s"),
    ("ce", "se"),
    ("ci", "si"),
    ("c", "k"),
)


@dataclass(frozen=True)
class Entry:
    """Um projeto candidato: `key` opaco e os nomes pelos quais ele pode ser chamado (id, nome, aliases...)."""

    key: str
    names: tuple[str, ...]


@dataclass(frozen=True)
class Match:
    status: str  # none | resolved | confirm | ambiguous
    layer: str | None = None
    keys: tuple[str, ...] = ()  # melhor primeiro, no máximo `MAX_OPTIONS`
    score: float = 0.0

    @property
    def exact(self) -> bool:
        return self.layer == LAYER_EXACT


NO_MATCH = Match(MATCH_NONE)


def _ascii(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def tokens(value: str) -> tuple[str, ...]:
    """Tokens minúsculos sem acento; camelCase e separadores quebram ("ScoutManager" -> scout, manager)."""
    spaced = _CAMEL_RE.sub(" ", _ascii(value))
    return tuple(part for part in _NON_ALNUM_RE.split(spaced.casefold()) if part)


def compact(value: str) -> str:
    """Forma comparável: tokens colados ("scout manager" == "ScoutManager" == "scout-manager")."""
    return "".join(tokens(value))


def _collapse_repeats(value: str) -> str:
    out: list[str] = []
    for char in value:
        if not out or out[-1] != char:
            out.append(char)
    return "".join(out)


def _collapse_vowels(value: str) -> str:
    """Sequência de vogais vira a primeira ("mainers" -> "maners"): ditongos e hiatos soam quase iguais na fala."""
    out: list[str] = []
    for char in value:
        if char in _VOWELS and out and out[-1] in _VOWELS:
            continue
        out.append(char)
    return "".join(out)


def phonetic(value: str) -> str:
    """Chave fonética determinística (só stdlib): aproxima grafias que soam parecido na fala em português."""
    text = compact(value)
    for old, new in _PHONETIC_RULES:
        text = text.replace(old, new)
    return _collapse_vowels(_collapse_repeats(text))


def _ratio(left: str, right: str) -> float:
    return SequenceMatcher(None, left, right, autojunk=False).ratio() if left and right else 0.0


def score(query: str, candidate: str) -> float:
    """Similaridade 0..1: o maior entre o texto compacto e a chave fonética."""
    direct = _ratio(compact(query), compact(candidate))
    return max(direct, _ratio(phonetic(query), phonetic(candidate)))


def common_tokens(entries: Sequence[Entry]) -> frozenset[str]:
    """Tokens presentes em muitos projetos (prefixo de organização): pesam pouco na decisão."""
    if len(entries) < COMMON_MIN_NAMES:
        return frozenset()
    counts: dict[str, int] = {}
    for entry in entries:
        seen = {tok for name in entry.names for tok in tokens(name)}
        for tok in seen:
            counts[tok] = counts.get(tok, 0) + 1
    limit = len(entries) * COMMON_SHARE
    return frozenset(tok for tok, count in counts.items() if count > limit)


def query_tokens(query: str) -> tuple[str, ...]:
    """Tokens da fala sem palavras de enchimento ("o projeto X"); se só sobrar enchimento, mantém tudo."""
    all_tokens = tokens(query)
    kept = tuple(tok for tok in all_tokens if tok not in _STOPWORDS)
    return kept or all_tokens


def _dedupe(keys: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(keys))


def _decide_tie(layer: str, keys: Sequence[str], value: float = 1.0) -> Match:
    unique = _dedupe(keys)
    if len(unique) == 1:
        return Match(MATCH_RESOLVED, layer, unique, value)
    return Match(MATCH_AMBIGUOUS, layer, unique[:MAX_OPTIONS], value)


def _match_exact(query: str, entries: Sequence[Entry]) -> Match | None:
    wanted = compact(query)
    if not wanted:
        return None
    keys = [entry.key for entry in entries if any(compact(name) == wanted for name in entry.names)]
    return _decide_tie(LAYER_EXACT, keys) if keys else None


def _token_hit(wanted: str, name_tokens: frozenset[str]) -> bool:
    if wanted in name_tokens:
        return True
    return len(wanted) >= PREFIX_MIN_CHARS and any(tok.startswith(wanted) for tok in name_tokens)


def _covers(query_toks: Sequence[str], name: str) -> bool:
    name_tokens = frozenset(tokens(name))
    return all(_token_hit(tok, name_tokens) for tok in query_toks)


def _prefix_of_compact(query: str, name: str) -> bool:
    wanted = compact(query)
    return len(wanted) >= PREFIX_MIN_CHARS + 1 and compact(name).startswith(wanted)


def _match_tokens(query: str, entries: Sequence[Entry], common: frozenset[str]) -> Match | None:
    query_toks = query_tokens(query)
    if not query_toks:
        return None
    single = len(query_toks) == 1
    keys = [
        entry.key
        for entry in entries
        if any(_covers(query_toks, name) or (single and _prefix_of_compact(query, name)) for name in entry.names)
    ]
    if not keys:
        return None
    unique = _dedupe(keys)
    if single or all(tok in common for tok in query_toks):
        # Palavra solta (ou só o prefixo da organização) nunca resolve: pergunta.
        return Match(MATCH_CONFIRM if len(unique) == 1 else MATCH_AMBIGUOUS, LAYER_TOKENS, unique[:MAX_OPTIONS], 1.0)
    return _decide_tie(LAYER_TOKENS, unique)


def _without_common(text: str, common: frozenset[str]) -> str:
    """O texto sem o prefixo da organização (o que o falante realmente diz); igual ao original se nada sobrar."""
    rest = [tok for tok in tokens(text) if tok not in common]
    return " ".join(rest) if rest else text


def _entry_score(query: str, entry: Entry, common: frozenset[str]) -> float:
    """Melhor similaridade do texto falado com os nomes do projeto, sempre sem o prefixo comum dos dois lados."""
    return max(score(query, _without_common(name, common)) for name in entry.names)


def _match_fuzzy(query: str, entries: Sequence[Entry], common: frozenset[str]) -> Match:
    spoken = _without_common(query, common)
    ranked = sorted(
        ((_entry_score(spoken, entry, common), index, entry.key) for index, entry in enumerate(entries)),
        key=lambda item: (-item[0], item[1]),
    )
    if not ranked or ranked[0][0] < ASK_SCORE:
        return NO_MATCH
    best = ranked[0][0]
    second = ranked[1][0] if len(ranked) > 1 else 0.0
    if best >= RESOLVE_SCORE and best - second >= MARGIN:
        return Match(MATCH_RESOLVED, LAYER_FUZZY, (ranked[0][2],), best)
    options = tuple(key for value, _index, key in ranked[:MAX_OPTIONS] if value >= ASK_SCORE)
    return Match(MATCH_CONFIRM, LAYER_FUZZY, options, best)


def match(query: str, entries: Sequence[Entry]) -> Match:
    """Resolve o nome falado entre os projetos candidatos. A ordem de `entries` desempata (mais recente primeiro)."""
    if not entries or not compact(query):
        return NO_MATCH
    exact = _match_exact(query, entries)
    if exact is not None:
        return exact
    common = common_tokens(entries)
    by_tokens = _match_tokens(query, entries, common)
    if by_tokens is not None:
        return by_tokens
    return _match_fuzzy(query, entries, common)
