"""Lógica pura (sem subprocess) da execução via Orca: validação, parse e inferência de estado.

Usada por `orca_host` (lado host, roda `orca-ide`/`git`) e testável sem nenhum binário.

Escopo desta fase: só criar worktree nova + ler estado. Fica FORA (não expor): enviar
texto ao terminal, remover worktree, push e merge.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BRANCH_PREFIX = "aurora/"
ALLOWED_EFFORTS = ("low", "medium", "high")
MAX_PROMPT_CHARS = 20_000
TAIL_LINES = 30
TAIL_LINE_MAX_CHARS = 300
MAX_DIRTY_FILES = 20

STATE_RUNNING = "running"
STATE_IDLE_DONE = "idle_done"
STATE_ASKING = "asking"
STATE_ERROR = "error"
STATE_UNKNOWN = "unknown"

# Estados crus do agente no `worktree ps` (agents[].state).
_AGENT_RUNNING = {"working", "running", "busy", "thinking"}
_AGENT_DONE = {"done", "idle", "completed", "finished"}
_AGENT_ASKING = {"blocked", "waiting", "needs_input", "asking", "permission"}
_AGENT_ERROR = {"error", "failed", "crashed"}

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$")
_BRANCH_BODY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,119}$")
_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,119}$")

# Chaves do JSON do orca-ide e das linhas de sessão (evita literal repetido).
K_RESULT = "result"
K_BRANCH = "branch"
K_WORKTREES = "worktrees"
K_DISPLAY_NAME = "displayName"
K_WORKTREE_PATH = "worktreePath"
K_TERMINALS = "terminals"
K_PROJECT = "project"
K_WORKTREE = "worktree"
K_STATE = "state"
K_AGENTS = "agents"
K_PATH_KEY = "path_key"

STATUS_BAD_REQUEST = 400
STATUS_FORBIDDEN = 403


@dataclass(frozen=True)
class ValidationIssue:
    """Um problema de validação do dispatch com o HTTP status correspondente."""

    status: int
    message: str


_PATH_KEY_CHARS = 16


def path_key(path: object, *, resolve: bool = False) -> str | None:
    """Impressão digital curta de um caminho de worktree (nunca o caminho em si).

    O host resolve o caminho real (`resolve=True`) e manda só esta chave; o backend calcula a mesma chave sobre os
    caminhos canônicos do banco e liga a sessão ao projeto sem que o caminho absoluto chegue ao LLM nem a log.
    """
    if not isinstance(path, str) or not path.strip():
        return None
    text = os.path.realpath(path) if resolve else os.path.normpath(path)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:_PATH_KEY_CHARS]


def _same_path(a: str, b: str) -> bool:
    try:
        return Path(a).expanduser().resolve() == Path(b).expanduser().resolve()
    except (OSError, RuntimeError):
        return False


def find_project(repo_path: str, projects: Iterable[Any]) -> Any | None:
    """Projeto do catálogo cujo `path` é o `repo_path` (caminho resolvido/expanduser)."""
    if not repo_path or not repo_path.strip():
        return None
    for project in projects:
        path = getattr(project, "path", None)
        if path and _same_path(repo_path, path):
            return project
    return None


def is_aurora_branch(branch: object) -> bool:
    """Branch válida para a Aurora: prefixo `aurora/` + nome seguro, sem `..`/`//`/`.lock`."""
    if not isinstance(branch, str) or not branch.startswith(BRANCH_PREFIX):
        return False
    body = branch[len(BRANCH_PREFIX) :]
    if not _BRANCH_BODY_RE.fullmatch(body):
        return False
    return ".." not in body and "//" not in body and not body.endswith((".lock", "/", "."))


def _field_issues(payload: Mapping[str, Any]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []

    def bad(message: str) -> None:
        issues.append(ValidationIssue(STATUS_BAD_REQUEST, message))

    name = payload.get("name")
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        bad("name inválido (use letras, números, ponto, hífen ou sublinhado; até 80 caracteres).")
    base = payload.get("base_branch")
    if not isinstance(base, str) or not _REF_RE.fullmatch(base) or ".." in base:
        bad("base_branch inválida.")
    if not is_aurora_branch(payload.get(K_BRANCH)):
        bad(f"branch deve começar com '{BRANCH_PREFIX}' e ter nome seguro.")
    model = payload.get("model")
    if not isinstance(model, str) or not _MODEL_RE.fullmatch(model):
        bad("model inválido.")
    if payload.get("effort") not in ALLOWED_EFFORTS:
        bad(f"effort deve ser um de: {', '.join(ALLOWED_EFFORTS)}.")
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        bad("prompt é obrigatório.")
    elif len(prompt) > MAX_PROMPT_CHARS:
        bad(f"prompt excede {MAX_PROMPT_CHARS} caracteres.")
    return issues


def validate_dispatch(payload: Mapping[str, Any], projects: Iterable[Any]) -> list[ValidationIssue]:
    """Valida o corpo do dispatch. Lista vazia = ok.

    403: repo fora do catálogo ou projeto `restricted`. 400: demais campos inválidos.
    """
    repo_path = payload.get("repo_path")
    if not isinstance(repo_path, str) or not repo_path.strip():
        return [ValidationIssue(STATUS_BAD_REQUEST, "repo_path é obrigatório.")]
    project = find_project(repo_path, projects)
    if project is None:
        return [ValidationIssue(STATUS_FORBIDDEN, "repo_path não pertence a nenhum projeto do catálogo.")]
    if getattr(project, "risk", "normal") == "restricted":
        return [ValidationIssue(STATUS_FORBIDDEN, "Projeto restrito: execução via Orca recusada.")]
    return _field_issues(payload)


def issues_status(issues: list[ValidationIssue]) -> int:
    """Status HTTP agregado: 403 prevalece sobre 400."""
    return max((issue.status for issue in issues), default=STATUS_BAD_REQUEST)


def issues_message(issues: list[ValidationIssue]) -> str:
    return " ".join(issue.message for issue in issues)


# --------------------------------------------------------------------------- #
# Parse do JSON do orca-ide (tolerante a campos ausentes)
# --------------------------------------------------------------------------- #


def _result_of(payload: object) -> dict | None:
    """`payload.result` quando é um objeto; senão None (o chamador decide se isso é erro)."""
    result = payload.get(K_RESULT) if isinstance(payload, dict) else None
    return result if isinstance(result, dict) else None


def _result_list(payload: object, key: str) -> list | None:
    """`payload.result[key]` quando é lista; senão None."""
    result = _result_of(payload)
    value = result.get(key) if result is not None else None
    return value if isinstance(value, list) else None


def worktree_rows(ps_json: object) -> list[dict]:
    """Linhas de `worktree ps --json` (result.worktrees)."""
    rows = _result_list(ps_json, K_WORKTREES)
    return [row for row in rows if isinstance(row, dict)] if rows is not None else []


def short_branch(branch: object) -> str | None:
    """`refs/heads/x/y` -> `x/y`."""
    if not isinstance(branch, str) or not branch:
        return None
    return branch.removeprefix("refs/heads/")


def find_duplicate(rows: Iterable[Mapping[str, Any]], *, name: str, branch: str) -> dict | None:
    """Worktree existente com o mesmo nome (displayName, sem caixa) ou a mesma branch."""
    wanted_name = name.casefold()
    for row in rows:
        display = row.get(K_DISPLAY_NAME)
        if isinstance(display, str) and display.casefold() == wanted_name:
            return dict(row)
        if short_branch(row.get(K_BRANCH)) == branch:
            return dict(row)
    return None


def find_worktree(rows: Iterable[Mapping[str, Any]], worktree_path: str) -> dict | None:
    for row in rows:
        path = row.get("path")
        if isinstance(path, str) and _same_path(path, worktree_path):
            return dict(row)
    return None


def agent_state_of(row: Mapping[str, Any] | None) -> str | None:
    """Estado cru do agente principal da worktree (agents[].state), priorizando `working`."""
    if not row:
        return None
    agents = row.get("agents")
    states = [a.get("state") for a in agents if isinstance(a, dict)] if isinstance(agents, list) else []
    states = [s for s in states if isinstance(s, str) and s]
    if not states:
        return None
    for preferred in _AGENT_ASKING | _AGENT_ERROR | _AGENT_RUNNING:
        if preferred in states:
            return preferred
    return states[0]


def pr_url_of(row: Mapping[str, Any] | None) -> str | None:
    pr = row.get("linkedPR") if row else None
    url = pr.get("url") if isinstance(pr, dict) else None
    return url if isinstance(url, str) and url else None


def _walk(node: object, depth: int = 0):
    """Percorre dicts/listas aninhados (profundidade limitada)."""
    if depth > 6:
        return
    yield node
    if isinstance(node, dict):
        for value in node.values():
            yield from _walk(value, depth + 1)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value, depth + 1)


def _first_str(node: object, keys: tuple[str, ...]) -> str | None:
    for item in _walk(node):
        if isinstance(item, dict):
            for key in keys:
                value = item.get(key)
                if isinstance(value, str) and value:
                    return value
    return None


def parse_create_result(payload: object) -> dict:
    """Extrai worktree_path/terminal_handle do JSON de `worktree create` (tolerante).

    O formato exato varia por versão do Orca; procura `result.worktree.path` e variantes,
    e o handle em `result.launch.outcome.handle` / `result.agentTerminalHandle`.
    """
    result = _result_of(payload) or {}
    worktree = result.get("worktree")
    path = _first_str(worktree, ("path", K_WORKTREE_PATH)) if worktree is not None else None
    path = path or _first_str(result, (K_WORKTREE_PATH, "path"))
    handle = _first_str(result.get("launch"), ("handle",)) if result.get("launch") is not None else None
    handle = handle or _first_str(result, ("agentTerminalHandle", "terminalHandle", "handle"))
    return {"worktree_path": path, "terminal_handle": handle}


def terminal_handle_for(terminal_list_json: object, worktree_path: str) -> str | None:
    """Handle do terminal da worktree em `terminal list --json` (prefere o que roda agente)."""
    matches = []
    for term in _result_list(terminal_list_json, K_TERMINALS) or []:
        path = term.get(K_WORKTREE_PATH) if isinstance(term, dict) else None
        if isinstance(path, str) and _same_path(path, worktree_path) and isinstance(term.get("handle"), str):
            matches.append(term)
    if not matches:
        return None
    matches.sort(key=lambda t: (not t.get("agentIdentity"), -int(t.get("lastOutputAt") or 0)))
    return matches[0]["handle"]


def terminal_tail(read_json: object) -> list[str]:
    """Linhas do `terminal read --json` (result.terminal.tail), sem brancas, no limite do contrato."""
    result = _result_of(read_json) or {}
    terminal = result.get("terminal")
    tail = terminal.get("tail") if isinstance(terminal, dict) else None
    lines = [str(line).rstrip()[:TAIL_LINE_MAX_CHARS] for line in tail] if isinstance(tail, list) else []
    return [line for line in lines if line.strip()][-TAIL_LINES:]


def parse_dirty(porcelain: str) -> tuple[int, list[str]]:
    """(total, até MAX_DIRTY_FILES caminhos) de `git status --porcelain`."""
    entries = [line[3:].strip() for line in porcelain.splitlines() if len(line) > 3]
    return len(entries), entries[:MAX_DIRTY_FILES]


# --------------------------------------------------------------------------- #
# Status de sessões ativas (somente leitura): worktrees com agente ou terminal vivo
# --------------------------------------------------------------------------- #

STATE_TERMINAL = "terminal"  # só terminal aberto, sem agente reconhecido
SESSIONS_MAX = 30
_NAME_MAX_CHARS = 80
# Chaves que o parser lê de cada linha do `worktree ps`: sem nenhuma, a linha não é desse formato.
_ROW_KEYS = frozenset({"repo", K_DISPLAY_NAME, K_BRANCH, "path", K_AGENTS, "liveTerminalCount", "isMainWorktree"})
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_ACTIVITY_ORDER = (STATE_ASKING, STATE_ERROR, STATE_RUNNING, STATE_IDLE_DONE, STATE_UNKNOWN, STATE_TERMINAL)


class OrcaParseError(ValueError):
    """Resposta do Orca sem o formato esperado: nunca deve virar "lista vazia"."""


def strict_worktree_rows(ps_json: object) -> list[dict]:
    """Como `worktree_rows`, mas formato inesperado levanta `OrcaParseError` (nunca vira "nenhuma worktree").

    Lista vazia é um zero verificado. Já linhas que não são objetos, ou que não trazem nenhuma chave conhecida,
    são formato desconhecido: o parser não entenderia nada delas e devolveria um falso zero.
    """
    rows = _result_list(ps_json, K_WORKTREES)
    if rows is None:
        raise OrcaParseError("worktree ps sem result.worktrees")
    objects = [row for row in rows if isinstance(row, dict)]
    if rows and not any(_ROW_KEYS.intersection(row) for row in objects):
        raise OrcaParseError("worktree ps com linhas em formato desconhecido")
    return objects


def strict_terminal_rows(terminals_json: object) -> list[dict]:
    """`result.terminals` de `terminal list` como lista de objetos; qualquer outro formato levanta `OrcaParseError`."""
    rows = _result_list(terminals_json, K_TERMINALS)
    if rows is None:
        raise OrcaParseError("terminal list sem result.terminals")
    return [row for row in rows if isinstance(row, dict)]


def was_truncated(ps_json: object) -> bool:
    result = _result_of(ps_json)
    return result is not None and result.get("truncated") is True


def _clean_name(value: object, fallback: str) -> str:
    text = _CONTROL_RE.sub(" ", value).strip() if isinstance(value, str) else ""
    return text[:_NAME_MAX_CHARS] or fallback


def _state_text(value: object) -> str:
    """Estado cru do agente normalizado; valor que não é texto (ex.: número) vira vazio."""
    return value.strip().lower() if isinstance(value, str) else ""


def _live_agent(agent: object) -> bool:
    """Agente ainda relevante: o que terminou e perdeu o PTY não conta como sessão."""
    if not isinstance(agent, dict):
        return False
    finished = _state_text(agent.get(K_STATE)) in _AGENT_DONE
    return not (finished and agent.get("hasLivePty") is False)


def _row_agents(row: Mapping[str, Any]) -> list[dict[str, str]]:
    agents = row.get(K_AGENTS)
    found = [agent for agent in agents if _live_agent(agent)] if isinstance(agents, list) else []
    return [
        {
            "type": _clean_name(agent.get("agentType"), "agente"),
            K_STATE: _agent_state_signal(agent.get(K_STATE)) or STATE_UNKNOWN,
        }
        for agent in found
    ]


def _terminal_agent_types(terminals_json: object) -> dict[str, list[str]]:
    """`terminal list`: tipos de agente (agentIdentity) dos terminais vivos, por caminho de worktree."""
    by_path: dict[str, list[str]] = {}
    for term in strict_terminal_rows(terminals_json):
        path = term.get(K_WORKTREE_PATH)
        identity = term.get("agentIdentity")
        if isinstance(path, str) and isinstance(identity, str) and identity and not term.get("orphaned"):
            by_path.setdefault(os.path.normpath(path), []).append(identity)
    return by_path


def _count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _aggregate_state(agents: list[dict[str, str]]) -> str:
    states = {agent[K_STATE] for agent in agents}
    return next((state for state in _ACTIVITY_ORDER if state in states), STATE_TERMINAL)


def _session_view(row: Mapping[str, Any], agents: list[dict[str, str]], terminals: int) -> dict:
    view = {
        K_PROJECT: _clean_name(row.get("repo"), "sem projeto"),
        K_WORKTREE: _clean_name(row.get(K_DISPLAY_NAME), "sem nome"),
        K_BRANCH: _clean_name(short_branch(row.get(K_BRANCH)), "sem branch"),
        "main": row.get("isMainWorktree") is True,
        K_STATE: _aggregate_state(agents),
        K_AGENTS: agents,
        K_TERMINALS: terminals,
    }
    key = path_key(row.get("path"), resolve=True)
    if key:
        view[K_PATH_KEY] = key
    return view


_STATE_SPEECH = {
    STATE_ASKING: "aguardando resposta sua",
    STATE_ERROR: "com erro",
    STATE_RUNNING: "trabalhando",
    STATE_IDLE_DONE: "agente parado",
    STATE_UNKNOWN: "agente ativo",
    STATE_TERMINAL: "só terminal aberto",
}
_SESSIONS_SPOKEN = 6
_NO_SESSIONS = "O Orca respondeu e não há nenhuma sessão com agente ou terminal ativo agora."
_TERMINALS_MISSING = " Não consegui listar os terminais; a lista vem só dos agentes."
_TRUNCATED = " A lista do Orca veio truncada."


def session_speech(
    sessions: list[dict], *, terminals_ok: bool, truncated: bool, hidden: int = 0, total: int | None = None
) -> str:
    """Fala por projeto: `Aurora: main (main, trabalhando); ...`. Só o que o Orca confirmou.

    `hidden` são sessões de projetos restritos: entram só na contagem (sem nome, branch nem caminho).
    """
    count = len(sessions) + hidden if total is None else total
    if not count:
        return _NO_SESSIONS
    by_project: dict[str, list[str]] = {}
    for session in sessions[:_SESSIONS_SPOKEN]:
        state = _STATE_SPEECH[session[K_STATE]]
        label = f"{session[K_WORKTREE]} ({session[K_BRANCH]}, {state})"
        by_project.setdefault(session[K_PROJECT], []).append(label)
    listing = "; ".join(f"{project}: {', '.join(items)}" for project, items in by_project.items())
    extra = len(sessions) - _SESSIONS_SPOKEN
    tail = f" e mais {extra}" if extra > 0 else ""
    noun = "sessão ativa" if count == 1 else "sessões ativas"
    restricted = f" {hidden} de projetos restritos (só contagem)." if hidden else ""
    body = f" {listing}{tail}." if listing else ""
    note = ("" if terminals_ok else _TERMINALS_MISSING) + (_TRUNCATED if truncated else "")
    return f"Há {count} {noun} no Orca.{body}{restricted}{note}"


def _session_sort_key(session: Mapping[str, Any]) -> tuple[int, str, str]:
    return (
        _ACTIVITY_ORDER.index(session[K_STATE]),
        session[K_PROJECT].casefold(),
        session[K_WORKTREE].casefold(),
    )


def active_sessions(ps_json: object, terminals_json: object = None) -> list[dict]:
    """Worktrees não arquivadas com agente ou terminal vivo, na ordem: pede resposta, erro, trabalhando, parado.

    Fonte principal: `worktree ps` (agents[] e liveTerminalCount). `terminal list` (opcional) só completa o tipo do
    agente quando o `ps` ainda não o conhece. Levanta `OrcaParseError` se o `ps` (ou o `terminal list` informado)
    não tem o formato esperado.
    """
    by_path = _terminal_agent_types(terminals_json) if terminals_json is not None else {}
    sessions: list[dict] = []
    for row in strict_worktree_rows(ps_json):
        if row.get("isArchived"):
            continue
        agents = _row_agents(row)
        path = row.get("path")
        if not agents and isinstance(path, str):
            agents = [
                {"type": _clean_name(kind, "agente"), K_STATE: STATE_UNKNOWN}
                for kind in by_path.get(os.path.normpath(path), [])
            ]
        terminals = _count(row.get("liveTerminalCount"))
        if agents or terminals:
            sessions.append(_session_view(row, agents, terminals))
    return sorted(sessions, key=_session_sort_key)


# --------------------------------------------------------------------------- #
# Inferência de estado a partir do rabo do terminal (TUI do Claude Code)
# --------------------------------------------------------------------------- #

_WINDOW = 18  # linhas não vazias olhadas no fim do terminal
_SPINNER_CHARS = "✻✶✳✢✽*·"
_SPINNER_RE = re.compile(r"^\s*[✻✶✳✢✽*·]\s+\S")
_SPINNER_ACTIVE_RE = re.compile(r"…|\.\.\.|\(\d+s\b|\besc to interrupt\b|^\s*\S\s+Waiting for\b", re.IGNORECASE)
_IDLE_PROMPT_RE = re.compile(r"^\s*[❯>]\s*$")
_OPTION_SELECTED_RE = re.compile(r"^\s*[❯›]\s*1\.\s+\S")
_OPTION_OTHER_RE = re.compile(r"^\s*(?:[❯›]\s*)?[2-9]\.\s+\S")
_QUESTION_HINTS = ("do you want", "esc to cancel", "enter to select", "askuserquestion", "tab/arrow keys to navigate")
_ERROR_RE = re.compile(
    r"^\s*(?:[●⎿]\s*)?(?:Traceback \(most recent call last\)|API Error\b|(?:\w+ )?Error:|[✗✘]\s)",
)
_CHROME_RE = re.compile(r"^[\s─━│╭╮╰╯┌┐└┘-]*$|⏵⏵|\? for shortcuts|ctrl\+\w+ to ")
_MESSAGE_RE = re.compile(r"^\s*●\s+\S")


def _recent(tail: Iterable[str]) -> list[str]:
    lines = [line.rstrip() for line in tail if isinstance(line, str) and line.strip()]
    return lines[-_WINDOW:]


def _last_index(lines: list[str], predicate) -> int:
    for index in range(len(lines) - 1, -1, -1):
        if predicate(lines[index]):
            return index
    return -1


def _is_spinner_line(line: str) -> bool:
    """Linha no formato de spinner/status do TUI, ativa ("✻ Verbo…") ou concluída ("✻ Cooked for 14s")."""
    return bool(_SPINNER_RE.match(line))


def _is_active_spinner(line: str) -> bool:
    return bool(_SPINNER_ACTIVE_RE.search(line))


def _question_index(lines: list[str]) -> int:
    """Índice da última linha de pergunta/permissão (ou -1)."""
    hint_at = _last_index(lines, lambda line: any(hint in line.lower() for hint in _QUESTION_HINTS))
    selected = _last_index(lines, _OPTION_SELECTED_RE.match)
    if selected >= 0 and any(_OPTION_OTHER_RE.match(line) for line in lines[selected + 1 :]):
        return max(hint_at, selected)
    return hint_at


def _ends_with_question(lines: list[str]) -> bool:
    """Última fala do agente (bloco após o último `●`) termina com `?`, com prompt ocioso embaixo."""
    start = _last_index(lines, _MESSAGE_RE.match)
    if start < 0:
        return False
    block = [line for line in lines[start:] if not _CHROME_RE.search(line) and not _IDLE_PROMPT_RE.match(line)]
    return bool(block) and block[-1].rstrip().endswith("?")


def _agent_state_signal(agent_state: object) -> str | None:
    value = _state_text(agent_state)
    if value in _AGENT_ASKING:
        return STATE_ASKING
    if value in _AGENT_ERROR:
        return STATE_ERROR
    if value in _AGENT_RUNNING:
        return STATE_RUNNING
    if value in _AGENT_DONE:
        return STATE_IDLE_DONE
    return None


def infer_state(tail_lines: Iterable[str], agent_state: str | None = None) -> str:
    """Estado da execução: running | idle_done | asking | error | unknown.

    Precedência (a primeira regra que casar vence), olhando só as últimas ~18 linhas:
      1. asking   — caixa de pergunta/permissão (opções numeradas com "❯ 1.", "Do you want",
                    "Esc to cancel", AskUserQuestion) ou estado cru blocked/waiting do Orca. A TUI fica
                    parada esperando resposta, mesmo que o Orca ainda diga "working".
      2. error    — linha de erro (Traceback, "API Error", "Error:", "✗/✘") DEPOIS do último spinner
                    ativo (erro seguido de spinner = o agente seguiu em frente) e estado cru != working;
                    ou estado cru error/failed sem spinner.
      3. running  — o ÚLTIMO spinner do tail está ativo ("✻ Verbo…", "(12s", "esc to interrupt",
                    "✻ Waiting for ..."), ou estado cru working/running. Spinner de conclusão
                    ("✻ Cooked for 14s · done 23:55", "Worked for ...", sem reticências) não é ativo, e
                    spinners antigos acima dele são ignorados.
      4. asking   — prompt "❯" ocioso e última fala do agente termina em "?".
      5. idle_done— prompt "❯" vazio sem spinner ativo, ou estado cru done/idle.
      6. unknown  — sem sinal algum (ex.: terminal vazio ou shell comum).
    O estado cru do Orca só desempata quando o texto não decide (regras 3 e 5 usam-no como reforço).
    """
    lines = _recent(tail_lines)
    signal = _agent_state_signal(agent_state)
    spinner_at = _last_index(lines, _is_spinner_line)
    spinner_active = spinner_at >= 0 and _is_active_spinner(lines[spinner_at])
    if _question_index(lines) > spinner_at or signal == STATE_ASKING:
        return STATE_ASKING
    error_at = _last_index(lines, _ERROR_RE.match)
    if signal != STATE_RUNNING and error_at > spinner_at:
        return STATE_ERROR
    if spinner_active or signal == STATE_RUNNING:
        return STATE_RUNNING
    if signal == STATE_ERROR:
        return STATE_ERROR
    idle = _last_index(lines, _IDLE_PROMPT_RE.match) >= 0
    if idle and _ends_with_question(lines):
        return STATE_ASKING
    if idle or signal == STATE_IDLE_DONE:
        return STATE_IDLE_DONE
    return STATE_UNKNOWN
