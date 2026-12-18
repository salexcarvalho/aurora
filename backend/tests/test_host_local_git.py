"""Agente `git` do host agent (Estúdio de Prompt v3): verbo `worktree.add` (R2) e `vscode.claude.open` em worktree.

Usa repositórios git REAIS e temporários (sem rede, sem remoto de verdade): `origin/main` é uma ref local criada com
`update-ref`. O catálogo (`config/projects.yaml`) é um arquivo temporário apontado por `PROJECTS_CATALOG_FILE`. O que
se prova: criação da worktree em `.claude/worktrees`, base na branch padrão, sem tracking e sem push/fetch, validação
estrita da branch, recusa de projeto restrito (inclusive aninhado) e de catálogo ausente, idempotência, e que o
`claude.open` só abre worktree pessoal e já existente.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.host_local import dispatch, models, registry
from app.host_local.executors import git as git_executor
from app.host_local.executors import launch, vscode
from app.host_local.manifest import get_manifest
from app.services import aurora_policy

PROJECT_ID = "a" * 24
BRANCH = "aurora/estudio-exportar-csv-ab12cd34"
SLUG = "estudio-exportar-csv-ab12cd34"
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, **GIT_ENV},
    )
    return result.stdout.strip()


def _make_repo(path: Path, *, remote_main: bool = True) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-b", "main")
    (path / "README.md").write_text("base\n", encoding="utf-8")
    _git(path, "add", "README.md")
    _git(path, "commit", "-m", "base")
    if remote_main:
        _git(path, "update-ref", "refs/remotes/origin/main", "HEAD")
    return path


def _catalog(tmp_path: Path, *entries: dict) -> Path:
    lines = ["version: 1", "projects:"]
    for index, entry in enumerate(entries):
        lines += [f"- id: p{index}", f"  name: {entry.get('name', f'Projeto {index}')}"]
        lines += [f"  path: {entry['path']}"]
        lines += [f"  default_branch: {entry.get('default_branch', 'main')}"]
        lines += [f"  risk: {entry.get('risk', 'normal')}", f"  group: {entry.get('group', 'pessoal')}"]
    file = tmp_path / "projects.yaml"
    file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return file


@pytest.fixture(autouse=True)
def local_flags(monkeypatch):
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_GIT_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_VSCODE_ENABLED", "true")
    monkeypatch.setattr(launch, "ensure_powershell", lambda: None)
    registry.reset_cache()


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Projeto pessoal real (`repo`), catálogo com ele e `resolve_project` do host apontando para ele."""
    repo = _make_repo(tmp_path / "pessoal")
    monkeypatch.setenv("PROJECTS_CATALOG_FILE", str(_catalog(tmp_path, {"path": str(repo), "name": "Pessoal"})))
    monkeypatch.setattr(git_executor, "resolve_project", lambda _pid: (SimpleNamespace(name="Pessoal"), repo.resolve()))
    return SimpleNamespace(repo=repo.resolve(), tmp=tmp_path)


@pytest.fixture
def git_calls(monkeypatch):
    """Registra cada `git` chamado pelo executor (sem trocar a execução real)."""
    calls: list[tuple[str, ...]] = []
    real = git_executor._git

    async def spy(repo, *args):
        calls.append(args)
        return await real(repo, *args)

    monkeypatch.setattr(git_executor, "_git", spy)
    return calls


async def _run(agent: str, verb: str, params: dict) -> models.LocalActionResult:
    spec, capability = dispatch.resolve(agent, verb)
    return await dispatch.execute(spec, capability, dispatch.check_params(capability, params))


async def _add(branch: str = BRANCH) -> models.LocalActionResult:
    return await _run("git", "worktree.add", {"project_id": PROJECT_ID, "branch": branch})


# --------------------------------------------------------------------------- manifesto e política


def test_manifesto_declara_git_worktree_add_como_r2_sem_frase_de_voz_e_a_politica_confere():
    spec = get_manifest().agents["git"]
    capability = spec.capability("worktree.add")
    assert capability is not None and capability.risk == "R2" and capability.triggers == []
    assert (
        not capability.destructive
        and capability.confirm_phrase is None
        and spec.enabled_flag == "LOCAL_AGENT_GIT_ENABLED"
    )
    assert aurora_policy.LOCAL_HOST_RISK["local.git.worktree.add"].value == "R2"
    decision = aurora_policy.check("host:local.git.worktree.add", {"declared_risk": "R0"})
    assert decision.needs_approval  # declarar menos no manifesto nunca rebaixa o piso


def test_so_o_botao_aprovar_e_executar_dispara_o_verbo():
    from app.services import local_agents

    assert ("git", "worktree.add") in local_agents.CONFIRMED_VERBS


# --------------------------------------------------------------------------- criação


@pytest.mark.asyncio
async def test_cria_a_worktree_dentro_do_repo_na_base_remota_sem_tracking_sem_push(env, git_calls):
    result = await _add()
    assert result.status == "ok", result
    target = env.repo / ".claude" / "worktrees" / SLUG
    assert (target / ".git").is_file() and (target / "README.md").exists()
    assert result.evidence["branch"] == BRANCH and result.evidence["worktree"] == SLUG
    assert result.evidence["base"] == "main" and result.evidence["reused"] is False
    assert _git(target, "rev-parse", "HEAD") == _git(env.repo, "rev-parse", "refs/remotes/origin/main")
    assert _git(target, "branch", "--show-current") == BRANCH
    with pytest.raises(subprocess.CalledProcessError):  # --no-track: nada de upstream para `origin/main`
        _git(env.repo, "config", "--get", f"branch.{BRANCH}.merge")
    flat = [" ".join(call) for call in git_calls]
    assert not any(word in line for line in flat for word in ("push", "fetch", "pull", "remote update"))
    add = next(call for call in git_calls if "worktree" in call and "add" in call)
    assert "--no-track" in add and add[add.index("-b") + 1] == BRANCH


@pytest.mark.asyncio
async def test_hook_post_checkout_do_repo_nao_executa_na_criacao_da_worktree(env):
    sentinel = env.tmp / "hook-rodou"
    hook = env.repo / ".git" / "hooks" / "post-checkout"
    hook.write_text(f'#!/bin/sh\ntouch "{sentinel}"\n', encoding="utf-8")
    hook.chmod(0o755)
    result = await _add()
    assert result.status == "ok", result
    assert (env.repo / ".claude" / "worktrees" / SLUG / "README.md").exists()
    assert not sentinel.exists()


@pytest.mark.asyncio
async def test_env_do_git_nao_herda_variaveis_git_do_processo(env, monkeypatch):
    monkeypatch.setenv("GIT_DIR", str(env.tmp / "outro-git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(env.tmp / "outro-wt"))
    monkeypatch.setenv("GIT_SSH_COMMAND", "ssh -o ProxyCommand=evil")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    seen: list[dict[str, str]] = []
    real = git_executor.desktop_host.run_argv

    async def spy(argv, *, env=None, timeout):
        seen.append(dict(env or {}))
        return await real(argv, env=env, timeout=timeout)

    monkeypatch.setattr(git_executor.desktop_host, "run_argv", spy)
    result = await _add()
    assert result.status == "ok", result  # com GIT_DIR herdado o git falharia ou agiria em outro repositório
    assert seen
    for passed in seen:
        assert not {name for name in passed if name.startswith("GIT_CONFIG_") and name != "GIT_CONFIG_NOSYSTEM"}
        assert "GIT_DIR" not in passed and "GIT_WORK_TREE" not in passed and "GIT_SSH_COMMAND" not in passed
        assert passed["GIT_TERMINAL_PROMPT"] == "0" and passed["GIT_CONFIG_NOSYSTEM"] == "1"


@pytest.mark.asyncio
async def test_a_pasta_de_worktrees_fica_fora_do_git_status_do_repo(env):
    assert (await _add()).status == "ok"
    assert "worktrees" not in _git(env.repo, "status", "--porcelain")
    exclude = (env.repo / ".git" / "info" / "exclude").read_text()
    assert exclude.splitlines().count("/.claude/worktrees/") == 1
    other = "aurora/estudio-outro-00000000"
    assert (await _add(other)).status == "ok"
    assert (env.repo / ".git" / "info" / "exclude").read_text().splitlines().count("/.claude/worktrees/") == 1


@pytest.mark.asyncio
async def test_repetir_o_mesmo_pedido_reaproveita_sem_tocar_em_nada(env, git_calls):
    assert (await _add()).evidence["reused"] is False
    git_calls.clear()
    again = await _add()
    assert again.status == "ok" and again.evidence["reused"] is True
    assert not any("add" in call and "worktree" in call for call in git_calls)


@pytest.mark.asyncio
async def test_sem_origin_usa_a_branch_base_local(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path / "semremoto", remote_main=False)
    monkeypatch.setenv("PROJECTS_CATALOG_FILE", str(_catalog(tmp_path, {"path": str(repo)})))
    monkeypatch.setattr(git_executor, "resolve_project", lambda _pid: (SimpleNamespace(name="P"), repo.resolve()))
    assert (await _add()).status == "ok"
    assert (repo / ".claude" / "worktrees" / SLUG / "README.md").exists()


@pytest.mark.asyncio
async def test_base_inexistente_recusa_sem_criar_nada(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path / "semmain")
    monkeypatch.setenv(
        "PROJECTS_CATALOG_FILE", str(_catalog(tmp_path, {"path": str(repo), "default_branch": "develop"}))
    )
    monkeypatch.setattr(git_executor, "resolve_project", lambda _pid: (SimpleNamespace(name="P"), repo.resolve()))
    result = await _add()
    assert result.status == "error" and result.error_code == models.INVALID_PARAMS
    assert not (repo / ".claude" / "worktrees" / SLUG).exists()


@pytest.mark.asyncio
async def test_branch_ou_pasta_ja_existentes_recusam(env):
    _git(env.repo, "branch", BRANCH)
    taken = await _add()
    assert taken.status == "error" and taken.error_code == models.INVALID_PARAMS
    _git(env.repo, "branch", "-D", BRANCH)
    (env.repo / ".claude" / "worktrees" / SLUG).mkdir(parents=True)
    folder = await _add()
    assert folder.status == "error" and folder.error_code == models.INVALID_PARAMS


@pytest.mark.asyncio
async def test_so_repositorio_principal_e_nunca_dentro_de_symlink(env):
    (env.repo / ".claude").symlink_to(env.tmp)
    result = await _add()
    assert result.status == "error" and result.error_code == models.INVALID_PARAMS
    assert not (env.tmp / "worktrees").exists()


@pytest.mark.asyncio
async def test_falha_do_git_vira_erro_tipado_sem_vazar_saida(env, monkeypatch):
    real = git_executor._git

    async def failing(repo, *args):
        if "add" in args and "worktree" in args:
            return 128, "fatal: segredo-no-caminho /home/x"
        return await real(repo, *args)

    monkeypatch.setattr(git_executor, "_git", failing)
    result = await _add()
    assert result.status == "error" and result.error_code == models.INTERNAL
    assert "segredo" not in result.speech and "/home" not in result.speech


@pytest.mark.asyncio
async def test_timeout_do_git_mata_o_processo_e_vira_resultado_de_timeout(env, tmp_path, monkeypatch):
    script = tmp_path / "bin" / "git"
    script.parent.mkdir()
    script.write_text(f'#!/usr/bin/env bash\necho $$ > "{tmp_path}/gitpid"\nsleep 30\n', encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{script.parent}:{os.environ['PATH']}")
    monkeypatch.setattr(git_executor, "GIT_TIMEOUT_SECONDS", 0.3)
    with pytest.raises(TimeoutError):
        await git_executor._git(env.repo, "status")
    await asyncio.sleep(0.1)
    with pytest.raises(ProcessLookupError):
        os.kill(int((tmp_path / "gitpid").read_text()), 0)


# --------------------------------------------------------------------------- validação da branch


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "branch",
    [
        "aurora/../escape",
        "aurora/a..b",
        "-aurora/x",
        "--upload-pack=x",
        "main",
        "aurora/",
        "aurora/A",
        "aurora/a--b",
        "aurora/a-",
        "aurora/-a",
        "aurora/a b",
        "aurora/a.lock",
        "aurora/a/b",
        "aurora/ação",
        "aurora/a;rm",
        "aurora/a\nb",
        "aurora/" + "a" * 80,
        "refs/heads/aurora/x",
    ],
)
async def test_branch_invalida_nao_chega_ao_git(env, git_calls, branch):
    try:
        result = await _add(branch)
    except dispatch.RouteError as exc:
        assert exc.status_code == 422
    else:
        assert result.status == "error" and result.error_code == models.INVALID_PARAMS
    assert git_calls == []
    assert not (env.repo / ".claude").exists()


def test_regex_da_branch_e_linear_em_entrada_hostil():
    hostile = "aurora/" + "a-" * 5000 + "!"
    assert git_executor.BRANCH_RE.fullmatch(hostile) is None


@pytest.mark.asyncio
async def test_project_id_precisa_ser_o_hash_do_catalogo(env):
    with pytest.raises(dispatch.RouteError):
        await _run("git", "worktree.add", {"project_id": "../x", "branch": BRANCH})
    with pytest.raises(dispatch.RouteError):
        await _run("git", "worktree.add", {"project_id": PROJECT_ID, "branch": BRANCH, "path": "/tmp/x"})


# --------------------------------------------------------------------------- projeto restrito e catálogo


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "entry",
    [
        {"risk": "restricted", "group": "pessoal"},
        {"risk": "normal", "group": "corp"},
        {"risk": "normal", "group": "Corp"},
    ],
    ids=["risk-restricted", "grupo-corp", "grupo-Corp-maiusculo"],
)
async def test_projeto_restrito_e_recusado_no_host_sem_chamar_git(tmp_path, monkeypatch, git_calls, entry):
    repo = _make_repo(tmp_path / "restrito")
    monkeypatch.setenv("PROJECTS_CATALOG_FILE", str(_catalog(tmp_path, {"path": str(repo), **entry})))
    monkeypatch.setattr(git_executor, "resolve_project", lambda _pid: (SimpleNamespace(name="R"), repo.resolve()))
    result = await _add()
    assert result.status == "denied" and result.error_code == models.POLICY_DENIED
    assert git_calls == [] and not (repo / ".claude").exists()


@pytest.mark.asyncio
async def test_repositorio_dentro_de_projeto_restrito_tambem_e_recusado(tmp_path, monkeypatch, git_calls):
    outer = tmp_path / "corp"
    inner = _make_repo(outer / "api")
    monkeypatch.setenv(
        "PROJECTS_CATALOG_FILE",
        str(_catalog(tmp_path, {"path": str(outer), "risk": "restricted", "group": "corp"}, {"path": str(inner)})),
    )
    monkeypatch.setattr(git_executor, "resolve_project", lambda _pid: (SimpleNamespace(name="I"), inner.resolve()))
    result = await _add()
    assert result.status == "denied" and git_calls == []


@pytest.mark.asyncio
async def test_projeto_fora_do_catalogo_e_catalogo_ilegivel_recusam(env, monkeypatch, tmp_path, git_calls):
    monkeypatch.setenv("PROJECTS_CATALOG_FILE", str(_catalog(tmp_path, {"path": str(tmp_path / "outro")})))
    missing = await _add()
    assert missing.status == "denied" and "catálogo" in missing.speech
    monkeypatch.setenv("PROJECTS_CATALOG_FILE", str(tmp_path / "nao-existe.yaml"))
    unreadable = await _add()
    assert unreadable.status == "denied" and git_calls == []
    (tmp_path / "ruim.yaml").write_text("projects: [", encoding="utf-8")
    monkeypatch.setenv("PROJECTS_CATALOG_FILE", str(tmp_path / "ruim.yaml"))
    assert (await _add()).status == "denied"


@pytest.mark.asyncio
async def test_clone_que_ja_e_worktree_nao_vira_pai_de_outra(env, monkeypatch):
    assert (await _add()).status == "ok"
    inner = env.repo / ".claude" / "worktrees" / SLUG
    monkeypatch.setenv("PROJECTS_CATALOG_FILE", str(_catalog(env.tmp, {"path": str(inner)})))
    monkeypatch.setattr(git_executor, "resolve_project", lambda _pid: (SimpleNamespace(name="W"), inner.resolve()))
    result = await _add("aurora/estudio-outra-11111111")
    assert result.status == "error" and result.error_code == models.INVALID_PARAMS


# --------------------------------------------------------------------------- vscode.claude.open em worktree


@pytest.fixture
def opener(env, monkeypatch):
    monkeypatch.setattr(vscode, "resolve_project", lambda _pid: (SimpleNamespace(name="Pessoal"), env.repo))
    monkeypatch.setattr(vscode, "SETTLE_SECONDS", 0)
    monkeypatch.setattr(vscode.shutil, "which", lambda _name: "/usr/bin/code")
    launched: list[tuple[str, ...]] = []

    async def fake_launch(*argv):
        launched.append(argv)

    monkeypatch.setattr(vscode.desktop_host, "_launch_detached", fake_launch)
    return launched


OPEN = {"project_id": PROJECT_ID, "prompt_enc": "Ol%C3%A1"}


@pytest.mark.asyncio
async def test_claude_open_abre_a_worktree_criada_e_nao_o_workspace(env, opener):
    assert (await _add()).status == "ok"
    (env.repo / "x.code-workspace").write_text("{}", encoding="utf-8")
    result = await _run("vscode", "claude.open", {**OPEN, "worktree": SLUG, "use_workspace": True})
    assert result.status == "ok" and result.evidence["target"] == "worktree" and result.evidence["workspace"] == ""
    assert opener[0] == ("/usr/bin/code", "--reuse-window", str((env.repo / ".claude" / "worktrees" / SLUG).resolve()))
    assert opener[1][1] == "--open-url" and opener[1][2].endswith("prompt=Ol%C3%A1")


@pytest.mark.asyncio
async def test_claude_open_recusa_worktree_inexistente_ou_nome_perigoso_sem_abrir_nada(env, opener):
    for slug in ("nao-existe", "..", "a/b", "-x", "A", "a" * 81):
        try:
            result = await _run("vscode", "claude.open", {**OPEN, "worktree": slug})
        except dispatch.RouteError as exc:
            assert exc.status_code == 422
        else:
            assert result.status == "error" and result.error_code == models.INVALID_PARAMS
    assert opener == []


@pytest.mark.asyncio
async def test_claude_open_nao_abre_pasta_que_nao_e_worktree_nem_symlink(env, opener):
    folder = env.repo / ".claude" / "worktrees" / "solta"
    folder.mkdir(parents=True)
    plain = await _run("vscode", "claude.open", {**OPEN, "worktree": "solta"})
    assert plain.status == "error" and opener == []
    (env.repo / ".claude" / "worktrees" / "link").symlink_to(env.tmp)
    linked = await _run("vscode", "claude.open", {**OPEN, "worktree": "link"})
    assert linked.status == "error" and opener == []


@pytest.mark.asyncio
async def test_claude_open_em_worktree_de_projeto_restrito_e_recusado(env, opener, monkeypatch):
    assert (await _add()).status == "ok"
    monkeypatch.setenv(
        "PROJECTS_CATALOG_FILE",
        str(_catalog(env.tmp, {"path": str(env.repo), "risk": "restricted", "group": "corp"})),
    )
    result = await _run("vscode", "claude.open", {**OPEN, "worktree": SLUG})
    assert result.status == "denied" and opener == []
