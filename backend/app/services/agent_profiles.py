"""Perfis de permissão dos agentes de código headless (Claude Code e Codex).

O `claude -p` disparado pelo Aurora NÃO pode herdar a allowlist global de
`~/.claude/settings.json` (que libera sudo, docker, curl, leituras do HOME...).
Por isso o argv sempre leva:

- ``--settings <resources/claude-aurora-settings.json>`` (caminho absoluto);
- ``--setting-sources ""``: nenhuma fonte user/project/local é carregada;
- ``--strict-mcp-config``: nenhum MCP herdado;
- ``--permission-mode`` e ``--allowedTools`` explícitos pelo perfil;
- ``--permission-prompts none``: o que exigiria pergunta é negado, nunca fica
  preso esperando alguém em modo headless;
- ``--max-turns`` limitando o laço do agente (flag existe no CLI, porém oculta
  no ``--help`` da versão 2.1.x).

Codex: sempre ``--sandbox workspace-write`` (escreve só no workspace).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

RESOURCES_DIR = Path(__file__).resolve().parent.parent / "resources"
CLAUDE_SETTINGS_PATH = RESOURCES_DIR / "claude-aurora-settings.json"
DEFAULT_PROFILE = "edit"
CODEX_SANDBOX = "workspace-write"

_READ_TOOLS = ("Read", "Grep", "Glob", "LS")
_GIT_READ = ("Bash(git status*)", "Bash(git diff*)", "Bash(git log*)", "Bash(git show*)", "Bash(git branch*)")
_EDIT_TOOLS = ("Edit", "MultiEdit", "Write")
_TEST_TOOLS = (
    "Bash(pytest*)",
    "Bash(python -m pytest*)",
    "Bash(.venv/bin/pytest*)",
    "Bash(backend/.venv/bin/pytest*)",
    "Bash(ruff check*)",
    "Bash(npm test*)",
    "Bash(npm run test*)",
    "Bash(npm run lint*)",
    "Bash(npm run build*)",
    "Bash(npx vitest*)",
    "Bash(npx tsc*)",
)


@dataclass(frozen=True)
class AgentProfile:
    name: str
    permission_mode: str
    allowed_tools: tuple[str, ...]
    max_turns: int
    description: str


PROFILES: dict[str, AgentProfile] = {
    "read_only": AgentProfile(
        "read_only",
        "dontAsk",
        _READ_TOOLS + _GIT_READ,
        15,
        "Lê e analisa o código; não escreve nada.",
    ),
    "edit": AgentProfile(
        "edit",
        "acceptEdits",
        _READ_TOOLS + _GIT_READ + _EDIT_TOOLS,
        30,
        "Edita arquivos do projeto; sem executar comandos além de leitura git.",
    ),
    "edit_test": AgentProfile(
        "edit_test",
        "acceptEdits",
        _READ_TOOLS + _GIT_READ + _EDIT_TOOLS + _TEST_TOOLS,
        40,
        "Edita arquivos e roda testes/lint/build do projeto.",
    ),
}


def resolve(name: str | None) -> AgentProfile:
    """Perfil pelo nome (default `edit`). Nome desconhecido é erro, não fallback."""
    key = (name or DEFAULT_PROFILE).strip().lower()
    profile = PROFILES.get(key)
    if profile is None:
        raise ValueError(f"Perfil de agente inválido: {key}. Use: {', '.join(sorted(PROFILES))}.")
    return profile


def claude_argv(binary: str, prompt: str, model: str | None, profile: AgentProfile) -> list[str]:
    """argv do `claude -p` headless com configuração própria e permissões mínimas."""
    argv = [
        binary,
        "-p",
        prompt,
        "--output-format",
        "json",
        "--settings",
        str(CLAUDE_SETTINGS_PATH),
        "--setting-sources",
        "",
        "--strict-mcp-config",
        "--permission-mode",
        profile.permission_mode,
        "--permission-prompts",
        "none",
        "--allowedTools",
        ",".join(profile.allowed_tools),
        "--max-turns",
        str(profile.max_turns),
    ]
    if model:
        argv += ["--model", model]
    return argv


def codex_argv(binary: str, prompt: str, model: str | None) -> list[str]:
    """argv do `codex exec` headless: sempre sandbox workspace-write."""
    # O codex recusa diretório fora de repo git sem --skip-git-repo-check; o
    # diretório já passou por _validated_work_dir, então a checagem é redundante.
    argv = [binary, "exec", "--skip-git-repo-check", "--sandbox", CODEX_SANDBOX, prompt]
    if model:
        argv += ["--model", model]
    return argv
