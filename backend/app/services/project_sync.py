"""Sincronização dos repositórios do disco com a tabela `projects` (spec descoberta-projetos-disco, RF-3).

O host agent lista os repositórios (`desktop_host.scan_projects`, somente leitura); este serviço faz o upsert por
caminho canônico, mantém `disk_status`/`last_seen_at`/`missing_scans` e associa worktrees ao projeto pai.

Garantias:
- nunca apaga linha de `projects`; só marca `nao_encontrado` após `project_sync_miss_threshold` varreduras completas;
- nunca altera campo curado (name, aliases, priority, status, next_action, risk, test_cmd, lint_cmd, orca_repo,
  workspace) de projeto que já existe;
- host indisponível, raiz fora do ar, varredura truncada ou `known` sem confirmação => nada é marcado como ausente;
- auditoria e logs só levam contagens e rótulos de raiz (sem caminho, nome de projeto ou remote).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import db as db_module
from app.config import get_settings
from app.models import AuditLog, Project, ProjectWorktree
from app.services import desktop_host, project_aliases
from app.services.project_visibility import DISK_ACTIVE, DISK_MISSING, STATUS_DISCOVERED

logger = logging.getLogger(__name__)

TRIGGERS = frozenset({"boot", "timer", "voz", "api"})
STATUS_OK = "ok"
STATUS_HOST_DOWN = "host_indisponivel"
SOURCE_YAML = "yaml"
SOURCE_DISK = "disco"
SOURCE_MANUAL = "manual"
SAFE_GROUPS = frozenset({"pessoal"})  # qualquer outro rótulo (corp ou desconhecido) é restrito (D-02)
RISK_RESTRICTED = "restricted"
REASON_TRUNCATED = "varredura_truncada"
REASON_ROOT_DOWN = "raiz_indisponivel"
REASON_INVALID = "resposta_invalida"
REASON_HOST = "host_indisponivel"
MAX_NAMES = 10
MAX_REMOTE_CHARS = 300
MAX_PATH_CHARS = 1024
MAX_HOST_ID_CHARS = 24
MAX_BRANCH_CHARS = 200
ORG_PREFIX = "example-corp-"
AUDIT_ACTION = "projects.sync"
KEY_PATH = "path"
KEY_LABEL = "label"
KEY_NAME = "name"
_REMOTE_SCHEMES = frozenset({"https", "http", "ssh", "git"})
_SCP_USER = "git"
_NON_SLUG = re.compile(r"[^a-z0-9]+")

_LOCK = asyncio.Lock()
MIN_INTERVAL_SECONDS = 300.0
BOOT_RETRY_DELAYS = (30.0, 60.0)  # backoff curto no boot, se o host agent ainda não subiu
TRIGGER_BOOT = "boot"
TRIGGER_TIMER = "timer"
TRIGGER_VOICE = "voz"


class SyncBusy(RuntimeError):
    """Já existe uma sincronização em andamento (execução única)."""


@dataclass
class SyncSummary:
    """Resultado da sincronização. Os nomes são devolvidos ao chamador, nunca gravados em log ou auditoria."""

    status: str = STATUS_OK
    trigger: str = "api"
    reason: str | None = None
    repos_total: int = 0
    novos: int = 0
    atualizados: int = 0
    ausentes: int = 0
    voltaram: int = 0
    worktrees: int = 0
    orfas: int = 0
    total: int = 0
    truncated: bool = False
    elapsed_ms: int = 0
    roots: dict[str, dict] = field(default_factory=dict)
    novos_nomes: list[str] = field(default_factory=list)
    ausentes_nomes: list[str] = field(default_factory=list)
    novos_restritos: int = 0
    ausentes_restritos: int = 0


def is_running() -> bool:
    return _LOCK.locked()


# --------------------------------------------------------------------------- funções puras


def clean_remote(raw: object) -> str | None:
    """Revalida o remote que veio do host (defesa em profundidade): sem credencial, só esquemas conhecidos."""
    if not isinstance(raw, str):
        return None
    value = raw.strip()
    if not value or len(value) > MAX_REMOTE_CHARS:
        return None
    if "://" in value:
        try:
            parts = urlsplit(value)
        except ValueError:
            return None
        return value if parts.scheme in _REMOTE_SCHEMES and parts.hostname and "@" not in parts.netloc else None
    user, at, rest = value.partition("@")
    return value if at and user == _SCP_USER and ":" in rest else None


def _remote_host(remote: str) -> str:
    if "://" in remote:
        return (urlsplit(remote).hostname or "").casefold()
    return remote.partition("@")[2].partition(":")[0].casefold()


def infer_provider(remote: str | None) -> str | None:
    """`github.com` => github; `dev.azure.com`/`visualstudio.com` => azure; o resto fica sem provedor."""
    if not remote:
        return None
    host = _remote_host(remote)
    if host == "github.com":
        return "github"
    if host.endswith("dev.azure.com") or host.endswith("visualstudio.com"):
        return "azure"
    return None


def slugify(name: str) -> str:
    return _NON_SLUG.sub("-", project_aliases.normalize(name)).strip("-")[:60] or "projeto"


def _short_hash(value: str, size: int) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:size]


def is_restricted_label(label: str | None) -> bool:
    """Fail-closed (D-02): só o rótulo `pessoal` é livre; `corp` e rótulo desconhecido são restritos."""
    return (label or "").strip().casefold() not in SAFE_GROUPS


def _parse_when(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def host_form(path: str) -> str:
    """Caminho do container de volta para a forma `~/...`, que o host expande com o `$HOME` dele.

    O catálogo (YAML) é expandido no container (`expand_path`), onde o `$HOME` não é o do host; sem esta volta o
    `known_paths` nunca confirmaria os projetos do YAML e eles seriam duplicados como "descobertos".
    """
    home = project_aliases.expand_path("~").rstrip("/")
    if home and path == home:
        return "~"
    if home and path.startswith(home + "/"):
        return "~/" + path[len(home) + 1 :]
    return path


def _text(value: object, limit: int) -> str | None:
    return value[:limit] if isinstance(value, str) and value else None


# --------------------------------------------------------------------------- sincronização


def _yaml_ids() -> set[str]:
    try:
        return {entry.id for entry in project_aliases.load_catalog()}
    except (OSError, project_aliases.ProjectCatalogFileError):
        return set()


class _Syncer:
    """Estado de uma sincronização: índices em memória, contadores e as regras de upsert/ausência."""

    def __init__(self, rows: list[Project], worktrees: list[ProjectWorktree], threshold: int) -> None:
        self.rows = rows
        self.worktrees = worktrees
        self.threshold = threshold
        self.now = datetime.now(UTC)
        self.summary = SyncSummary()
        self.by_canonical = {row.path_canonical: row for row in rows if row.path_canonical}
        self.wt_by_path = {wt.path_canonical: wt for wt in worktrees}
        self.names = {project_aliases.normalize(row.name) for row in rows}
        self.ids = {row.id.casefold() for row in rows}
        self.yaml_ids = _yaml_ids()
        self.seen: set[str] = set()
        self.row_known: dict[str, dict] = {}
        self.wt_known: dict[str, dict] = {}
        self.sent_rows: dict[str, list[Project]] = {}
        self.sent_wts: dict[str, ProjectWorktree] = {}
        self.roots: dict[str, dict] = {}
        self.complete = False
        self.created: list[Project] = []
        self.created_wts: list[ProjectWorktree] = []
        self.seen_wts: set[str] = set()

    # -- plano de caminhos conhecidos

    def known_paths(self, limit: int) -> list[str]:
        """Até `limit` caminhos: YAML/manual primeiro, depois worktrees, depois os descobertos."""
        ordered = sorted(self.rows, key=lambda row: row.discovered_source == SOURCE_DISK)
        sent: list[str] = []
        for row in ordered:
            if row.path:
                self._plan(host_form(row.path), row=row, sent=sent)
        for wt in self.worktrees:
            self._plan(host_form(wt.path_canonical), wt=wt, sent=sent)
        return sent[:limit]

    def _plan(
        self, key: str, *, sent: list[str], row: Project | None = None, wt: ProjectWorktree | None = None
    ) -> None:
        if key not in self.sent_rows and key not in self.sent_wts:
            sent.append(key)
        if row is not None:
            self.sent_rows.setdefault(key, []).append(row)
        if wt is not None:
            self.sent_wts[key] = wt

    # -- leitura da resposta do host

    def load(self, payload: dict) -> None:
        summary = self.summary
        summary.truncated = bool(payload.get("truncated"))
        for root in payload.get("roots") or []:
            if isinstance(root, dict):
                label = str(root.get(KEY_LABEL) or "").casefold()
                self.roots[label] = {
                    "ok": bool(root.get("ok")),
                    "truncated": bool(root.get("truncated")),
                    "repos": int(root.get("repos") or 0),
                }
        summary.roots = self.roots
        self.complete = not summary.truncated
        self._index_known(payload.get("known") or [])
        if summary.truncated:
            summary.reason = REASON_TRUNCATED
        elif any(not info["ok"] for info in self.roots.values()):
            summary.reason = REASON_ROOT_DOWN

    def _index_known(self, entries: list) -> None:
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get(KEY_PATH), str):
                continue
            key = entry[KEY_PATH]
            for row in self.sent_rows.get(key, []):
                self.row_known[row.id] = entry
            if key in self.sent_wts:
                self.wt_known[self.sent_wts[key].id] = entry
        for row in self.rows:
            entry = self.row_known.get(row.id)
            canonical = entry.get("canonical") if entry and entry.get("present") else None
            if isinstance(canonical, str) and canonical not in self.by_canonical:
                self.by_canonical[canonical] = row

    # -- repositórios

    def process_repos(self, repos: list) -> None:
        valid = [repo for repo in repos if isinstance(repo, dict) and isinstance(repo.get(KEY_PATH), str)]
        self.summary.repos_total = len(valid)
        for repo in sorted(valid, key=lambda item: bool(item.get("is_worktree"))):
            path = repo[KEY_PATH]
            if not path or len(path) > MAX_PATH_CHARS:
                continue
            row = self.by_canonical.get(path)
            if row is not None:
                self._touch(row, repo)
            elif repo.get("is_worktree"):
                self._worktree(repo, path)
            else:
                self._create(repo, path)

    def _claim(self, row: Project, canonical: str) -> None:
        owner = self.by_canonical.get(canonical)
        if owner is not None and owner is not row:
            return
        if row.path_canonical and row.path_canonical != canonical:
            self.by_canonical.pop(row.path_canonical, None)
        row.path_canonical = canonical
        self.by_canonical[canonical] = row

    def _touch(self, row: Project, repo: dict | None, canonical: str | None = None) -> None:
        """Marca o projeto como visto agora; só campos de descoberta (e remote/provider/group se estiverem nulos)."""
        summary = self.summary
        if row.disk_status == DISK_MISSING:
            summary.voltaram += 1
        summary.atualizados += 1
        self.seen.add(row.id)
        row.disk_status = DISK_ACTIVE
        row.last_seen_at = self.now
        row.missing_scans = 0
        row.first_seen_at = row.first_seen_at or self.now
        row.discovered_source = row.discovered_source or (SOURCE_YAML if row.id in self.yaml_ids else SOURCE_MANUAL)
        target = canonical or (repo or {}).get(KEY_PATH)
        if isinstance(target, str) and target:
            self._claim(row, target)
        if repo is not None:
            self._fill_from_repo(row, repo)

    def _fill_from_repo(self, row: Project, repo: dict) -> None:
        row.host_project_id = _text(repo.get("project_id"), MAX_HOST_ID_CHARS) or row.host_project_id
        row.git_branch = _text(repo.get("branch"), MAX_BRANCH_CHARS)
        row.last_commit_at = _parse_when(repo.get("last_commit_at")) or row.last_commit_at
        remote = clean_remote(repo.get("remote"))
        row.remote = row.remote or remote
        row.provider = row.provider or infer_provider(row.remote)
        row.project_group = row.project_group or _text(repo.get("root"), 40)

    def _unique_name(self, folder: str, label: str, path: str) -> str:
        for candidate in (folder, f"{label}/{folder}", f"{label}/{folder}-{_short_hash(path, 4)}"):
            if project_aliases.normalize(candidate) not in self.names:
                return candidate
        return f"{label}/{folder}-{_short_hash(path, 8)}"

    def _unique_id(self, name: str, path: str) -> str:
        base = slugify(name)
        return base if base.casefold() not in self.ids else f"{base}-{_short_hash(path, 6)}"

    def _create(self, repo: dict, path: str) -> None:
        label = _text(repo.get("root"), 40) or "desconhecido"
        folder = _text(repo.get(KEY_NAME), 200) or Path(path).name or "projeto"
        name = self._unique_name(folder, label, path)
        remote = clean_remote(repo.get("remote"))
        restricted = is_restricted_label(label)
        aliases = [folder]
        if folder.casefold().startswith(ORG_PREFIX) and len(folder) > len(ORG_PREFIX):
            aliases.append(folder[len(ORG_PREFIX) :])
        project = Project(
            id=self._unique_id(name, path),
            name=name,
            priority="medium",
            status=STATUS_DISCOVERED,
            path=path,
            aliases=aliases,
            remote=remote,
            provider=infer_provider(remote),
            risk=RISK_RESTRICTED if restricted else "normal",
            project_group=label,
            path_canonical=path,
            host_project_id=_text(repo.get("project_id"), MAX_HOST_ID_CHARS),
            disk_status=DISK_ACTIVE,
            discovered_source=SOURCE_DISK,
            first_seen_at=self.now,
            last_seen_at=self.now,
            missing_scans=0,
            git_branch=_text(repo.get("branch"), MAX_BRANCH_CHARS),
            last_commit_at=_parse_when(repo.get("last_commit_at")),
        )
        self.names.add(project_aliases.normalize(name))
        self.ids.add(project.id.casefold())
        self.by_canonical[path] = project
        self.seen.add(project.id)
        self.created.append(project)
        self.summary.novos += 1
        self._remember(project, restricted, self.summary.novos_nomes, "novos_restritos")

    def _remember(self, project: Project, restricted: bool, names: list[str], counter: str) -> None:
        if restricted:
            setattr(self.summary, counter, getattr(self.summary, counter) + 1)
        elif len(names) < MAX_NAMES:
            names.append(project.name)

    # -- worktrees

    def _worktree(self, repo: dict, path: str) -> None:
        parent_path = repo.get("parent_path")
        parent = self.by_canonical.get(parent_path) if isinstance(parent_path, str) else None
        if parent is None:
            self.summary.orfas += 1
            return
        wt = self.wt_by_path.get(path)
        if wt is None:
            wt = ProjectWorktree(project_id=parent.id, path_canonical=path)
            self.wt_by_path[path] = wt
            self.created_wts.append(wt)
        wt.project_id = parent.id
        wt.branch = _text(repo.get("branch"), MAX_BRANCH_CHARS)
        wt.disk_status = DISK_ACTIVE
        wt.last_seen_at = self.now
        self.seen_wts.add(path)
        self.summary.worktrees += 1

    def process_worktree_absence(self) -> None:
        """Worktree fora da varredura: o `known` do host a mantém ativa (presente) ou a marca ausente (confirmado)."""
        for wt in self.worktrees:
            entry = self.wt_known.get(wt.id)
            if wt.path_canonical in self.seen_wts or entry is None:
                continue
            if entry.get("present"):
                wt.disk_status = DISK_ACTIVE
                wt.last_seen_at = self.now
            elif self.complete:
                wt.disk_status = DISK_MISSING

    # -- ausentes

    def process_absent(self) -> None:
        for row in self.rows:
            if row.id in self.seen:
                continue
            entry = self.row_known.get(row.id)
            if entry is not None and entry.get("present"):
                self._touch(row, None, entry.get("canonical"))
            elif row.disk_status is not None and self._may_mark(row, entry):
                self._miss(row)

    def _may_mark(self, row: Project, entry: dict | None) -> bool:
        """Só conta ausência com varredura completa, raiz do projeto íntegra e o host confirmando `present=false`."""
        if not self.complete or entry is None or entry.get("present"):
            return False
        info = self.roots.get((row.project_group or "").casefold())
        if info is not None:
            return info["ok"] and not info["truncated"]
        return bool(self.roots) and all(item["ok"] and not item["truncated"] for item in self.roots.values())

    def _miss(self, row: Project) -> None:
        row.missing_scans = (row.missing_scans or 0) + 1
        if row.missing_scans < self.threshold or row.disk_status == DISK_MISSING:
            return
        row.disk_status = DISK_MISSING
        self.summary.ausentes += 1
        restricted = row.risk == RISK_RESTRICTED or is_restricted_label(row.project_group)
        self._remember(row, restricted, self.summary.ausentes_nomes, "ausentes_restritos")


def _valid_payload(payload: object) -> bool:
    return isinstance(payload, dict) and payload.get("status") == STATUS_OK and isinstance(payload.get("repos"), list)


async def _audit(session: AsyncSession, summary: SyncSummary, actor_id: str | None) -> None:
    metadata = {
        "trigger": summary.trigger,
        "status": summary.status,
        "motivo": summary.reason,
        "repos_total": summary.repos_total,
        "novos": summary.novos,
        "atualizados": summary.atualizados,
        "ausentes": summary.ausentes,
        "voltaram": summary.voltaram,
        "worktrees": summary.worktrees,
        "orfas": summary.orfas,
        "truncated": summary.truncated,
        "roots": summary.roots,
        "elapsed_ms": summary.elapsed_ms,
    }
    session.add(
        AuditLog(
            actor_user_id=actor_id,
            action=AUDIT_ACTION,
            status="ok" if summary.status == STATUS_OK else "error",
            metadata_json=metadata,
        )
    )


def _log(summary: SyncSummary) -> None:
    logger.info(
        "project_sync: trigger=%s status=%s repos=%d novos=%d atualizados=%d ausentes=%d voltaram=%d "
        "worktrees=%d orfas=%d truncado=%s elapsed_ms=%d",
        summary.trigger,
        summary.status,
        summary.repos_total,
        summary.novos,
        summary.atualizados,
        summary.ausentes,
        summary.voltaram,
        summary.worktrees,
        summary.orfas,
        summary.truncated,
        summary.elapsed_ms,
    )


async def _host_failed(session: AsyncSession, summary: SyncSummary, actor_id: str | None, reason: str) -> SyncSummary:
    summary.status = STATUS_HOST_DOWN
    summary.reason = reason
    await _audit(session, summary, actor_id)
    await session.commit()
    _log(summary)
    return summary


async def _run(session: AsyncSession, trigger: str, actor_id: str | None) -> SyncSummary:
    started = time.monotonic()
    rows = list((await session.execute(select(Project))).scalars())
    worktrees = list((await session.execute(select(ProjectWorktree))).scalars())
    syncer = _Syncer(rows, worktrees, get_settings().project_sync_miss_threshold)
    syncer.summary.trigger = trigger
    try:
        payload = await desktop_host.scan_projects(
            known_paths=syncer.known_paths(desktop_host.PROJECT_SCAN_MAX_KNOWN_PATHS)
        )
    except (desktop_host.DesktopHostError, TimeoutError, OSError) as exc:
        logger.warning("project_sync: varredura indisponível (%s)", type(exc).__name__)
        return await _host_failed(session, syncer.summary, actor_id, REASON_HOST)
    if not _valid_payload(payload):
        return await _host_failed(session, syncer.summary, actor_id, REASON_INVALID)

    syncer.load(payload)
    syncer.process_repos(payload["repos"])
    syncer.process_absent()
    syncer.process_worktree_absence()
    session.add_all([*syncer.created, *syncer.created_wts])
    summary = syncer.summary
    summary.total = sum(1 for row in [*rows, *syncer.created] if row.disk_status == DISK_ACTIVE)
    summary.elapsed_ms = int((time.monotonic() - started) * 1000)
    await _audit(session, summary, actor_id)
    await session.commit()
    _log(summary)
    return summary


async def sync_projects(session: AsyncSession, *, trigger: str, actor_id: str | None = None) -> SyncSummary:
    """Sincroniza o banco com o disco numa transação; execução única (`SyncBusy` se já houver uma em curso)."""
    if trigger not in TRIGGERS:
        raise ValueError("trigger inválido")
    if _LOCK.locked():
        raise SyncBusy("Já existe uma sincronização de projetos em andamento.")
    async with _LOCK:
        try:
            return await _run(session, trigger, actor_id)
        except Exception:
            await session.rollback()
            raise


# --------------------------------------------------------------------------- gatilhos automáticos (Fase 3)

_last_refresh_at: float | None = None


def reset_refresh_cooldown() -> None:
    global _last_refresh_at
    _last_refresh_at = None


async def refresh_on_miss() -> SyncSummary | None:
    """Nome não encontrado => no máximo uma sincronização por janela (cobre o projeto criado há minutos).

    Devolve o resumo, ou `None` quando não rodou (desligado, dentro da janela, outra em andamento ou falha). Nunca
    levanta: quem resolve o nome só precisa saber se vale tentar de novo.
    """
    global _last_refresh_at
    settings = get_settings()
    if not settings.project_sync_enabled or not desktop_host.host_control_enabled() or _LOCK.locked():
        return None
    now = time.monotonic()
    if _last_refresh_at is not None and now - _last_refresh_at < settings.project_sync_refresh_cooldown_seconds:
        return None
    _last_refresh_at = now
    try:
        async with db_module.SessionLocal() as session:
            return await sync_projects(session, trigger=TRIGGER_VOICE)
    except SyncBusy:
        return None
    except Exception:
        logger.exception("project_sync: refresh_on_miss falhou")
        return None


class ProjectSyncDispatcher:
    """Laço de sincronização: espera o atraso de boot, roda e repete a cada intervalo (`max(300, intervalo)`).

    Não bloqueia a subida (é uma tarefa em segundo plano). No boot, host fora do ar => retry com backoff curto.
    """

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        if not get_settings().project_sync_enabled:
            return
        if not desktop_host.host_control_enabled():
            logger.info("project_sync: controle do host desativado; sincronização automática não iniciada")
            return
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="project-sync-dispatcher")

    def is_alive(self) -> bool:
        return self._task is not None and not self._task.done()

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _wait(self, seconds: float) -> bool:
        """Espera `seconds` ou o pedido de parada. True = parar."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
        return self._stop.is_set()

    async def _run(self) -> None:
        if await self._wait(get_settings().project_sync_boot_delay_seconds):
            return
        await self._tick(TRIGGER_BOOT, BOOT_RETRY_DELAYS)
        while True:
            if await self._wait(max(MIN_INTERVAL_SECONDS, get_settings().project_sync_interval_seconds)):
                return
            await self._tick(TRIGGER_TIMER)

    async def _tick(self, trigger: str, retry_delays: tuple[float, ...] = ()) -> None:
        delays = iter(retry_delays)
        while True:
            summary = await self._once(trigger)
            if summary is None or summary.status == STATUS_OK:
                return
            delay = next(delays, None)
            if delay is None or await self._wait(delay):
                return

    async def _once(self, trigger: str) -> SyncSummary | None:
        try:
            async with db_module.SessionLocal() as session:
                return await sync_projects(session, trigger=trigger)
        except SyncBusy:
            return None
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("project_sync_dispatcher_tick_failed")
            return None


dispatcher = ProjectSyncDispatcher()
