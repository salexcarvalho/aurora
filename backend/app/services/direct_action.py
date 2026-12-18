"""Ação direta da Aurora: pedidos simples que ela executa sozinha, sem delegar.

Política de roteamento (specs/features/aurora-acao-direta.spec.md):
1. comando simples com ferramenta própria da Aurora (abrir navegador/site/app) -> ação direta;
2. delegação só para especialista cuja ferramenta cobre a ação (``DomainTool.side_effect``);
3. pedido explícito a um agente é sempre respeitado (tratado em ``chief_agent.select_agents``).

Tudo determinístico: nenhuma chamada de LLM e nenhum texto do usuário é logado.
"""

from __future__ import annotations

import re
import unicodedata

from app.services import agent_tools

# Requisito de capacidade: a ação toca o host/navegador do usuário.
HOST_OPEN = "host_open"

_OPEN_VERBS = frozenset(
    {
        "abre",
        "abra",
        "abrir",
        "abri",
        "inicia",
        "inicie",
        "iniciar",
        "liga",
        "ligue",
        "ligar",
        "lanca",
        "lance",
        "lancar",
        "executa",
        "execute",
        "executar",
        "acessa",
        "acesse",
        "acessar",
    }
)
_OPEN_TARGETS = frozenset(
    {
        "navegador",
        "browser",
        "chrome",
        "firefox",
        "edge",
        "vscode",
        "youtube",
        "google",
        "gmail",
        "github",
        "spotify",
        "whatsapp",
        "site",
        "aplicativo",
        "app",
        "programa",
        "pagina",
    }
)
# Verbo de análise junto do alvo ("abre o app e revisa a arquitetura") pede especialista.
_ANALYSIS_VERBS = frozenset(
    {
        "analisa",
        "analise",
        "analisar",
        "audita",
        "auditar",
        "avalia",
        "avaliar",
        "revisa",
        "revise",
        "revisar",
        "diagnostica",
        "diagnosticar",
        "corrige",
        "corrigir",
    }
)
_TARGET_PHRASES = ("vs code", "visual studio code")
_URL_TOKEN = re.compile(r"(?:https?://)?(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?")
_WORD = re.compile(r"[a-z0-9.:/_-]+")


def _plain(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value.lower())
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _has_target(tokens: list[str], text: str) -> bool:
    if any(phrase in text for phrase in _TARGET_PHRASES):
        return True
    return any(token in _OPEN_TARGETS or _URL_TOKEN.fullmatch(token) for token in tokens)


def required_capability(command: str | None) -> str | None:
    """Retorna o requisito de execução do comando ou ``None`` quando é conversa/análise."""
    text = _plain(command or "")
    tokens = [token.rstrip(".:") for token in _WORD.findall(text)]
    if not tokens or not _OPEN_VERBS.intersection(tokens) or _ANALYSIS_VERBS.intersection(tokens):
        return None
    return HOST_OPEN if _has_target(tokens, text) else None


def can_execute(agent_id: str, requirement: str | None) -> bool:
    """Especialista só executa se alguma ferramenta dele declara o efeito exigido."""
    if requirement is None:
        return True
    return any(tool.side_effect == requirement for tool in agent_tools.tools_for_agent(agent_id))


def executors(requirement: str | None, agent_ids: list[str]) -> list[str]:
    """Filtra, preservando a ordem, os agentes capazes de executar o requisito."""
    return [agent_id for agent_id in agent_ids if can_execute(agent_id, requirement)]
