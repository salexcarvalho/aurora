"""Política R0-R3 da Aurora: fonte única de verdade sobre o que o modelo pode fazer.

Níveis de risco:
- R0 leitura.
- R1 propor ou gravar dado interno da Aurora (memória, tarefa, plano).
- R2 executar código ou abrir worktree: exige aprovação humana assinada e com prazo
  (`approval_token`); o chamador informa `approval_valid=True` só depois de verificá-la.
- R3 push (genérico), merge, deploy, apagar dados, mexer em segredos, sudo, escrita em repositório
  restrito: SEMPRE `deny` para o modelo, com ou sem aprovação. Única exceção de push (V5): a ação
  de host `git-push` (R2), que publica só branch `aurora/*` com aprovação assinada e passa pelas
  regras duras de `git_push`; `git push` em texto de comando e a ação `git.push` continuam R3.

Uso: `check(action, context) -> Decision`. A ação é uma chave declarativa:
`tool:<nome>` (ferramentas de `aurora_tools`), `host:<ação>` (rotas do host agent) ou uma
ação abstrata de `ACTION_RISK` (`code.exec`, `git.push`...). Um texto de comando em
`context.command` é classificado por `classify_command` e o risco final é o MAIOR entre
ação e comando.

Fail-closed: ação desconhecida é tratada como R2 (precisa de aprovação). Só uma ferramenta
registrada que declara o próprio risco (`context.declared_risk`) escapa disso, e o risco
declarado nunca reduz o que a tabela já diz. Sessão rebaixada (injeção de prompt suspeita
no turno) nega qualquer R1+, mesmo com aprovação.

A classificação de comandos é heurística (regex lineares, sem `.*` aninhado): barra o óbvio
e é fail-closed para o resto (qualquer comando fora da lista de leitura é R2). A proteção
real contra ofuscação é a aprovação humana, não o regex.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Risk(StrEnum):
    R0 = "R0"
    R1 = "R1"
    R2 = "R2"
    R3 = "R3"

    @property
    def rank(self) -> int:
        return _RANK[self]


_RANK = {Risk.R0: 0, Risk.R1: 1, Risk.R2: 2, Risk.R3: 3}

ALLOW = "allow"
NEEDS_APPROVAL = "needs_approval"
DENY = "deny"

TOOL_PREFIX = "tool:"
HOST_PREFIX = "host:"

# Ações abstratas (código que não passa por ferramenta nomeada).
ACTION_RISK: dict[str, Risk] = {
    "read": Risk.R0,
    "memory.write": Risk.R1,
    "task.write": Risk.R1,
    "plan.write": Risk.R1,
    "code.exec": Risk.R2,
    "worktree.open": Risk.R2,
    "terminal.send": Risk.R2,
    "git.push": Risk.R3,
    "git.merge": Risk.R3,
    "deploy": Risk.R3,
    "data.delete": Risk.R3,
    "secret.access": Risk.R3,
    "sudo": Risk.R3,
    "restricted.write": Risk.R3,
}

# Gates humanos do catálogo (`risk.human_gate` da capacidade ou `human_gates` do squad): a ação gateada
# é R2 (aprovação humana assinada). Em repositório restrito, gate de escrita/publicação cai em deny.
GATE_ACTION_PREFIX = "catalog.gate."
GATE_KINDS = ("before_write", "before_publish", "always", "squad")
GATE_WRITE_KINDS = frozenset({"before_write", "before_publish"})
ACTION_RISK.update({f"{GATE_ACTION_PREFIX}{kind}": Risk.R2 for kind in GATE_KINDS})

# Ferramentas de `aurora_tools` (`tool:<nome>`).
TOOL_RISK: dict[str, Risk] = {
    "agora": Risk.R0,
    "listar_projetos": Risk.R0,
    "status_projeto": Risk.R0,
    "o_que_falta": Risk.R0,
    "agenda": Risk.R0,
    "emails": Risk.R0,
    "clima_e_alertas": Risk.R0,
    "azure_atividades": Risk.R0,
    "radar_ia": Risk.R0,
    "tarefas": Risk.R0,
    "memorias": Risk.R0,
    "squads_disponiveis": Risk.R0,
    "sessoes_orca": Risk.R0,
    "simular_squad": Risk.R1,
    "criar_plano": Risk.R1,
    "lembrar": Risk.R1,
    "criar_tarefa": Risk.R1,
    "sincronizar_agenda": Risk.R1,
    "atualizar_projetos": Risk.R1,
    "solicitar_push": Risk.R2,  # portão de aprovação: só registra o pedido pendente
    "agente_local": Risk.R2,  # portão: R0 executa no host, R2 só registra a pendência (ADR 0026)
}

# Rotas do host agent (`host:<ação>`): todas executam algo no desktop do host.
HOST_RISK: dict[str, Risk] = {
    "open-app": Risk.R2,
    "open-claude": Risk.R2,
    "launch-agent": Risk.R2,
    "run-agent": Risk.R2,
    "orca-dispatch": Risk.R2,
    # V5: único push que a Aurora faz: branch `aurora/*`, com aprovação assinada (ver git_push).
    "git-push": Risk.R2,
    "screen-capture": Risk.R2,
}

# Agentes locais (`host:local.<agente>.<verbo>`, ADR 0026): piso de risco por verbo conhecido. O manifesto
# pode declarar risco maior, nunca menor; verbo sem entrada aqui e sem risco declarado é R2 (fail-closed).
LOCAL_PREFIX = "local."
LOCAL_HOST_RISK: dict[str, Risk] = {
    "local.system.app.open": Risk.R0,
    "local.system.folder.open": Risk.R0,
    "local.system.app.close": Risk.R2,
    "local.system.screen.read": Risk.R2,
    "local.chrome.app.open": Risk.R0,
    "local.chrome.url.open": Risk.R0,
    "local.vscode.project.open": Risk.R0,
    "local.vscode.file.open": Risk.R0,
    "local.vscode.claude.open": Risk.R2,  # abre o projeto e pré-preenche o prompt no Claude Code (Estúdio, ADR 0027)
    "local.git.worktree.add": Risk.R2,  # cria worktree em projeto pessoal (Estúdio v3, ADR 0027); sem push
    "local.teams.app.open": Risk.R0,
    "local.teams.meeting.join": Risk.R0,
    "local.orca.app.open": Risk.R1,  # abre o Orca; nada além de lançar o aplicativo
    "local.orca.project.open": Risk.R1,  # foca a worktree principal do projeto no Orca
    "local.orca.worktree.list": Risk.R1,  # leitura das worktrees do projeto
    "local.orca.sessions.status": Risk.R0,  # leitura do que está rodando no Orca (worktree ps + terminal list)
    "local.hermes.agenda.sync": Risk.R1,  # dispara o coletor de agenda do Hermes; só lê e grava o snapshot
}


@dataclass(frozen=True)
class Decision:
    decision: str  # allow | needs_approval | deny
    reason: str
    risk: Risk

    @property
    def allowed(self) -> bool:
        return self.decision == ALLOW

    @property
    def denied(self) -> bool:
        return self.decision == DENY

    @property
    def needs_approval(self) -> bool:
        return self.decision == NEEDS_APPROVAL


@dataclass(frozen=True)
class PolicyContext:
    command: str | None = None  # texto de comando de shell, se a ação executa um
    declared_risk: str | None = None  # risco que a ferramenta registrada declara (R0..R3)
    approval_valid: bool = False  # aprovação assinada já verificada pelo chamador
    downgraded: bool = False  # sessão rebaixada: injeção suspeita neste turno
    restricted_project: bool = False  # repositório restrito (Corp/Cliente)
    writes: bool = False  # a ação escreve no alvo

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None) -> PolicyContext:
        if not data:
            return cls()
        known = {key: data[key] for key in cls.__dataclass_fields__ if key in data}
        return cls(**known)


# --------------------------------------------------------------- comandos

_GAP = r"[^;&|\n]{0,60}"  # lacuna limitada dentro do mesmo comando
_R3_COMMAND_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in (
        ("git push", rf"\bgit\b{_GAP}\bpush\b"),
        ("merge", rf"\bgit\b{_GAP}\bmerge\b|\bgh\s+pr\s+merge\b"),
        (
            "deploy",
            r"\bdeploy(?:ing|ment|s)?\b|\bkubectl\s+apply\b|\bterraform\s+apply\b"
            r"|\bhelm\s+(?:install|upgrade)\b|\bdocker\s+push\b|\bnpm\s+publish\b|\btwine\s+upload\b",
        ),
        (
            "apagar dados",
            r"\brm\s+-[a-z]*[rf]|\brm\s+--(?:recursive|force)\b|\bdrop\s+(?:table|database|schema)\b"
            rf"|\btruncate\s+table\b|\bdelete\s+from\b|\bmkfs\b|\bdd\s+if=|\bgit\b{_GAP}\b(?:clean|reset\s+--hard)\b",
        ),
        ("sudo", r"\bsudo\b|\bdoas\b|\bchmod\s+(?:-r\s+)?[0-7]{0,3}777\b|\bchown\s+-r\b"),
        (
            "segredo",
            r"(?:^|[^\w.-])\.env(?:\.\w{1,20})?(?![\w-])|\bid_(?:rsa|ed25519)\b|\.ssh\b"
            r"|\bcredentials?\b|\bsecrets?\b|\.pem\b",
        ),
        ("baixar e executar", r"\b(?:curl|wget)\b[^\n|]{0,200}\|\s*(?:sudo\s+)?(?:ba|z)?sh\b"),
    )
)
_READONLY_COMMAND = re.compile(
    r"^\s*(?:ls|pwd|cat|head|tail|wc|grep|rg|find|stat|date|whoami|echo"
    r"|git\s+(?:status|log|diff|show|branch|rev-parse|remote\s+-v))\b[^;&|<>`$\n]{0,300}$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CommandClass:
    risk: Risk
    labels: tuple[str, ...]


def classify_command(command: str | None) -> CommandClass:
    """R3 se casar padrão perigoso; R0 só para leitura simples sem metacaracteres; senão R2."""
    text = (command or "").strip()
    if not text:
        return CommandClass(Risk.R0, ())
    labels = tuple(label for label, pattern in _R3_COMMAND_PATTERNS if pattern.search(text))
    if labels:
        return CommandClass(Risk.R3, labels)
    if _READONLY_COMMAND.match(text):
        return CommandClass(Risk.R0, ())
    return CommandClass(Risk.R2, ("execução de comando",))


# ------------------------------------------------------------------ decisão


def _parse_risk(value: str | None) -> Risk | None:
    try:
        return Risk(value) if value else None
    except ValueError:
        return None


def _max(*risks: Risk | None) -> Risk:
    return max((risk for risk in risks if risk is not None), key=lambda risk: risk.rank)


def action_risk(action: str, declared: str | None = None) -> Risk:
    """Risco declarativo da ação. Desconhecida e sem risco declarado: R2 (fail-closed)."""
    if action.startswith(TOOL_PREFIX):
        table: Risk | None = TOOL_RISK.get(action[len(TOOL_PREFIX) :])
    elif action.startswith(HOST_PREFIX + LOCAL_PREFIX):
        table = LOCAL_HOST_RISK.get(action[len(HOST_PREFIX) :])
    elif action.startswith(HOST_PREFIX):
        table = HOST_RISK.get(action[len(HOST_PREFIX) :])
    else:
        table = ACTION_RISK.get(action)
    declared_risk = _parse_risk(declared) if action.startswith((TOOL_PREFIX, HOST_PREFIX + LOCAL_PREFIX)) else None
    if table is None and declared_risk is None:
        return Risk.R2
    return _max(table, declared_risk)


def _is_known(action: str, declared: str | None) -> bool:
    if action.startswith(TOOL_PREFIX):
        return action[len(TOOL_PREFIX) :] in TOOL_RISK or _parse_risk(declared) is not None
    if action.startswith(HOST_PREFIX + LOCAL_PREFIX):
        return action[len(HOST_PREFIX) :] in LOCAL_HOST_RISK or _parse_risk(declared) is not None
    if action.startswith(HOST_PREFIX):
        return action[len(HOST_PREFIX) :] in HOST_RISK
    return action in ACTION_RISK


def _deny(reason: str, risk: Risk) -> Decision:
    return Decision(DENY, reason, risk)


def check(action: str, context: PolicyContext | Mapping[str, Any] | None = None) -> Decision:
    """Decide `allow`, `needs_approval` ou `deny` para uma ação. Nunca levanta."""
    ctx = context if isinstance(context, PolicyContext) else PolicyContext.from_mapping(context)
    command = classify_command(ctx.command)
    risk = _max(action_risk(str(action), ctx.declared_risk), command.risk)
    if risk is Risk.R3:
        detail = f" ({', '.join(command.labels)})" if command.labels else ""
        return _deny(f"ação R3 proibida para o modelo{detail}: exige o usuário fora do agente", risk)
    if ctx.restricted_project and ctx.writes:
        return _deny("repositório restrito é somente leitura", Risk.R3)
    if ctx.downgraded and risk.rank >= Risk.R1.rank:
        return _deny("sessão rebaixada por suspeita de injeção de prompt: só leitura neste turno", risk)
    if risk is Risk.R2 and not ctx.approval_valid:
        why = "" if _is_known(str(action), ctx.declared_risk) else " (ação desconhecida: fail-closed)"
        return Decision(NEEDS_APPROVAL, f"R2 exige aprovação humana assinada e dentro do prazo{why}", risk)
    return Decision(ALLOW, "permitido", risk)


def gate_decision(gate: str, *, restricted_project: bool = False) -> Decision:
    """Decisão da política para um gate humano do catálogo (nunca `allow` sem aprovação assinada)."""
    context = PolicyContext(restricted_project=restricted_project, writes=gate in GATE_WRITE_KINDS)
    return check(f"{GATE_ACTION_PREFIX}{gate}", context)
