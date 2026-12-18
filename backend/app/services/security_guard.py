"""SecurityGuard (Sentinela) — ver docs/specs/05-security.md.

No MVP o sistema apenas *sugere* ações. Este guard inspeciona o texto das
ações sugeridas e marca como bloqueadas as que contêm padrões destrutivos
ou sensíveis, anexando a mensagem padrão de bloqueio.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

BLOCK_MESSAGE = (
    "Ação bloqueada por segurança. Esta operação pode alterar dados ou expor "
    "informação sensível. Confirme explicitamente se deseja continuar."
)

# Padrões proibidos sem confirmação (SECURITY.md). Case-insensitive.
FORBIDDEN_PATTERNS: list[str] = [
    r"\brm\s+-rf\b",
    r"\bgit\s+reset\s+--hard\b",
    r"\bgit\s+clean\s+-fd\b",
    r"\bgit\s+push\b",
    r"\bgit\s+commit\b",
    r"\bdocker\s+system\s+prune\b",
    r"\bmigrate:fresh\b",
    r"\bdrop\s+database\b",
    r"\bdrop\s+table\b",
    r"\btruncate\b",
    r"\bdeploy\b",
    r"\bapagar\s+(arquivo|diret[óo]rio|banco)\b",
    r"\benviar\s+(mensagem|e-?mail)\s+(para|ao)\s+cliente\b",
    r"\bpublicar\s+post\b",
    r"\b(realizar|fazer)\s+pagamento\b",
    r"\bcoletar\s+(cookies?|senhas?)\b",
    r"\bsalvar\s+senhas?\b",
    r"\bburlar\s+(login|mfa|captcha)\b",
    r"\bscraping\b",
    r"(?<!\w)\.env\b",
]

_COMPILED = [re.compile(p, re.IGNORECASE) for p in FORBIDDEN_PATTERNS]


@dataclass
class ReviewedAction:
    text: str
    blocked: bool
    reason: str | None = None


@dataclass
class ReviewResult:
    actions: list[ReviewedAction]

    @property
    def has_block(self) -> bool:
        return any(a.blocked for a in self.actions)


def _is_forbidden(text: str) -> bool:
    return any(rx.search(text) for rx in _COMPILED)


def review(suggested_actions: list[str]) -> ReviewResult:
    reviewed = [
        ReviewedAction(
            text=a,
            blocked=_is_forbidden(a),
            reason=BLOCK_MESSAGE if _is_forbidden(a) else None,
        )
        for a in suggested_actions
    ]
    return ReviewResult(actions=reviewed)
