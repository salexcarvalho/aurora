"""Agent registry — monta contexto, chama o LLM por agente e normaliza a saída.

Ver docs/specs/03-agents.md e 04-briefing-engine.md.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import get_settings
from app.services import agent_manifests, llm

_settings = get_settings()
logger = logging.getLogger(__name__)

VALID_STATUS = {"OK", "Atenção", "Crítico", "Pendente"}

# Itens (projetos, tarefas, metas, memórias) e caracteres do contexto na conversa de voz.
CHAT_CONTEXT_LIMITS = (4, 6, 3, 4)
CHAT_CONTEXT_MAX_CHARS = 2800

# Resposta canônica quando o agente não tem nada na própria área.
# Usada também pelo detector de similaridade para ignorar coincidência legítima.
NO_CONTENT_MESSAGE = "Não possuo nada para acrescentar na minha área no momento."


class _ContextLimits(NamedTuple):
    projects: int
    tasks: int
    goals: int
    memories: int
    max_chars: int


def _context_limits(compact: bool) -> _ContextLimits:
    limits = _ContextLimits(
        _settings.prompt_context_project_limit,
        _settings.prompt_context_task_limit,
        _settings.prompt_context_goal_limit,
        _settings.prompt_context_memory_limit,
        _settings.prompt_context_max_chars,
    )
    if not compact:
        return limits
    caps = (*CHAT_CONTEXT_LIMITS, CHAT_CONTEXT_MAX_CHARS)
    return _ContextLimits(*(min(a, b) for a, b in zip(limits, caps, strict=True)))


@dataclass
class DayContext:
    today: str
    projects: list[dict] = field(default_factory=list)
    open_tasks: list[dict] = field(default_factory=list)
    goals: list[dict] = field(default_factory=list)
    memories: list[dict] = field(default_factory=list)

    def as_text(self, compact: bool = False) -> str:
        """Texto do contexto. `compact` (conversa de voz) corta itens e caracteres: menos tokens, menos latência."""
        lim = _context_limits(compact)

        def priority_value(value: str | None) -> int:
            return {"high": 0, "medium": 1, "low": 2}.get(value or "", 3)

        def limited(items: list[dict], limit: int, key):
            ordered = sorted(items, key=key)
            visible = ordered[:limit]
            suffix = (
                f"\n- ... mais {len(ordered) - limit} item(ns) omitidos por orçamento de contexto"
                if len(ordered) > limit
                else ""
            )
            return visible, suffix

        projects, projects_suffix = limited(
            self.projects,
            lim.projects,
            lambda p: (priority_value(p.get("priority")), p.get("name", "")),
        )
        tasks, tasks_suffix = limited(
            self.open_tasks,
            lim.tasks,
            lambda t: (priority_value(t.get("priority")), t.get("end_date", ""), t.get("title", "")),
        )
        goals = self.goals[: lim.goals]
        goals_suffix = (
            f"\n- ... mais {len(self.goals) - len(goals)} meta(s) omitidas por orçamento de contexto"
            if len(self.goals) > len(goals)
            else ""
        )
        memories = sorted(
            self.memories,
            key=lambda m: (-float(m.get("score", 0)), -int(m.get("importance", 3))),
        )[: lim.memories]
        memories_suffix = (
            f"\n- ... mais {len(self.memories) - len(memories)} memória(s) omitidas por orçamento de contexto"
            if len(self.memories) > len(memories)
            else ""
        )
        proj = (
            "\n".join(
                f"- {p['name']} [{p['priority']}/{p['status']}] → {p.get('next_action') or 'sem próxima ação'}"
                for p in projects
            )
            or "- (nenhum)"
        )
        proj += projects_suffix
        tasks = (
            "\n".join(f"- [{t['priority']}] {t['title']} ({t.get('project_name') or 'sem projeto'})" for t in tasks)
            or "- (nenhuma)"
        )
        tasks += tasks_suffix
        goals_text = "\n".join(f"- {g.get('name')}: {g.get('description', '')}" for g in goals) or "- (nenhuma)"
        goals_text += goals_suffix
        memories = (
            "\n".join(
                f"- [{m.get('memory_type', 'agent')}/{m.get('importance', 3)}] {m.get('content', '')}" for m in memories
            )
            or "- (nenhuma)"
        )
        memories += memories_suffix
        text = (
            f"Data: {self.today}\n\n"
            f"Projetos:\n{proj}\n\n"
            f"Tarefas abertas:\n{tasks}\n\n"
            f"Metas:\n{goals_text}\n\n"
            f"Memórias relevantes:\n{memories}\n"
        )
        budget = lim.max_chars
        if len(text) <= budget:
            return text
        return text[: budget - 120].rstrip() + (
            "\n\n[Contexto truncado por orçamento de performance; itens de maior prioridade foram preservados.]\n"
        )


@dataclass
class AgentResult:
    agent_id: str
    status: str
    summary: str
    suggested_actions: list[str]
    duration_ms: int | None = None
    error_type: str | None = None


class AgentOutputPayload(BaseModel):
    """Contrato estrutural aceito de qualquer provedor de LLM."""

    model_config = ConfigDict(extra="forbid")
    status: Literal["OK", "Atenção", "Crítico", "Pendente"]
    summary: str = Field(min_length=1, max_length=1200)
    suggested_actions: list[str] = Field(default_factory=list, max_length=5)


# Ações que o cockpit executa de fato (frontend `voiceIntents` + `/api/automations/*`) ANTES de o pedido
# chegar ao LLM. O backend não executa nada no host: se um pedido de ação chegar até aqui, não foi executado.
CHAT_CAPABILITIES = (
    "CAPACIDADES DO COCKPIT (executadas pelo frontend antes de você, nunca por você): abrir o navegador, "
    "novas abas ou janelas, sites e pesquisas; abrir o VS Code; ler e descrever a tela; abrir telas e "
    "ferramentas do cockpit; criar, concluir e priorizar tarefas; consultar agenda, e-mails importantes e "
    "notícias; abrir um projeto no Claude Code ou Codex (com aprovação). Você não tem ferramenta que "
    "execute essas ações."
)

CHAT_RULE = (
    "Esta é uma CONVERSA direta por voz. Regras obrigatórias:\n"
    "1. Responda à mensagem atual; ela tem prioridade sobre qualquer assunto anterior.\n"
    "2. 'summary' com 1 a 2 frases curtas, sem listas, sem iniciar com seu nome.\n"
    "3. Se o pedido for uma ação das CAPACIDADES DO COCKPIT, ela chegou até você sem ter sido executada: "
    "diga em UMA frase que não conseguiu executar daqui e sugira repetir o comando direto. NUNCA confirme "
    "como se tivesse feito ('Abrindo...', 'Pronto'). Não peça detalhes que o pedido já traz.\n"
    "4. Só recuse o que de fato não existe (apagar arquivos, push, deploy, envio sem aprovação), com o motivo "
    "em uma frase e uma alternativa.\n"
    "5. Consultas e registros você faz direto, sem perguntar antes; pergunte só antes de escrita sensível "
    "(push, merge, deploy, apagar). E-mail (Gmail/Outlook): só leitura, e só fale disso se pedirem. "
    "Se o contexto trouxer o bloco de e-mails, use-o; se ele disser que não há conta conectada, diga isso "
    "em uma frase; sem bloco, não afirme nada sobre a conexão. Nunca envie, responda, arquive ou apague e-mail.\n"
    "6. Não fale de tarefas ou pendências a menos que perguntem; não repita o que já foi dito; "
    "não termine sempre com a mesma frase.\n"
    "7. Use o contexto (projetos, tarefas, metas) só se for relevante ao pedido.\n"
)

# Voz: respostas de 1-2 frases. O teto baixo evita o modelo "divagar" e corta segundos de geração.
CHAT_MAX_TOKENS = 220
CHAT_HISTORY_TURNS = 6
CHAT_HISTORY_TURN_CHARS = 280
CHAT_JSON_FORMAT = (
    "Responda SOMENTE com JSON válido:\n"
    '{ "status": "OK|Atenção|Crítico|Pendente", "summary": "...", "suggested_actions": [] }'
)


def _max_tokens(manifest_limit: int, *, chat: bool, targeted: bool) -> int:
    if chat:
        return min(manifest_limit, CHAT_MAX_TOKENS)
    return min(manifest_limit, 500 if targeted else 800)


def _lap(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _effective_system(system_prompt: str, manifest, chat: bool, tool_context: str) -> str:
    """Prompt de sistema. Em conversa, contrato enxuto + capacidades reais (sem 'fora de escopo')."""
    contract = f"{manifest.chat_contract()}\n\n{CHAT_CAPABILITIES}" if chat else manifest.prompt_contract()
    system = f"{system_prompt}\n\n{contract}"
    return f"{system}\n\n{tool_context}" if tool_context else system


def _format_history(history: list[dict] | None, *, compact: bool = False) -> str:
    if not history:
        return ""
    items = history[-CHAT_HISTORY_TURNS:] if compact else history
    limit = CHAT_HISTORY_TURN_CHARS if compact else None
    lines = "\n".join(
        f"- {'Usuário' if h.get('role') == 'user' else 'Você'}: {str(h.get('text', ''))[:limit]}" for h in items
    )
    return f"Conversa recente (para não repetir o que já foi dito):\n{lines}\n\n"


def _build_user_message(
    ctx: DayContext,
    command: str | None = None,
    targeted: bool = False,
    chat: bool = False,
    history: list[dict] | None = None,
    role: str | None = None,
) -> str:
    command_text = f"Pedido do usuário: {command}\n\n" if command else ""
    if chat:
        return (
            _format_history(history, compact=True)
            + command_text
            + f"{ctx.as_text(compact=True)}\n"
            + CHAT_RULE
            + CHAT_JSON_FORMAT
        )
    area_line = f"Sua área de atuação: {role}. " if role else ""
    targeted_rule = (
        "Este é um atendimento DIRETO a você, um único agente. "
        f"{area_line}Regras obrigatórias:\n"
        "1. NUNCA inicie a resposta com seu nome (ex: 'Eco:', 'Eu sou...'). Vá direto ao ponto.\n"
        "2. Comente SOMENTE a sua área de atuação, usando APENAS os dados do contexto acima "
        "(já filtrados para você). NÃO comente áreas, projetos ou tarefas de outros agentes.\n"
        "3. Se o usuário perguntou sobre tarefas: liste as tarefas da seção 'Tarefas abertas'. "
        f"Se a lista estiver vazia, responda apenas: '{NO_CONTENT_MESSAGE}'\n"
        "4. Se o contexto acima não tiver tarefas, projetos nem metas, responda apenas: "
        f"'{NO_CONTENT_MESSAGE}' Não invente atividades nem recomendações genéricas.\n"
        "5. Se um evento afetar também outra área, explique o impacto sob a perspectiva da SUA "
        "especialidade — não repita a análise de outro agente.\n"
        "6. Priorize fatos: status, riscos, bloqueios e próximo passo. Máximo 2 frases no campo "
        "'summary'. Não mencione outros agentes nem explique como o sistema funciona.\n"
        if targeted
        else (
            "Analise o contexto completo (projetos, tarefas, metas) e forneça seu relatório de status.\n"
            "NUNCA inicie o summary com seu nome. Vá direto ao ponto.\n"
            "Se não houver nada específico para você, diga isso claramente no summary.\n"
        )
    )
    return (
        command_text + f"{ctx.as_text()}\n" + targeted_rule + "Responda SOMENTE com JSON válido:\n"
        '{ "status": "OK|Atenção|Crítico|Pendente", "summary": "...", '
        '"suggested_actions": ["...", "...", "..."] }'
    )


def _extract_json(text: str) -> dict | None:
    """Tenta extrair o primeiro objeto JSON do texto."""
    text = text.strip()
    # bloco markdown ```json ... ```
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    candidate = fence.group(1) if fence else None
    if candidate is None:
        brace = re.search(r"\{.*\}", text, re.DOTALL)
        candidate = brace.group(0) if brace else None
    if candidate is None:
        return None
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        return None


# Resumo devolvido quando o provider de LLM falha. É uma falha de
# infraestrutura, não um achado de domínio: `briefing._consolidate` filtra por
# esta constante para não promover o incidente a prioridade do dia.
LLM_FAILURE_SUMMARY = "Falha ao consultar o agente (LLM indisponível)."


def _normalize(agent_id: str, raw: dict | None) -> AgentResult:
    if not raw:
        return AgentResult(agent_id, "Pendente", "Resposta não pôde ser interpretada.", [])
    try:
        payload = AgentOutputPayload.model_validate(raw)
    except ValidationError:
        return AgentResult(agent_id, "Pendente", "Resposta não respeitou o contrato estruturado.", [])
    manifest = agent_manifests.manifest_for(agent_id)
    actions = [
        action.strip()[: _settings.agent_action_max_chars] for action in payload.suggested_actions if action.strip()
    ][: manifest.max_actions]
    return AgentResult(
        agent_id,
        payload.status,
        payload.summary.strip()[: _settings.agent_summary_max_chars],
        actions,
    )


def _degraded_targeted(agent_id: str, name: str, ctx: DayContext) -> AgentResult:
    """Status direcionado sem LLM: relata apenas as tarefas reais do escopo."""
    if not ctx.open_tasks:
        return AgentResult(agent_id, "OK", NO_CONTENT_MESSAGE, [])
    tasks = sorted(
        ctx.open_tasks,
        key=lambda t: {"high": 0, "medium": 1, "low": 2}.get(t["priority"], 3),
    )
    top = tasks[0]
    return AgentResult(
        agent_id,
        "Atenção" if top["priority"] == "high" else "OK",
        f"{name}: minha próxima tarefa é {top['title']}.",
        [top["title"]],
    )


def _degraded_result(
    agent_id: str,
    name: str,
    role: str,
    ctx: DayContext,
    targeted: bool = False,
    chat: bool = False,
) -> AgentResult:
    """Resposta determinística sem LLM (ADR 0003 / Spec 04)."""
    if chat:
        # Conversa sem LLM: ser honesto sobre a limitação, sem inventar nem
        # responder com status de tarefas que ninguém pediu.
        return AgentResult(
            agent_id,
            "OK",
            "Estou em modo limitado, sem LLM para conversar. "
            "Posso executar comandos: abrir aplicativos, abrir sites e ler a tela.",
            [],
        )
    if targeted:
        return _degraded_targeted(agent_id, name, ctx)

    top = sorted(ctx.projects, key=lambda p: {"high": 0, "medium": 1, "low": 2}.get(p["priority"], 3))
    focus = top[0]["name"] if top else "seus projetos"
    n_proj = len(ctx.projects)
    n_tasks = len(ctx.open_tasks)
    summary = f"{role}: {n_proj} projeto(s) ativo(s), {n_tasks} tarefa(s) aberta(s). Foco sugerido: {focus}."
    actions = [
        f"Revisar {focus}",
        "Priorizar tarefas de prioridade high",
        "Atualizar a próxima ação dos projetos ativos",
    ]
    return AgentResult(agent_id, "OK", summary, actions)


def degraded_result(
    *,
    agent_id: str,
    name: str,
    role: str,
    ctx: DayContext,
    targeted: bool = False,
    chat: bool = False,
) -> AgentResult:
    """API pública para turnos deliberadamente fora do orçamento de LLM."""
    return _degraded_result(agent_id, name, role, ctx, targeted, chat)


async def run_agent(
    *,
    agent_id: str,
    name: str,
    role: str,
    system_prompt: str,
    ctx: DayContext,
    command: str | None = None,
    targeted: bool = False,
    chat: bool = False,
    history: list[dict] | None = None,
    tool_context: str = "",
    force_degraded: bool = False,
    on_stream_event: Callable[[str, dict], Awaitable[None]] | None = None,
) -> AgentResult:
    """Executa um agente. Em erro ou modo degradado, cai para template.

    chat=True: conversa direcionada — prompt prioriza a mensagem atual, proíbe
    relatório de tarefas não solicitado e recebe a conversa recente para não
    repetir o que já foi dito.

    tool_context: domain-specific context string from agent_tools.build_tool_context().
    Appended to system_prompt before LLM call to give agent real capabilities.
    """
    if force_degraded or not llm.llm_enabled():
        return _degraded_result(agent_id, name, role, ctx, targeted, chat)
    manifest = agent_manifests.manifest_for(agent_id)
    timings: dict[str, int] = {}
    stage = time.perf_counter()
    effective_system = _effective_system(system_prompt, manifest, chat, tool_context)
    user_message = _build_user_message(ctx, command, targeted, chat, history, role)
    timings["prompt_ms"] = _lap(stage)
    try:
        completion_kwargs = {
            "system": effective_system,
            "user": user_message,
            "model": _settings.active_agent_model,
            "max_tokens": _max_tokens(manifest.max_output_tokens, chat=chat, targeted=targeted),
            # O orquestrador conversando é papel de chief, não de especialista.
            # A distinção permite rotear só a conversa para outro provedor (por
            # exemplo o CLI autenticado) sem arrastar os 15 turnos de agente.
            "model_role": "chief" if (chat and agent_id == "aurora") else "agent",
        }
        # Mantém compatibilidade com adaptadores/test doubles anteriores. O
        # callback só faz parte da chamada quando há um consumidor de stream.
        if on_stream_event is not None:
            completion_kwargs["on_stream_event"] = on_stream_event
            if chat:
                completion_kwargs["strategy"] = _settings.llm_voice_routing_strategy
        stage = time.perf_counter()
        text = await llm.complete(
            **completion_kwargs,
        )
        timings["llm_ms"] = _lap(stage)
    except llm.LLMUnavailable:
        return AgentResult(agent_id, "Pendente", LLM_FAILURE_SUMMARY, [])
    stage = time.perf_counter()
    result = _normalize(agent_id, _extract_json(text))
    timings["post_ms"] = _lap(stage)
    if chat:
        logger.info(
            "agent_chat_timing agent=%s prompt_chars=%d prompt_ms=%d llm_ms=%d post_ms=%d",
            agent_id,
            len(effective_system) + len(user_message),
            timings["prompt_ms"],
            timings["llm_ms"],
            timings["post_ms"],
        )
    return result
