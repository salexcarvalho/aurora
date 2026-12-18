#!/usr/bin/env python3
"""Fase 0 do Estudio de Prompt: gera e valida URIs vscode://anthropic.claude-code/open.

Nao abre o VS Code: so gera as URIs, valida o round-trip de encoding (Python e,
se houver, Node URLSearchParams, que e o parser usado pela extensao), confere o
limite de 7000 caracteres e a ausencia de segredos, e imprime o comando
`code --open-url '<uri>'` para teste manual. Saida completa em .claude/tmp/estudio-poc/.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

OUT_DIR = Path(__file__).resolve().parents[3] / ".claude" / "tmp" / "estudio-poc"
BASE = "vscode://anthropic.claude-code/open"
MAX_PROMPT_CHARS = 7000
# Heuristica simples de segredo (a producao reutiliza o security_guard).
SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|Bearer\s+[A-Za-z0-9._-]{16,}|AKIA[0-9A-Z]{16}|"
    r"(?i:password|senha|token|secret)\s*[:=]\s*\S+)"
)

EXEMPLO = (
    "Objetivo: adicionar o botao \"Exportar CSV\" na tela de historico de briefings.\n"
    "Criterios de aceite:\n- 403 sem permissao\n- CSV com acentos (ação, coração) & aspas 'simples'\n"
    "- 100% dos testes: pytest -q && npm run test  # sem regressao\n"
    "Obs.: URL de exemplo https://exemplo.invalid/a?b=1&c=2+3#x"
)
CORP_ID = "12345"
CORP_CTX = (
    "Contexto do desenvolvedor (preparado pela Aurora, revisado e aprovado pelo usuário):\n"
    "Objetivo: corrigir o filtro por periodo na listagem de atendimentos.\n"
    "Restricoes: nao alterar migracoes; manter a API publica.\n[DUVIDA] o periodo e em UTC?"
)


class UriError(ValueError):
    """Prompt invalido para a URI (limite ou segredo)."""


def build_uri(prompt: str) -> str:
    if len(prompt) > MAX_PROMPT_CHARS:
        raise UriError(f"prompt com {len(prompt)} chars (> {MAX_PROMPT_CHARS})")
    if SECRET_RE.search(prompt):
        raise UriError("possivel segredo no prompt")
    return f"{BASE}?prompt={quote(prompt, safe='')}"


def corp_message(us_id: str, context: str) -> str:
    if not re.fullmatch(r"\d{1,9}", us_id):
        raise UriError("ID da US invalido")
    return f"/corp-work-item {us_id}\n\n{context}"


def roundtrip_python(uri: str) -> str:
    return parse_qs(urlsplit(uri).query, keep_blank_values=True)["prompt"][0]


def roundtrip_node(uri: str) -> str | None:
    node = shutil.which("node")
    if node is None:
        return None
    script = "process.stdout.write(new URLSearchParams(new URL(process.argv[1]).search).get('prompt'))"
    proc = subprocess.run(  # argv fixo, sem shell
        [node, "-e", script, uri], capture_output=True, text=True, check=False, timeout=15
    )
    return proc.stdout if proc.returncode == 0 else None


def check_case(name: str, prompt: str) -> dict:
    uri = build_uri(prompt)
    py_ok = roundtrip_python(uri) == prompt
    node_out = roundtrip_node(uri)
    return {
        "case": name, "chars": len(prompt), "uri_len": len(uri), "python_roundtrip": py_ok,
        "node_urlsearchparams_roundtrip": None if node_out is None else node_out == prompt,
        "uri": uri, "command": f"code --open-url '{uri}'",
    }


def limit_cases() -> list[dict]:
    results = []
    worst = "ã" * MAX_PROMPT_CHARS  # pior caso: 6 bytes por caractere na URI
    results.append(check_case("limite_7000_acentuado", worst))
    try:
        build_uri("x" * (MAX_PROMPT_CHARS + 1))
        results.append({"case": "7001_chars", "rejected": False})
    except UriError as exc:
        results.append({"case": "7001_chars", "rejected": True, "reason": str(exc)})
    try:
        build_uri("use a chave sk-abcdefghijklmnopqrstuvwxyz123456 aqui")
        results.append({"case": "segredo", "rejected": False})
    except UriError as exc:
        results.append({"case": "segredo", "rejected": True, "reason": str(exc)})
    return results


def main() -> int:
    cases = [
        check_case("exemplo_comum", EXEMPLO),
        check_case("corp_12345", corp_message(CORP_ID, CORP_CTX)),
        *limit_cases(),
    ]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "uris.json").write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    failed = False
    for c in cases:
        slim = {k: v for k, v in c.items() if k not in ("uri", "command")}
        sys.stdout.write(json.dumps(slim, ensure_ascii=False) + "\n")
        if c.get("python_roundtrip") is False or c.get("node_urlsearchparams_roundtrip") is False:
            failed = True
        if c.get("rejected") is False:
            failed = True
    for c in cases[:2]:
        sys.stdout.write(f"\n# {c['case']}\n{c['command']}\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
