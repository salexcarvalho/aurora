"""Sincronização projects <-> disco (Fase 2): upsert, ausências, worktrees, restrição, segurança (AC6-AC14, AC16).

Usa o scanner real (`repo_scan`) sobre repositórios git temporários, sem rede e sem LLM.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.models import AuditLog, Project, ProjectWorktree
from app.services import desktop_host, project_sync

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}
REMOTE = "https://github.com/org/repo.git"


def _git(path: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, env={**os.environ, **GIT_ENV})


def make_repo(path: Path, remote: str | None = None) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-b", "main")
    (path / "a.txt").write_text("x\n", encoding="utf-8")
    _git(path, "add", "a.txt")
    _git(path, "commit", "-m", "base")
    if remote:
        _git(path, "remote", "add", "origin", remote)
    return path


class Disk:
    """Disco temporário com as raízes `pessoal` e `corp`, ligado ao scanner por variáveis de ambiente."""

    def __init__(self, base: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.base = base
        self.pessoal = base / "Pessoal"
        self.corp = base / "Corp"
        self.pessoal.mkdir(parents=True)
        self.corp.mkdir(parents=True)
        self.monkeypatch = monkeypatch
        monkeypatch.setenv("HOME", str(base))
        monkeypatch.delenv("PROJECTS_HOME", raising=False)
        monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
        monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", os.pathsep.join([str(self.pessoal), str(self.corp)]))
        monkeypatch.setenv("PROJECT_SCAN_ROOTS", f"pessoal={self.pessoal}:corp={self.corp}")
        monkeypatch.delenv("PROJECT_SCAN_MAX_DEPTH", raising=False)
        monkeypatch.delenv("PROJECT_SCAN_MAX_REPOS", raising=False)
        monkeypatch.delenv("DESKTOP_HOST_AGENT_URL", raising=False)
        monkeypatch.setenv("PROJECTS_CATALOG_FILE", str(base / "sem-catalogo.yaml"))


@pytest.fixture
def disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Disk:
    return Disk(tmp_path / "home", monkeypatch)


async def run_sync(factory, trigger: str = "api"):
    async with factory() as session:
        return await project_sync.sync_projects(session, trigger=trigger, actor_id=None)


async def rows(factory) -> dict[str, Project]:
    async with factory() as session:
        return {p.name: p for p in (await session.execute(select(Project))).scalars()}


async def count(factory) -> int:
    async with factory() as session:
        return (await session.execute(select(func.count()).select_from(Project))).scalar_one()


# ------------------------------------------------------------------ AC7: criação e idempotência


async def test_primeiro_sync_cria_descobertos_e_o_segundo_nao_cria_nada(session_factory, disk):
    make_repo(disk.pessoal / "alpha", REMOTE)
    make_repo(disk.pessoal / "grupo" / "beta")
    make_repo(disk.corp / "example-corp-api")

    first = await run_sync(session_factory)
    assert (first.status, first.novos, first.repos_total) == ("ok", 3, 3)
    projects = await rows(session_factory)
    alpha = projects["alpha"]
    assert (alpha.discovered_source, alpha.disk_status, alpha.status) == ("disco", "ativo", "descoberto")
    assert (alpha.priority, alpha.project_group, alpha.risk, alpha.missing_scans) == ("medium", "pessoal", "normal", 0)
    assert alpha.remote == REMOTE and alpha.provider == "github" and alpha.git_branch == "main"
    assert alpha.path == alpha.path_canonical and alpha.host_project_id and len(alpha.host_project_id) == 24
    assert alpha.first_seen_at and alpha.last_seen_at and alpha.last_commit_at
    assert "api" in projects["example-corp-api"].aliases and "example-corp-api" in projects["example-corp-api"].aliases
    total = await count(session_factory)

    second = await run_sync(session_factory)
    assert (second.novos, second.ausentes, second.atualizados) == (0, 0, 3)
    assert await count(session_factory) == total == 3


# ------------------------------------------------------------------ AC8: YAML preservado, `~` e symlink


async def test_projeto_do_yaml_nao_duplica_e_preserva_campos_curados(session_factory, disk, monkeypatch):
    repo = make_repo(disk.pessoal / "ScoutManager")
    catalog = disk.base / "projects.yaml"
    catalog.write_text(
        "version: 1\nprojects:\n  - id: scout\n    name: ScoutManager\n    path: ~/Pessoal/ScoutManager\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PROJECTS_CATALOG_FILE", str(catalog))
    # O container expande `~` para o home DELE (não o do host): sem a volta para `~/...` o YAML seria duplicado.
    monkeypatch.setenv("PROJECTS_HOME", "/home-do-container")
    curated = {
        "id": "scout",
        "name": "ScoutManager",
        "aliases": ["scout", "olheiro"],
        "path": "/home-do-container/Pessoal/ScoutManager",
        "priority": "high",
        "status": "active",
        "next_action": "Fechar o PR",
        "risk": "normal",
        "orca_repo": "scout-orca",
        "test_cmd": "pytest",
        "lint_cmd": "ruff check .",
        "workspace": "../x.code-workspace",
        "project_group": "pessoal",
    }
    async with session_factory() as session:
        session.add(Project(**curated))
        await session.commit()

    sent: list[list[str]] = []
    real = desktop_host.scan_projects

    async def spy(*, max_depth=None, known_paths=None):
        sent.append(list(known_paths or []))
        return await real(max_depth=max_depth, known_paths=known_paths)

    monkeypatch.setattr(desktop_host, "scan_projects", spy)
    summary = await run_sync(session_factory)

    assert sent[0] == ["~/Pessoal/ScoutManager"]
    assert (summary.novos, summary.atualizados) == (0, 1)
    assert await count(session_factory) == 1
    async with session_factory() as session:
        row = await session.get(Project, "scout")
    for key, value in curated.items():
        assert getattr(row, key) == value, key
    assert row.path_canonical == str(repo.resolve()) and row.disk_status == "ativo"
    assert row.discovered_source == "yaml" and row.last_seen_at is not None


async def test_remote_provider_e_grupo_so_preenchem_se_estiverem_nulos(session_factory, disk):
    make_repo(disk.pessoal / "x", REMOTE)
    async with session_factory() as session:
        session.add(
            Project(id="x", name="X", path=str(disk.pessoal / "x"), remote="git@gitlab.com:o/x.git", project_group="g")
        )
        session.add(Project(id="y", name="Y", path=str(disk.pessoal / "y")))
        await session.commit()
    await run_sync(session_factory)
    async with session_factory() as session:
        kept = await session.get(Project, "x")
    assert (kept.remote, kept.project_group, kept.provider) == ("git@gitlab.com:o/x.git", "g", None)


async def test_symlink_do_yaml_casa_pelo_caminho_canonico(session_factory, disk):
    repo = make_repo(disk.pessoal / "real")
    link = disk.pessoal / "atalho"
    link.symlink_to(repo, target_is_directory=True)
    async with session_factory() as session:
        session.add(Project(id="a", name="Atalho", path=str(link)))
        await session.commit()
    summary = await run_sync(session_factory)
    assert (summary.novos, summary.atualizados) == (0, 1)
    async with session_factory() as session:
        assert (await session.get(Project, "a")).path_canonical == str(repo.resolve())


# ------------------------------------------------------------------ AC9: ausência com limiar


async def test_sumiu_so_apos_duas_varreduras_completas_e_nunca_apaga(session_factory, disk):
    make_repo(disk.pessoal / "keep")
    gone = make_repo(disk.pessoal / "gone")
    await run_sync(session_factory)
    shutil.rmtree(gone)

    one = await run_sync(session_factory)
    row = (await rows(session_factory))["gone"]
    assert (row.disk_status, row.missing_scans, one.ausentes) == ("ativo", 1, 0)

    two = await run_sync(session_factory)
    row = (await rows(session_factory))["gone"]
    assert (row.disk_status, row.missing_scans, two.ausentes, two.ausentes_nomes) == ("nao_encontrado", 2, 1, ["gone"])
    assert await count(session_factory) == 2 and row.last_seen_at is not None

    make_repo(gone)
    back = await run_sync(session_factory)
    row = (await rows(session_factory))["gone"]
    assert (row.disk_status, row.missing_scans, back.voltaram, back.novos) == ("ativo", 0, 1, 0)


async def test_limiar_vem_da_configuracao(session_factory, disk, monkeypatch):
    monkeypatch.setattr(get_settings(), "project_sync_miss_threshold", 1)
    gone = make_repo(disk.pessoal / "gone")
    await run_sync(session_factory)
    shutil.rmtree(gone)
    summary = await run_sync(session_factory)
    assert summary.ausentes == 1


# ------------------------------------------------------------------ AC6 / AC10: nada some sem varredura íntegra


async def test_host_indisponivel_nao_altera_o_banco_e_audita(session_factory, disk, monkeypatch):
    make_repo(disk.pessoal / "alpha")
    await run_sync(session_factory)

    async def down(**_kwargs):
        raise desktop_host.DesktopHostUnavailable("fora do ar")

    monkeypatch.setattr(desktop_host, "scan_projects", down)
    summary = await run_sync(session_factory)
    assert (summary.status, summary.reason) == ("host_indisponivel", "host_indisponivel")
    assert (summary.novos, summary.ausentes) == (0, 0)
    row = (await rows(session_factory))["alpha"]
    assert (row.disk_status, row.missing_scans) == ("ativo", 0)
    async with session_factory() as session:
        audits = (await session.execute(select(AuditLog).order_by(AuditLog.created_at))).scalars().all()
    assert [a.status for a in audits] == ["ok", "error"]


async def test_varredura_truncada_nao_marca_ausentes(session_factory, disk, monkeypatch):
    make_repo(disk.pessoal / "a")
    make_repo(disk.pessoal / "c")
    gone = make_repo(disk.pessoal / "b")
    await run_sync(session_factory)
    shutil.rmtree(gone)
    monkeypatch.setenv("PROJECT_SCAN_MAX_REPOS", "1")
    for _ in range(3):
        summary = await run_sync(session_factory)
        assert (summary.truncated, summary.reason, summary.ausentes) == (True, "varredura_truncada", 0)
    row = (await rows(session_factory))["b"]
    assert (row.disk_status, row.missing_scans) == ("ativo", 0)


async def test_raiz_indisponivel_protege_so_os_projetos_dela(session_factory, disk, monkeypatch):
    make_repo(disk.pessoal / "p-gone")
    make_repo(disk.corp / "m-gone")
    await run_sync(session_factory)
    shutil.rmtree(disk.pessoal / "p-gone")
    shutil.rmtree(disk.corp)  # volume desmontado: a raiz deixa de existir (ok=false)
    for _ in range(3):
        summary = await run_sync(session_factory)
    assert summary.reason == "raiz_indisponivel" and summary.roots["corp"]["ok"] is False
    projects = await rows(session_factory)
    assert (projects["m-gone"].disk_status, projects["m-gone"].missing_scans) == ("ativo", 0)
    assert projects["p-gone"].disk_status == "nao_encontrado"


async def test_sem_confirmacao_do_known_nao_conta_ausencia(session_factory, disk, monkeypatch):
    gone = make_repo(disk.pessoal / "gone")
    await run_sync(session_factory)
    shutil.rmtree(gone)
    real = desktop_host.scan_projects

    async def sem_known(*, max_depth=None, known_paths=None):
        payload = await real(max_depth=max_depth, known_paths=known_paths)
        return {**payload, "known": []}

    monkeypatch.setattr(desktop_host, "scan_projects", sem_known)
    for _ in range(3):
        await run_sync(session_factory)
    assert (await rows(session_factory))["gone"].missing_scans == 0


# ------------------------------------------------------------------ AC11: fora da profundidade


async def test_projeto_a_tres_niveis_com_known_presente_nao_vira_ausente(session_factory, disk):
    deep = make_repo(disk.pessoal / "suite" / "pasta" / "habilitacao")
    async with session_factory() as session:
        session.add(Project(id="hab", name="habilitacao", path=str(deep), status="active"))
        await session.commit()
    for _ in range(3):
        summary = await run_sync(session_factory)
        assert (summary.novos, summary.ausentes) == (0, 0)
    row = (await rows(session_factory))["habilitacao"]
    assert (row.disk_status, row.missing_scans, row.status) == ("ativo", 0, "active")
    assert row.path_canonical == str(deep.resolve()) and row.last_seen_at is not None


# ------------------------------------------------------------------ AC12: worktrees


async def test_worktree_vira_linha_do_pai_e_orfa_so_e_contada(session_factory, disk):
    main = make_repo(disk.pessoal / "app")
    _git(main, "worktree", "add", "-b", "feat", str(disk.pessoal / "wt-app"))
    outside = make_repo(disk.base / "fora" / "outro")
    _git(outside, "worktree", "add", "-b", "feat2", str(disk.pessoal / "wt-orfa"))

    summary = await run_sync(session_factory)
    assert (summary.novos, summary.worktrees, summary.orfas) == (1, 1, 1)
    projects = await rows(session_factory)
    assert set(projects) == {"app"}
    async with session_factory() as session:
        wts = (await session.execute(select(ProjectWorktree))).scalars().all()
    assert len(wts) == 1 and wts[0].project_id == projects["app"].id
    assert wts[0].branch == "feat" and wts[0].disk_status == "ativo"

    again = await run_sync(session_factory)
    assert (again.worktrees, again.orfas, again.novos) == (1, 1, 0)
    async with session_factory() as session:
        assert (await session.execute(select(func.count()).select_from(ProjectWorktree))).scalar_one() == 1


async def test_worktree_removida_fica_nao_encontrada(session_factory, disk):
    main = make_repo(disk.pessoal / "app")
    wt = disk.pessoal / "wt-app"
    _git(main, "worktree", "add", "-b", "feat", str(wt))
    await run_sync(session_factory)
    shutil.rmtree(wt)
    await run_sync(session_factory)
    async with session_factory() as session:
        row = (await session.execute(select(ProjectWorktree))).scalar_one()
    assert row.disk_status == "nao_encontrado"


# ------------------------------------------------------------------ AC13: colisão de nome


async def test_colisao_de_nome_entre_raizes_nao_quebra_e_os_dois_ficam_resolviveis(session_factory, disk):
    make_repo(disk.pessoal / "infra")
    make_repo(disk.corp / "infra")
    make_repo(disk.pessoal / "Infra")
    summary = await run_sync(session_factory)
    assert summary.novos == 3
    projects = await rows(session_factory)
    assert len(projects) == 3
    assert len({p.id for p in projects.values()}) == 3
    assert len({n.casefold() for n in projects}) == 3
    assert all("infra" in [a.casefold() for a in p.aliases] for p in projects.values())


async def test_colisao_persistente_usa_hash_curto_do_caminho(session_factory, disk):
    make_repo(disk.pessoal / "infra")
    async with session_factory() as session:
        session.add_all([Project(id="i1", name="infra"), Project(id="i2", name="pessoal/infra")])
        await session.commit()
    await run_sync(session_factory)
    names = set(await rows(session_factory))
    created = names - {"infra", "pessoal/infra"}
    assert len(created) == 1 and next(iter(created)).startswith("pessoal/infra-")


# ------------------------------------------------------------------ AC14: grupo restrito


async def test_corp_e_rotulo_desconhecido_nascem_restritos(session_factory, disk, monkeypatch):
    extra = disk.base / "Outro"
    extra.mkdir()
    monkeypatch.setenv("PROJECT_SCAN_ROOTS", f"pessoal={disk.pessoal}:corp={disk.corp}:novo={extra}")
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", os.pathsep.join(str(p) for p in (disk.pessoal, disk.corp, extra)))
    make_repo(disk.pessoal / "livre")
    make_repo(disk.corp / "trabalho")
    make_repo(extra / "misterio")
    summary = await run_sync(session_factory)
    projects = await rows(session_factory)
    assert [projects[n].risk for n in ("livre", "trabalho", "misterio")] == ["normal", "restricted", "restricted"]
    assert projects["trabalho"].project_group == "corp"
    assert summary.novos_nomes == ["livre"] and summary.novos_restritos == 2


# ------------------------------------------------------------------ AC16: sem caminho nem nome em log/auditoria


async def test_log_e_auditoria_sem_caminho_nome_ou_remote(session_factory, disk, caplog):
    make_repo(disk.pessoal / "projeto-sigiloso", "https://github.com/org-secreta/repo-secreto.git")
    make_repo(disk.corp / "trabalho-sigiloso")
    caplog.set_level(logging.DEBUG, logger="app")
    await run_sync(session_factory, trigger="boot")
    gone = disk.pessoal / "projeto-sigiloso"
    shutil.rmtree(gone)
    await run_sync(session_factory, trigger="timer")
    await run_sync(session_factory, trigger="timer")

    async with session_factory() as session:
        audits = (await session.execute(select(AuditLog).where(AuditLog.action == "projects.sync"))).scalars().all()
    app_logs = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("app."))
    assert "project_sync:" in app_logs and "repo_scan:" in app_logs
    blob = json.dumps([a.metadata_json for a in audits]) + app_logs
    for forbidden in (str(disk.base), "sigiloso", "org-secreta", "repo-secreto"):
        assert forbidden not in blob
    assert [a.metadata_json["trigger"] for a in audits] == ["boot", "timer", "timer"]
    assert set(audits[0].metadata_json["roots"]) == {"pessoal", "corp"}


# ------------------------------------------------------------------ execução única e funções puras


async def test_execucao_unica_responde_busy(session_factory, disk):
    async with project_sync._LOCK:
        with pytest.raises(project_sync.SyncBusy):
            await run_sync(session_factory)
    assert project_sync.is_running() is False


async def test_trigger_invalido_e_recusado(session_factory):
    async with session_factory() as session:
        with pytest.raises(ValueError):
            await project_sync.sync_projects(session, trigger="qualquer")


async def test_resposta_invalida_do_host_nao_altera_nada(session_factory, disk, monkeypatch):
    make_repo(disk.pessoal / "alpha")
    await run_sync(session_factory)

    async def lixo(**_kwargs):
        return {"status": "erro", "repos": "nada"}

    monkeypatch.setattr(desktop_host, "scan_projects", lixo)
    summary = await run_sync(session_factory)
    assert (summary.status, summary.reason) == ("host_indisponivel", "resposta_invalida")
    assert (await rows(session_factory))["alpha"].disk_status == "ativo"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://github.com/o/r.git", "https://github.com/o/r.git"),
        ("git@github.com:o/r.git", "git@github.com:o/r.git"),
        ("ssh://git@host.example/o/r", None),
        ("https://usuario:token@host.example/x", None),
        ("https://token@host.example/x", None),
        ("file:///x", None),
        ("/caminho/local", None),
        ("deploy@host.example:o/r.git", None),
        ("x" * 400, None),
        (None, None),
    ],
)
def test_clean_remote_descarta_credencial_e_esquema_estranho(raw, expected):
    assert project_sync.clean_remote(raw) == expected


@pytest.mark.parametrize(
    ("remote", "provider"),
    [
        ("https://github.com/o/r", "github"),
        ("git@github.com:o/r.git", "github"),
        ("https://dev.azure.com/org/p/_git/r", "azure"),
        ("git@ssh.dev.azure.com:v3/org/p/r", "azure"),
        ("https://org.visualstudio.com/p/_git/r", "azure"),
        ("https://gitlab.com/o/r", None),
        (None, None),
    ],
)
def test_provider_inferido_do_host_do_remote(remote, provider):
    assert project_sync.infer_provider(remote) == provider


def test_host_form_devolve_o_home_do_container_como_til(monkeypatch):
    monkeypatch.setenv("PROJECTS_HOME", "/home-do-container")
    assert project_sync.host_form("/home-do-container/Pessoal/x") == "~/Pessoal/x"
    assert project_sync.host_form("/home-do-container") == "~"
    assert project_sync.host_form("/outro/lugar/x") == "/outro/lugar/x"
    assert project_sync.host_form("/home-do-container-outro/x") == "/home-do-container-outro/x"


def test_slug_e_rotulos():
    assert project_sync.slugify("Pessoal/Obra Á.I") == "pessoal-obra-a-i"
    assert project_sync.slugify("///") == "projeto"
    assert project_sync.is_restricted_label("Pessoal") is False
    assert project_sync.is_restricted_label("corp") and project_sync.is_restricted_label(None)
