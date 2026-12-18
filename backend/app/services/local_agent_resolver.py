"""Resolvedor determinístico de agentes locais: fala -> agente/verbo/parâmetros, sem LLM (RF-05/06/08).

As frases-gatilho (`triggers`) moram no manifesto; aqui só se compila cada gatilho em regex linear
(classes de caracteres limitadas, sem grupos aninhados) e se amarra cada `{slot}` a um parâmetro:

- `{app}`     -> chave de `launch_targets` do agente (nunca binário vindo da fala);
- `{project}` -> `project_id` do catálogo do host (projeto restrito = negado; ambíguo = pergunta);
- `{url}`     -> URL http(s) extraída do texto original;
- `{file}`    -> nome de arquivo (o host valida de novo).

Verbo de análise ("revisa", "analisa") anula a ação direta e a fala vai para o especialista. Nada aqui
chama LLM nem registra o texto do usuário.
"""

from __future__ import annotations

import logging
import re
import time
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.host_local.manifest import AgentSpec, Capability, LoadedManifest
from app.models import Project
from app.services import desktop_host, project_aliases, project_matcher, project_sync
from app.services.project_visibility import DISK_MISSING

logger = logging.getLogger(__name__)

_SLOT_RE = re.compile(r"\{([a-z_]+)\}")
_SLOT_CLASS = r"[a-z0-9 ._:/-]{1,80}"
_URL_RE = re.compile(r"https?://[^\s<>\"']{1,2000}", re.IGNORECASE)
_URL_PLACEHOLDER = "urlslot"
_NOISE_RE = re.compile(r"[^a-z0-9 ._:/-]")
_TRIGGER_NOISE_RE = re.compile(r"[^a-z0-9 ._:/<>-]")
_SPACES_RE = re.compile(r" {2,}")
_POLITE_PREFIX_RE = re.compile(r"^(?:(?:aurora|aurora|por favor|pode|poderia|consegue|quero que voce)[ ,]+)+")
_POLITE_SUFFIX_RE = re.compile(r"(?: por favor| pra mim| agora)+$")
_VERB_CANON = {
    "abra": "abre",
    "abrir": "abre",
    "inicie": "inicia",
    "iniciar": "inicia",
    "feche": "fecha",
    "fechar": "fecha",
    "leia": "le",
    "ler": "le",
    "entre": "entra",
    "entrar": "entra",
}
# Verbo de análise junto do alvo ("abre o app e revisa a arquitetura") pede especialista (RF-06).
_ANALYSIS_VERBS = frozenset(
    {"analisa", "analise", "analisar", "audita", "auditar", "avalia", "avaliar", "revisa", "revise", "revisar"}
    | {"diagnostica", "diagnosticar", "corrige", "corrigir"}
)
_PROJECTS_TTL_SECONDS = 60.0
_MAX_OPTIONS = 4
_HEARD_CHARS = 40
_RESTRICTED_GROUPS = frozenset({"corp"})
SLOT_PROJECT = "project"
PARAM_PROJECT_ID = "project_id"
STATUS_FOUND = "found"
STATUS_NOT_FOUND = "not_found"
STATUS_AMBIGUOUS = "ambiguous"
STATUS_RESTRICTED = "restricted"
STATUS_UNAVAILABLE = "unavailable"
STATUS_CONFIRM = "confirm"  # confiança média: "Você quis dizer X?" (nunca abre sem a confirmação)
STATUS_MISSING = "missing"  # o projeto existe no banco, mas sumiu do disco (AC19)


def plain(value: str) -> str:
    """Minúsculas sem acento (para comparar aliases e frases)."""
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _squash(text: str) -> str:
    return _SPACES_RE.sub(" ", _NOISE_RE.sub(" ", text)).strip()


def _canon_first_verb(text: str) -> str:
    head, sep, rest = text.partition(" ")
    return _VERB_CANON.get(head, head) + sep + rest


def flatten(text: str) -> str:
    """Forma comparável para igualdade: sem acento/caixa/pontuação (nada de remover prefixos de cortesia)."""
    return _squash(plain(text or "")).strip(" .:/-")


_BARE_DOMAIN_RE = re.compile(r"(?<![a-z0-9.-])(?:[a-z0-9-]{1,63}\.){1,10}[a-z]{2,63}(?![a-z0-9-])")


# Extensões de arquivo que parecem TLD ("main.py", "notas.md"): não são domínio falado.
FILE_EXTENSIONS = frozenset(
    {"py", "ts", "tsx", "js", "json", "md", "txt", "pdf", "docx", "xlsx", "env", "yml", "yaml", "log", "csv"}
)


def spoken_hosts(text: str) -> set[str]:
    """Hosts que o usuário escreveu/falou: de URLs completas e de domínios soltos ("abre o google.com")."""
    raw = (text or "")[:2000]
    hosts = {(urlsplit(match.group(0)).hostname or "").lower() for match in _URL_RE.finditer(raw)}
    hosts |= set(_BARE_DOMAIN_RE.findall(plain(_URL_RE.sub(" ", raw))))
    return {host for host in hosts if "." in host and host.rsplit(".", 1)[1] not in FILE_EXTENSIONS}


def normalize_command(text: str) -> tuple[str, str | None]:
    """Texto comparável e a URL (original) que havia nele. A URL vira um marcador para não ser deformada."""
    raw = (text or "")[:600]
    match = _URL_RE.search(raw)
    url = match.group(0) if match else None
    if match:
        raw = raw[: match.start()] + f" {_URL_PLACEHOLDER} " + raw[match.end() :]
    cleaned = _squash(plain(raw)).rstrip(" .")
    cleaned = _POLITE_SUFFIX_RE.sub("", _POLITE_PREFIX_RE.sub("", cleaned))
    return _canon_first_verb(cleaned), url


@dataclass(frozen=True)
class Candidate:
    agent: AgentSpec
    capability: Capability
    slots: dict[str, str]


@dataclass
class Resolved:
    """Pedido resolvido: pronto para `local_agents.run_action`."""

    agent: str
    verb: str
    params: dict
    labels: dict[str, str] = field(default_factory=dict)


@dataclass
class Clarify:
    """Pergunta curta com opções (RF-08); nunca adivinha para R2."""

    question: str
    options: list[str] = field(default_factory=list)


@dataclass
class Refused:
    """Pedido reconhecido, mas proibido (ex.: projeto restrito)."""

    agent: str
    verb: str
    reason: str


Resolution = Resolved | Clarify | Refused | None
ProjectLookup = Callable[[str], Awaitable["ProjectMatch"]]


@dataclass
class ProjectMatch:
    """Resultado da resolução de um nome falado. Nunca carrega caminho (só o `project_id` opaco do host)."""

    status: str  # found | not_found | ambiguous | confirm | missing | restricted | unavailable
    project_id: str | None = None
    name: str | None = None
    options: list[str] = field(default_factory=list)
    heard: str | None = None  # o que foi falado, quando a resolução não foi exata ("entendi X")
    since: str | None = None  # `missing`: data (dd/mm/aaaa) em que o projeto foi visto pela última vez


_compiled: dict[tuple[str, str, str], re.Pattern[str]] = {}


def _pattern_for(agent_id: str, verb: str, trigger: str) -> re.Pattern[str]:
    key = (agent_id, verb, trigger)
    if key not in _compiled:
        _compiled[key] = _compile_trigger(trigger)
    return _compiled[key]


def _compile_trigger(trigger: str) -> re.Pattern[str]:
    protected = _SLOT_RE.sub(lambda slot: f"<<{slot.group(1)}>>", trigger)  # as chaves não sobrevivem à limpeza
    canon = _canon_first_verb(_SPACES_RE.sub(" ", _TRIGGER_NOISE_RE.sub(" ", plain(protected))).strip(" ."))
    parts: list[str] = []
    cursor = 0
    for slot in re.finditer(r"<<([a-z_]+)>>", canon):
        parts.append(re.escape(canon[cursor : slot.start()]))
        parts.append(f"(?P<{slot.group(1)}>{_SLOT_CLASS})")
        cursor = slot.end()
    parts.append(re.escape(canon[cursor:]))
    return re.compile("^" + "".join(parts) + "$")


def candidates(text: str, manifest: LoadedManifest) -> list[Candidate]:
    """Todos os (agente, verbo) cujo gatilho casa estruturalmente com a fala (slots ainda não validados)."""
    normalized, _url = normalize_command(text)
    if not normalized or _ANALYSIS_VERBS.intersection(normalized.split()):
        return []
    found: list[Candidate] = []
    for spec in manifest.agents.values():
        for cap in spec.capabilities:
            for trigger in cap.triggers:
                match = _pattern_for(spec.id, cap.verb, trigger).match(normalized)
                if match:
                    found.append(Candidate(spec, cap, match.groupdict()))
                    break
    return found


# ------------------------------------------------------------------ projetos

_projects_cache: tuple[float, list[dict]] | None = None


def reset_cache() -> None:
    global _projects_cache
    _projects_cache = None


async def _host_projects() -> list[dict] | None:
    """Projetos do host (cache de 60 s: a descoberta varre o disco). None = host indisponível."""
    global _projects_cache
    now = time.monotonic()
    if _projects_cache and now - _projects_cache[0] < _PROJECTS_TTL_SECONDS:
        return _projects_cache[1]
    try:
        data = await desktop_host.list_local_projects()
    except desktop_host.DesktopHostError:
        logger.warning("local_agents: catálogo de projetos do host indisponível")
        return None
    projects = [item for item in data.get("projects") or [] if isinstance(item, dict)]
    _projects_cache = (now, projects)
    return projects


def _catalog_entry(name: str) -> project_aliases.CatalogEntry | None:
    try:
        return project_aliases.resolve_project(name, project_aliases.load_catalog())
    except (OSError, project_aliases.ProjectCatalogFileError):
        return None


def _is_restricted(entry: project_aliases.CatalogEntry | None) -> bool:
    return entry is not None and (entry.risk == "restricted" or (entry.group or "") in _RESTRICTED_GROUPS)


def _project_keys(name: str, entry: project_aliases.CatalogEntry | None) -> set[str]:
    keys = {plain(name)}
    if entry is not None:
        keys |= {plain(entry.id), plain(entry.name), *(plain(alias) for alias in entry.aliases)}
    return keys


async def _lookup_host(name: str, entry: project_aliases.CatalogEntry | None) -> ProjectMatch:
    """Caminho sem banco (igualdade exata contra a lista do host): usado quando o banco não tem descoberta."""
    projects = await _host_projects()
    if projects is None:
        return ProjectMatch(STATUS_UNAVAILABLE)
    keys = _project_keys(name, entry)
    hits = [item for item in projects if plain(str(item.get("name", ""))) in keys]
    if not hits:
        return ProjectMatch(STATUS_NOT_FOUND, name=name)
    if len(hits) > 1:
        options = [str(item.get("relative_path") or item.get("name")) for item in hits[:_MAX_OPTIONS]]
        return ProjectMatch(STATUS_AMBIGUOUS, name=name, options=options)
    return ProjectMatch(STATUS_FOUND, project_id=str(hits[0]["id"]), name=str(hits[0].get("name") or name))


@dataclass(frozen=True)
class _Row:
    """Projeto do banco, só com o que a resolução precisa (sem `path`: o caminho nunca sai do banco)."""

    id: str
    name: str
    aliases: tuple[str, ...]
    group: str | None
    risk: str
    disk_status: str | None
    host_project_id: str | None
    last_seen_at: datetime | None

    @property
    def restricted(self) -> bool:
        return self.risk == "restricted" or (self.group or "") in _RESTRICTED_GROUPS

    def entry(self) -> project_matcher.Entry:
        return project_matcher.Entry(self.id, (self.id, self.name, *self.aliases))


_ROW_COLUMNS = (
    Project.id,
    Project.name,
    Project.aliases,
    Project.project_group,
    Project.risk,
    Project.disk_status,
    Project.host_project_id,
    Project.last_seen_at,
)


async def _db_rows(session: AsyncSession) -> list[_Row] | None:
    """Projetos do banco, mais recentes (último commit) primeiro: a ordem desempata o matcher. None = banco falhou."""
    stmt = select(*_ROW_COLUMNS).order_by(Project.last_commit_at.is_(None), Project.last_commit_at.desc(), Project.name)
    try:
        result = await session.execute(stmt)
    except SQLAlchemyError:
        logger.warning("local_agents: banco de projetos indisponível para a resolução de nomes")
        return None
    return [
        _Row(pid, name, tuple(str(a) for a in aliases or []), group, risk or "normal", disk, host_id, seen)
        for pid, name, aliases, group, risk, disk, host_id, seen in result.all()
    ]


def _has_discovery(rows: list[_Row] | None) -> bool:
    return bool(rows) and any(row.disk_status is not None or row.host_project_id for row in rows or [])


def _since(row: _Row) -> str | None:
    return row.last_seen_at.strftime("%d/%m/%Y") if row.last_seen_at else None


def _option_names(rows: dict[str, _Row], keys: tuple[str, ...]) -> list[str]:
    return [rows[key].name for key in keys if key in rows and not rows[key].restricted]


async def _found_row(name: str, row: _Row, *, exact: bool) -> ProjectMatch:
    if row.disk_status == DISK_MISSING:
        return ProjectMatch(STATUS_MISSING, name=row.name, since=_since(row))
    if not row.host_project_id:
        # Sem `host_project_id` (nunca visto pelo scanner): cai na lista do host, por igualdade exata do nome.
        return await _lookup_host(row.name, None)
    return ProjectMatch(
        STATUS_FOUND, project_id=row.host_project_id, name=row.name, heard=None if exact else name[:_HEARD_CHARS]
    )


async def _from_match(name: str, found: project_matcher.Match, rows: dict[str, _Row]) -> ProjectMatch:
    """Traduz o veredito do matcher na resposta do resolvedor, aplicando a restrição pelo banco (D-04)."""
    if found.status == project_matcher.MATCH_NONE or not found.keys:
        return ProjectMatch(STATUS_NOT_FOUND, name=name)
    options = _option_names(rows, found.keys)
    if not options:
        return ProjectMatch(STATUS_RESTRICTED, name=name)  # reconhece, mas não abre nem diz qual é
    if found.status == project_matcher.MATCH_RESOLVED and not rows[found.keys[0]].restricted:
        return await _found_row(name, rows[found.keys[0]], exact=found.exact)
    status = (
        STATUS_AMBIGUOUS if found.status == project_matcher.MATCH_AMBIGUOUS and len(options) > 1 else STATUS_CONFIRM
    )
    return ProjectMatch(status, name=name, options=options[:_MAX_OPTIONS])


async def _match_db(name: str, rows: list[_Row], session: AsyncSession) -> ProjectMatch:
    by_id = {row.id: row for row in rows}
    found = project_matcher.match(name, [row.entry() for row in rows])
    if found.status == project_matcher.MATCH_NONE:
        summary = await project_sync.refresh_on_miss()  # projeto criado há minutos: no máx. 1 sync por janela
        refreshed = (
            await _db_rows(session) if summary is not None and summary.status == project_sync.STATUS_OK else None
        )
        if refreshed:
            by_id = {row.id: row for row in refreshed}
            found = project_matcher.match(name, [row.entry() for row in refreshed])
    return await _from_match(name, found, by_id)


async def lookup_project(name: str, *, session: AsyncSession | None = None) -> ProjectMatch:
    """Nome/alias falado -> `project_id` do catálogo do host. Restrito nunca chega ao host.

    Com `session` e descoberta no banco, resolve em camadas (exato, tokens, fuzzy) sobre o banco inteiro; sem eles,
    cai na igualdade exata contra a lista do host (comportamento anterior).
    """
    entry = _catalog_entry(name)
    if _is_restricted(entry):
        return ProjectMatch(STATUS_RESTRICTED, name=entry.name if entry else name)
    rows = await _db_rows(session) if session is not None else None
    if session is None or not _has_discovery(rows):
        return await _lookup_host(name, entry)
    return await _match_db(name, rows or [], session)


def bound_lookup(session: AsyncSession) -> ProjectLookup:
    """`lookup_project` preso a uma sessão (o resolvedor chama `lookup(name)` sem saber de banco)."""

    async def lookup(name: str) -> ProjectMatch:
        return await lookup_project(name, session=session)

    return lookup


# ------------------------------------------------------------------- binding


def _bind_app(agent: AgentSpec, value: str) -> dict | None:
    wanted = plain(value).strip()
    for key in agent.launch_targets:
        if plain(key) == wanted:
            return {"app": key}
    return None


def _bind_url(value: str, url: str | None) -> dict | None:
    return {"url": url} if url and value == _URL_PLACEHOLDER else None


def _slot_params(candidate: Candidate, url: str | None) -> tuple[dict, str | None]:
    """Parâmetros dos slots que não dependem do host. Devolve (params, slot_inválido)."""
    params: dict = {}
    for slot, value in candidate.slots.items():
        if slot == "app":
            bound = _bind_app(candidate.agent, value)
        elif slot == "url":
            bound = _bind_url(value, url)
        elif slot == "file":
            bound = {"file": value.strip()}
        elif slot == SLOT_PROJECT:
            continue
        else:
            bound = None
        if bound is None:
            return {}, slot
        params.update(bound)
    return params, None


_PROJECT_QUESTIONS = {
    STATUS_NOT_FOUND: "Não encontrei o projeto {name}. Qual projeto você quer? Se é novo, peça para atualizar a lista.",
    STATUS_AMBIGUOUS: "Achei mais de um projeto chamado {name}. Qual deles?",
    STATUS_MISSING: "{name} não está mais no disco{since}. Quer que eu atualize a lista de projetos?",
    STATUS_UNAVAILABLE: "Não consegui consultar seus projetos agora. Tente de novo em instantes.",
}


def _since_text(match: ProjectMatch) -> str:
    return f" desde {match.since}" if match.since else ""


def _project_question(match: ProjectMatch, spoken: str) -> str:
    """Pergunta falada ao usuário quando o projeto não foi resolvido sozinho."""
    if match.status == STATUS_CONFIRM and match.options:
        if len(match.options) == 1:
            return f"Você quis dizer {match.options[0]}?"
        return f"Você quis dizer {', '.join(match.options[:-1])} ou {match.options[-1]}?"
    template = _PROJECT_QUESTIONS.get(match.status, _PROJECT_QUESTIONS[STATUS_UNAVAILABLE])
    return template.format(name=match.name or spoken, since=_since_text(match))


def _project_label(match: ProjectMatch, spoken: str) -> str:
    """Nome mostrado na prévia: avisa o que foi entendido quando a resolução não foi exata."""
    shown = match.name or spoken
    return f"{shown} (entendi '{match.heard}')" if match.heard and plain(match.heard) != plain(shown) else shown


_PROJECT_WORD = "projeto "


async def _lookup_spoken(name: str, lookup: ProjectLookup) -> ProjectMatch:
    """Procura o nome falado; se falhar e ele começar com "projeto ", tenta sem a palavra ("abre o projeto X")."""
    match = await lookup(name)
    if match.status == "not_found" and name.startswith(_PROJECT_WORD) and len(name) > len(_PROJECT_WORD):
        return await lookup(name[len(_PROJECT_WORD) :].strip())
    return match


async def _bind_project(candidate: Candidate, params: dict, lookup: ProjectLookup) -> Resolution:
    name = candidate.slots[SLOT_PROJECT].strip()
    match = await _lookup_spoken(name, lookup)
    if match.status == STATUS_RESTRICTED:
        return Refused(
            candidate.agent.id, candidate.capability.verb, "Esse projeto é restrito: só leitura, não abro por aqui."
        )
    if match.status != STATUS_FOUND or not match.project_id:
        return Clarify(_project_question(match, name), match.options)
    labels = {SLOT_PROJECT: _project_label(match, name)}
    return Resolved(
        candidate.agent.id, candidate.capability.verb, {**params, PARAM_PROJECT_ID: match.project_id}, labels
    )


async def _bind(candidate: Candidate, url: str | None, lookup: ProjectLookup) -> Resolution:
    params, bad_slot = _slot_params(candidate, url)
    if bad_slot is not None:
        return None  # gatilho casou na forma, mas o alvo não é daquele agente (ex.: app fora da lista)
    if SLOT_PROJECT in candidate.slots:
        return await _bind_project(candidate, params, lookup)
    return Resolved(candidate.agent.id, candidate.capability.verb, params)


def _ambiguity(resolved: list[Resolved], manifest: LoadedManifest) -> Clarify:
    labels = []
    for item in resolved[:_MAX_OPTIONS]:
        spec = manifest.agents[item.agent]
        cap = spec.capability(item.verb)
        labels.append(f"{spec.name}: {cap.summary if cap else item.verb}")
    return Clarify("Entendi mais de uma ação possível. Qual delas?", labels)


def _default_lookup(session: AsyncSession | None) -> ProjectLookup:
    return bound_lookup(session) if session is not None else lookup_project


async def resolve(
    text: str, manifest: LoadedManifest, lookup: ProjectLookup | None = None, *, session: AsyncSession | None = None
) -> Resolution:
    """Resolve a fala. `None` = não é pedido de app local (segue para a ferramenta/LLM ou conversa).

    Com `session`, os projetos são resolvidos pelo banco (descoberta pelo disco); sem ela, pela lista do host.
    """
    found = candidates(text, manifest)
    if not found:
        return None
    _normalized, url = normalize_command(text)
    lookup = lookup or _default_lookup(session)
    resolved: list[Resolved] = []
    pending_question: Clarify | Refused | None = None
    for candidate in found:
        outcome = await _bind(candidate, url, lookup)
        if isinstance(outcome, Resolved):
            resolved.append(outcome)
        elif outcome is not None:
            pending_question = pending_question or outcome
    if len(resolved) == 1:
        return resolved[0]
    if len(resolved) > 1:
        return _ambiguity(resolved, manifest)
    return pending_question


# ------------------------------------------------------- argumentos da ferramenta


class BindError(Exception):
    """Argumento ausente/inválido vindo da ferramenta `agente_local` (a mensagem volta ao LLM)."""


_ARG_FOR_PARAM = {PARAM_PROJECT_ID: SLOT_PROJECT}


async def _tool_project(name: str, lookup: ProjectLookup) -> tuple[dict, dict[str, str]]:
    match = await lookup(name)
    if match.status == STATUS_RESTRICTED:
        raise BindError("projeto restrito: só leitura, a Aurora não abre por aqui")
    if match.status != STATUS_FOUND or not match.project_id:
        hint = f" Opções: {', '.join(match.options)}." if match.options else ""
        gone = (
            f" Sumiu do disco{_since_text(match)}; ofereça `atualizar_projetos`."
            if match.status == STATUS_MISSING
            else ""
        )
        raise BindError(f"projeto não resolvido ({match.status}); pergunte ao usuário qual projeto.{hint}{gone}")
    return {PARAM_PROJECT_ID: match.project_id}, {SLOT_PROJECT: _project_label(match, name)}


async def params_from_args(
    spec: AgentSpec,
    capability: Capability,
    args: dict,
    lookup: ProjectLookup | None = None,
    *,
    session: AsyncSession | None = None,
) -> tuple[dict, dict[str, str]]:
    """Monta os `params` do verbo a partir dos argumentos planos da ferramenta (app/project/url/file)."""
    params: dict = {}
    labels: dict[str, str] = {}
    for prop in capability.params.get("properties", {}):
        value = args.get(_ARG_FOR_PARAM.get(prop, prop))
        if not value:
            continue
        if prop == PARAM_PROJECT_ID:
            bound, labels = await _tool_project(str(value), lookup or _default_lookup(session))
        elif prop == "app":
            bound = _bind_app(spec, str(value))
            if bound is None:
                raise BindError("aplicativo fora da lista permitida")
        else:
            bound = {prop: str(value).strip()}
        params.update(bound)
    missing = [name for name in capability.params.get("required", []) if name not in params]
    if missing:
        raise BindError(f"falta informar: {', '.join(_ARG_FOR_PARAM.get(name, name) for name in missing)}")
    return params, labels
