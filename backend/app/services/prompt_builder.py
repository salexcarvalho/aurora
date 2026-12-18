"""Prompt Builder — ver docs/specs/06-prompt-builder.md.

Gera prompts técnicos para Codex ou Claude Code no formato fixo.
"""

from __future__ import annotations

from app.schemas import PromptRequest

# Regras de segurança sempre incluídas (Spec 05 / 06).
SECURITY_RULES = [
    "Não executar ações destrutivas (rm -rf, drop/truncate, reset --hard).",
    "Não fazer commit, push ou deploy sem confirmação explícita.",
    "Não coletar senhas, cookies, tokens ou alterar .env.",
    "Seguir: observar → analisar → sugerir → confirmar → executar → registrar.",
]

PREAMBLE = {
    "codex": "# Codex Task\nGere as alterações como diffs objetivos.\n",
    "claude-code": (
        "Você é um Senior Full Stack Engineer usando o Claude Code.\n"
        "Use ferramentas para ler/editar arquivos e verifique cada etapa.\n"
    ),
}


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {i}" for i in items)


def build_prompt(target: str, req: PromptRequest) -> str:
    parts: list[str] = []
    parts.append(PREAMBLE.get(target, "").rstrip())

    parts.append(f"# Contexto\n{req.contexto.strip()}")
    parts.append(f"# Objetivo\n{req.objetivo.strip()}")

    if req.arquivos:
        parts.append(f"# Arquivos a analisar\n{_bullets(req.arquivos)}")

    regras = list(req.regras) + SECURITY_RULES
    parts.append(f"# Regras\n{_bullets(regras)}")

    if req.plano:
        parts.append(f"# Plano de implementação\n{req.plano.strip()}")
    if req.criterios_aceite:
        parts.append(f"# Critérios de aceite\n{req.criterios_aceite.strip()}")
    if req.testes:
        parts.append(f"# Testes\n{req.testes.strip()}")
    if req.como_validar:
        parts.append(f"# Como validar\n{req.como_validar.strip()}")

    return "\n\n".join(p for p in parts if p).strip() + "\n"
