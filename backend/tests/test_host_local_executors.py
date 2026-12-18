"""Executores dos agentes locais F1 com subprocess/launcher mockado."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.host_local import dispatch, models, registry
from app.host_local.executors import launch
from app.host_local.manifest import get_manifest

TEAMS_URL = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abc/0?context=%7b%7d"
PROJECT_ID = "a" * 24


@pytest.fixture(autouse=True)
def local_flags(monkeypatch):
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    for flag in ("SYSTEM", "CHROME", "VSCODE", "TEAMS"):
        monkeypatch.setenv(f"LOCAL_AGENT_{flag}_ENABLED", "true")
    monkeypatch.setattr(launch, "ensure_powershell", lambda: None)
    registry.reset_cache()


class FakeShell:
    """Captura o argv do powershell sem executar nada."""

    def __init__(self, code=0, out="4321", err=""):
        self.calls: list[tuple[str, ...]] = []
        self.result = (code, out, err)

    async def __call__(self, *argv):
        self.calls.append(argv)
        return self.result

    @property
    def command(self) -> str:
        return self.calls[-1][-1]


@pytest.fixture
def shell(monkeypatch):
    fake = FakeShell()
    monkeypatch.setattr(launch.desktop_host, "_run_host_command", fake)
    return fake


async def _run(agent: str, verb: str, params: dict) -> models.LocalActionResult:
    spec, capability = dispatch.resolve(agent, verb)
    return await dispatch.execute(spec, capability, dispatch.check_params(capability, params))


async def _rejected(agent: str, verb: str, params: dict) -> None:
    """Rejeitado na validação do esquema (422) ou pelo executor (resultado de erro INVALID_PARAMS)."""
    try:
        result = await _run(agent, verb, params)
    except dispatch.RouteError as exc:
        assert exc.status_code == 422
        return
    assert result.status == "error" and result.error_code == models.INVALID_PARAMS


async def test_chrome_open_ok_with_pid_evidence(shell):
    result = await _run("chrome", "app.open", {})
    assert (result.status, result.evidence) == ("ok", {"pid": 4321})
    assert result.risk == "R0" and result.untrusted is False
    assert shell.calls[0][0] == "powershell.exe"
    assert "Start-Process 'chrome.exe'" in shell.command


async def test_chrome_open_without_pid_is_unverified_not_ok(monkeypatch):
    monkeypatch.setattr(launch.desktop_host, "_run_host_command", FakeShell(out=""))
    result = await _run("chrome", "app.open", {})
    assert result.status == "unverified" and result.error_code == models.UNVERIFIED
    assert "Abri" not in result.speech


async def test_chrome_url_open_evidence_has_host_only(shell):
    result = await _run("chrome", "url.open", {"url": "https://example.com/a/b?token=segredo"})
    assert result.status == "ok"
    assert result.evidence == {"host": "example.com", "pid": 4321}
    assert "segredo" not in result.speech and "segredo" not in str(result.evidence)
    assert "-ArgumentList 'https://example.com/a/b?token=segredo'" in shell.command


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "file:///etc/passwd",
        "https://exa mple.com",
        "https://x.com/'; calc #",
        'https://x.com/"a',
    ],
)
async def test_chrome_url_open_rejects_dangerous_urls(shell, url):
    await _rejected("chrome", "url.open", {"url": url})
    assert shell.calls == []


async def test_failed_start_process_is_error_not_ok(monkeypatch):
    monkeypatch.setattr(launch.desktop_host, "_run_host_command", FakeShell(code=1, out="", err="boom"))
    result = await _run("chrome", "app.open", {})
    assert result.status == "error" and result.error_code == models.APP_NOT_FOUND


async def test_powershell_missing_is_unavailable(monkeypatch):
    def missing():
        raise models.LocalActionError(models.HOST_UNAVAILABLE, "sem powershell", status="unavailable")

    monkeypatch.setattr(launch, "ensure_powershell", missing)
    result = await _run("chrome", "app.open", {})
    assert result.status == "unavailable" and result.error_code == models.HOST_UNAVAILABLE


async def test_system_app_open_uses_manifest_executable(shell):
    result = await _run("system", "app.open", {"app": "calculadora"})
    assert result.status == "ok" and result.evidence["app"] == "calculadora"
    assert "Start-Process 'calc.exe'" in shell.command


async def test_system_app_open_rejects_app_outside_allowlist(shell):
    with pytest.raises(dispatch.RouteError) as exc:
        await _run("system", "app.open", {"app": "cmd.exe"})
    assert exc.value.status_code == 422
    assert shell.calls == []


async def test_system_folder_open_uses_explorer_with_catalog_path(monkeypatch, shell, tmp_path):
    from app.host_local.executors import system

    monkeypatch.setattr(system, "resolve_project", lambda pid: (SimpleNamespace(name="aurora"), tmp_path))
    monkeypatch.setattr(system.desktop_host, "windows_path_for", lambda path: "\\\\wsl$\\Ubuntu\\home\\x y\\aurora")
    result = await _run("system", "folder.open", {"project_id": PROJECT_ID})
    assert result.status == "ok" and result.evidence["folder"] == "aurora"
    assert "Start-Process 'explorer.exe'" in shell.command
    assert '"\\\\wsl$\\Ubuntu\\home\\x y\\aurora"' in shell.command


async def test_system_folder_open_unknown_project_is_error(monkeypatch, shell):
    from app.host_local.executors import system

    def not_found(_pid):
        raise models.LocalActionError(models.INVALID_PARAMS, "Projeto não encontrado ou removido.")

    monkeypatch.setattr(system, "resolve_project", not_found)
    result = await _run("system", "folder.open", {"project_id": PROJECT_ID})
    assert result.status == "error" and shell.calls == []


@pytest.mark.parametrize("project_id", ["abc", "A" * 24, "g" * 24, "a" * 24 + ";ls", "--help"])
async def test_project_id_must_be_catalog_hash(shell, project_id):
    with pytest.raises(dispatch.RouteError):
        await _run("system", "folder.open", {"project_id": project_id})


async def test_teams_meeting_join_opens_link_only_with_host_evidence(shell):
    result = await _run("teams", "meeting.join", {"url": TEAMS_URL})
    assert result.status == "ok"
    assert result.evidence == {"host": "teams.microsoft.com", "handoff": "accepted"}
    assert "context" not in result.speech and "meeting_abc" not in result.speech
    assert "Falta você entrar" in result.speech


@pytest.mark.parametrize(
    "url",
    [
        "http://teams.microsoft.com/l/meetup-join/x",
        "https://evil.com/l/meetup-join/x",
        "https://teams.microsoft.com.evil.com/l/meetup-join/x",
        "https://teams.microsoft.com/outro/caminho",
    ],
)
async def test_teams_meeting_join_rejects_foreign_links(shell, url):
    await _rejected("teams", "meeting.join", {"url": url})
    assert shell.calls == []


async def test_teams_app_open_uses_manifest_protocol(shell):
    result = await _run("teams", "app.open", {})
    assert result.status == "ok" and "Start-Process 'msteams:'" in shell.command


@pytest.fixture
def code_env(monkeypatch, tmp_path):
    from app.host_local.executors import vscode

    project = tmp_path / "aurora"
    (project / "src").mkdir(parents=True)
    (project / "src" / "main.py").write_text("x", encoding="utf-8")
    (project / ".env").write_text("SECRET=1", encoding="utf-8")
    (tmp_path / "fora.txt").write_text("x", encoding="utf-8")
    (project / "link.txt").symlink_to(tmp_path / "fora.txt")
    monkeypatch.setattr(vscode, "resolve_project", lambda pid: (SimpleNamespace(name="aurora"), project.resolve()))
    monkeypatch.setattr(vscode.shutil, "which", lambda name: "/usr/bin/code")
    launched: list[tuple[str, ...]] = []

    async def fake_launch(*argv):
        launched.append(argv)

    monkeypatch.setattr(vscode.desktop_host, "_launch_detached", fake_launch)

    async def fake_open_vscode(*, cwd, prefer_wsl):
        launched.append(("open_vscode", cwd))
        return {"status": "ok"}

    monkeypatch.setattr(vscode.desktop_host, "_open_vscode", fake_open_vscode)
    return launched


async def test_vscode_project_open_reuses_desktop_host_helper(code_env, tmp_path):
    result = await _run("vscode", "project.open", {"project_id": PROJECT_ID})
    assert result.status == "ok" and result.evidence == {"project": "aurora", "launcher": "code-cli"}
    assert code_env == [("open_vscode", str((tmp_path / "aurora").resolve()))]


async def test_vscode_file_open_launches_argv_list_without_shell(code_env, tmp_path):
    result = await _run("vscode", "file.open", {"project_id": PROJECT_ID, "file": "src/main.py"})
    root = (tmp_path / "aurora").resolve()
    assert result.status == "ok" and result.evidence["file"] == "main.py"
    assert code_env == [("/usr/bin/code", "--reuse-window", str(root), str(root / "src" / "main.py"))]


async def test_vscode_file_open_accepts_lowercase_spoken_name(code_env, tmp_path):
    (tmp_path / "aurora" / "README.md").write_text("x", encoding="utf-8")
    (tmp_path / "aurora" / "src" / "Util.py").write_text("x", encoding="utf-8")
    root = (tmp_path / "aurora").resolve()
    for spoken, real in (("readme.md", "README.md"), ("SRC/util.py", "src/Util.py")):
        result = await _run("vscode", "file.open", {"project_id": PROJECT_ID, "file": spoken})
        assert result.status == "ok" and code_env[-1][-1] == str(root / real)


@pytest.mark.parametrize("file", ["../fora.txt", "/etc/passwd", ".env", "link.txt", "nao-existe.py", "src"])
async def test_vscode_file_open_rejects_unsafe_files(code_env, file):
    result = await _run("vscode", "file.open", {"project_id": PROJECT_ID, "file": file})
    assert result.status == "error" and result.error_code == models.INVALID_PARAMS
    assert code_env == []


@pytest.mark.parametrize("file", ["a;rm -rf", "$(id)", "a && b", "a\nb", "--goto", "`x`", "a|b"])
async def test_vscode_file_open_rejects_shell_metacharacters(code_env, file):
    with pytest.raises(dispatch.RouteError):
        await _run("vscode", "file.open", {"project_id": PROJECT_ID, "file": file})
    assert code_env == []


async def test_vscode_without_cli_is_unavailable(code_env, monkeypatch):
    from app.host_local.executors import vscode

    monkeypatch.setattr(vscode.shutil, "which", lambda name: None)
    result = await _run("vscode", "project.open", {"project_id": PROJECT_ID})
    assert result.status == "unavailable" and result.error_code == models.HOST_UNAVAILABLE


async def test_executor_timeout_and_crash_become_typed_results(monkeypatch):
    spec, capability = dispatch.resolve("chrome", "app.open")

    async def slow(_spec, _params):
        import asyncio

        await asyncio.sleep(5)

    async def crash(_spec, _params):
        raise RuntimeError("detalhe interno com segredo")

    monkeypatch.setitem(dispatch._EXECUTORS, "chrome", {"app.open": slow})
    fast = capability.model_copy(update={"timeout_ms": 10})
    assert (await dispatch.execute(spec, fast, {})).status == "timeout"
    monkeypatch.setitem(dispatch._EXECUTORS, "chrome", {"app.open": crash})
    crashed = await dispatch.execute(spec, capability, {})
    assert crashed.status == "error" and "segredo" not in crashed.speech


def test_resolve_unknown_agent_or_verb_is_404():
    for agent, verb in (("nope", "app.open"), ("chrome", "page.read"), ("chrome", "tabs.list")):
        with pytest.raises(dispatch.RouteError) as exc:
            dispatch.resolve(agent, verb)
        assert exc.value.status_code == 404


def test_every_manifest_verb_has_an_executor():
    for agent_id, spec in get_manifest().agents.items():
        assert {cap.verb for cap in spec.capabilities} == set(dispatch._EXECUTORS[agent_id])


def test_flags_default_off_give_actionable_503(monkeypatch):
    monkeypatch.delenv("LOCAL_AGENTS_ENABLED")
    with pytest.raises(dispatch.RouteError) as exc:
        dispatch.resolve("chrome", "app.open")
    assert exc.value.status_code == 503 and "LOCAL_AGENTS_ENABLED=true" in exc.value.detail
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_CHROME_ENABLED", "false")
    with pytest.raises(dispatch.RouteError) as exc:
        dispatch.resolve("chrome", "app.open")
    assert "LOCAL_AGENT_CHROME_ENABLED=true" in exc.value.detail


# --- F1b: app.close (R2, fechamento gracioso) e screen.read (R2, OCR existente) -----------------------------


async def test_system_app_close_is_graceful_and_reports_closed(shell):
    shell.result = (0, "closed", "")
    result = await _run("system", "app.close", {"app": "spotify"})
    assert result.status == "ok" and result.evidence == {"app": "spotify", "closed": True}
    assert "CloseMainWindow" in shell.command and "'spotify'" in shell.command
    assert "Stop-Process" not in shell.command and "taskkill" not in shell.command.lower()


@pytest.mark.parametrize(
    ("out", "status", "code"),
    [
        ("not_running", "error", models.APP_NOT_FOUND),
        ("many_windows", "error", models.INVALID_PARAMS),
        ("still_open", "unverified", models.UNVERIFIED),
        ("lixo", "error", models.INTERNAL),
    ],
)
async def test_system_app_close_failures_never_claim_success(shell, out, status, code):
    shell.result = (0, out, "")
    result = await _run("system", "app.close", {"app": "spotify"})
    assert (result.status, result.error_code) == (status, code)
    assert "Fechei" not in result.speech


async def test_system_app_close_rejects_app_outside_allowlist(shell):
    await _rejected("system", "app.close", {"app": "explorer"})
    assert shell.calls == []


async def test_system_screen_read_returns_untrusted_redacted_text(monkeypatch):
    from app.host_local.executors import system

    async def fake_read():
        return {"status": "ok", "extracted_text": "linha 1 token ghp_" + "a" * 36}

    monkeypatch.setattr(system.desktop_host, "read_screen_text", fake_read)
    result = await _run("system", "screen.read", {})
    assert result.status == "ok" and result.untrusted is True and result.risk == "R2"
    assert "ghp_" not in result.evidence["text"] and result.evidence["chars"] == len(result.evidence["text"])
    assert "linha 1" not in result.speech  # a fala só diz o tamanho, nunca o conteúdo


async def test_system_screen_read_host_failure_is_unavailable(monkeypatch):
    from app.host_local.executors import system

    async def broken():
        raise system.desktop_host.DesktopHostUnavailable("sem captura")

    monkeypatch.setattr(system.desktop_host, "read_screen_text", broken)
    result = await _run("system", "screen.read", {})
    assert (result.status, result.error_code) == ("unavailable", models.HOST_UNAVAILABLE)


# --- vscode.claude.open (Estúdio de Prompt, fase 4) ----------------------------------------------------------------

CLAUDE_PARAMS = {"project_id": PROJECT_ID, "prompt_enc": "Ol%C3%A1%20mundo"}


@pytest.fixture
def claude_env(code_env, monkeypatch, tmp_path):
    from app.host_local.executors import vscode

    monkeypatch.setattr(vscode, "SETTLE_SECONDS", 0)
    monkeypatch.setattr(vscode.project_catalog, "allowed_roots", lambda: [tmp_path.parent.resolve()])
    return code_env


async def test_claude_open_abre_a_pasta_e_depois_a_uri_com_argv_em_lista(claude_env, tmp_path):
    result = await _run("vscode", "claude.open", CLAUDE_PARAMS)
    assert result.status == "ok" and result.risk == "R2"
    assert claude_env == [
        ("/usr/bin/code", "--reuse-window", str((tmp_path / "aurora").resolve())),
        ("/usr/bin/code", "--open-url", "vscode://anthropic.claude-code/open?prompt=Ol%C3%A1%20mundo"),
    ]
    assert result.evidence == {
        "project": "aurora",
        "launcher": "code-cli",
        "target": "folder",
        "workspace": "",
        "prompt_chars": len("Olá mundo"),
    }
    assert "Olá mundo" not in result.speech


async def test_claude_open_com_workspace_so_da_raiz_do_projeto(claude_env, tmp_path):
    ancestor = tmp_path / "produto.code-workspace"
    ancestor.write_text("{}", encoding="utf-8")
    params = {**CLAUDE_PARAMS, "use_workspace": True}
    result = await _run("vscode", "claude.open", params)
    assert result.evidence["target"] == "folder"  # workspace de ancestral é ignorado
    assert claude_env[0][2] == str((tmp_path / "aurora").resolve())
    own = tmp_path / "aurora" / "aurora.code-workspace"
    own.write_text("{}", encoding="utf-8")
    claude_env.clear()
    result = await _run("vscode", "claude.open", params)
    assert claude_env[0][2] == str(own) and result.evidence["target"] == "workspace"
    assert result.evidence["workspace"] == "aurora.code-workspace"


async def test_claude_open_sem_workspace_abre_a_pasta_mesmo_com_o_toggle(claude_env, tmp_path):
    result = await _run("vscode", "claude.open", {**CLAUDE_PARAMS, "use_workspace": True})
    assert result.status == "ok" and result.evidence["target"] == "folder"
    assert claude_env[0][2] == str((tmp_path / "aurora").resolve())


async def test_claude_open_workspace_ambiguo_nao_escolhe_por_conta_propria(claude_env, tmp_path):
    for name in ("a.code-workspace", "b.code-workspace"):
        (tmp_path / "aurora" / name).write_text("{}", encoding="utf-8")
    result = await _run("vscode", "claude.open", {**CLAUDE_PARAMS, "use_workspace": True})
    assert result.status == "error" and result.error_code == models.INVALID_PARAMS and claude_env == []


def test_find_workspace_so_na_raiz_do_projeto_e_respeita_symlink(tmp_path):
    from app.host_local.executors import vscode

    root = tmp_path / "Corp"
    project = root / "produto" / "a"
    project.mkdir(parents=True)
    (root / "raiz.code-workspace").write_text("{}", encoding="utf-8")
    (root / "produto" / "pai.code-workspace").write_text("{}", encoding="utf-8")
    assert vscode.find_workspace(project, [root]) is None  # ancestrais nunca contam
    own = project / "x.code-workspace"
    own.write_text("{}", encoding="utf-8")
    assert vscode.find_workspace(project, [root]) == own
    own.rename(project / "real.txt")
    (project / "link.code-workspace").symlink_to(project / "real.txt")
    assert vscode.find_workspace(project, [root]) is None  # symlink não conta
    assert vscode.find_workspace(tmp_path / "fora", [root]) is None


@pytest.mark.parametrize(
    "encoded",
    [
        "abc%zz",  # percent inválido
        "%FF%FE",  # UTF-8 inválido
        "%20%20",  # só espaços
        "a" * 7001,  # acima do limite
        "sk-ant-" + "A" * 30,  # segredo conhecido (decodificado)
    ],
)
async def test_claude_open_recusa_prompt_invalido_sem_abrir_nada(claude_env, encoded):
    result = await _run("vscode", "claude.open", {**CLAUDE_PARAMS, "prompt_enc": encoded.replace("-", "%2D")})
    assert result.status == "error" and result.error_code == models.INVALID_PARAMS and claude_env == []


@pytest.mark.parametrize(
    "params",
    [
        {**CLAUDE_PARAMS, "prompt_enc": "-flag"},  # começa com '-' (flag)
        {**CLAUDE_PARAMS, "prompt_enc": "linha\nnova"},  # controle e caractere fora do padrão
        {**CLAUDE_PARAMS, "prompt_enc": "a b"},  # espaço cru
        {**CLAUDE_PARAMS, "prompt_enc": ""},
        {"project_id": PROJECT_ID},  # sem prompt
        {**CLAUDE_PARAMS, "project_id": "../etc"},
        {**CLAUDE_PARAMS, "extra": "x"},
    ],
)
async def test_claude_open_schema_recusa_parametros_perigosos(params):
    with pytest.raises(dispatch.RouteError) as exc:
        await _run("vscode", "claude.open", params)
    assert exc.value.status_code == 422


async def test_claude_open_sem_cli_fica_indisponivel_e_nao_abre_nada(claude_env, monkeypatch):
    from app.host_local.executors import vscode

    monkeypatch.setattr(vscode.shutil, "which", lambda name: None)
    result = await _run("vscode", "claude.open", CLAUDE_PARAMS)
    assert result.status == "unavailable" and claude_env == []


# --- vscode.claude.open: override `workspace` do catálogo (Estúdio v2, D-07) -----------------------------------------

OVERRIDE = {**CLAUDE_PARAMS, "use_workspace": True}


async def test_claude_open_override_vence_a_deteccao_e_pode_ficar_acima_do_projeto(claude_env, tmp_path):
    (tmp_path / "aurora" / "detectado.code-workspace").write_text("{}", encoding="utf-8")
    product = tmp_path / "produto.code-workspace"  # acima do projeto, dentro da mesma raiz permitida
    product.write_text("{}", encoding="utf-8")
    result = await _run("vscode", "claude.open", {**OVERRIDE, "workspace": "../produto.code-workspace"})
    assert result.status == "ok" and result.evidence["target"] == "workspace"
    assert result.evidence["workspace"] == "produto.code-workspace"
    assert claude_env[0][2] == str(product.resolve())


async def test_claude_open_override_so_vale_com_o_toggle_ligado(claude_env, tmp_path):
    (tmp_path / "aurora" / "x.code-workspace").write_text("{}", encoding="utf-8")
    result = await _run("vscode", "claude.open", {**CLAUDE_PARAMS, "workspace": "x.code-workspace"})
    assert result.evidence["target"] == "folder" and claude_env[0][2] == str((tmp_path / "aurora").resolve())


async def test_claude_open_override_dentro_do_projeto_tem_precedencia_sobre_dois_candidatos(claude_env, tmp_path):
    for name in ("a.code-workspace", "b.code-workspace"):  # sem override seria ambíguo (recusa)
        (tmp_path / "aurora" / name).write_text("{}", encoding="utf-8")
    result = await _run("vscode", "claude.open", {**OVERRIDE, "workspace": "b.code-workspace"})
    assert result.status == "ok" and result.evidence["workspace"] == "b.code-workspace"


@pytest.mark.parametrize(
    "relative",
    [
        "inexistente.code-workspace",
        "/etc/passwd.code-workspace",
        "src",  # sem a extensão (o esquema recusa antes do executor)
        ".env.code-workspace",  # nome sensível
    ],
)
async def test_claude_open_override_invalido_recusa_sem_abrir_nada(claude_env, tmp_path, relative):
    (tmp_path / "aurora" / ".env.code-workspace").write_text("{}", encoding="utf-8")
    await _rejected("vscode", "claude.open", {**OVERRIDE, "workspace": relative})
    assert claude_env == []


async def test_claude_open_override_recusa_symlink_e_diretorio_com_a_extensao(claude_env, tmp_path):
    target = tmp_path / "real.code-workspace"
    target.write_text("{}", encoding="utf-8")
    (tmp_path / "aurora" / "atalho.code-workspace").symlink_to(target)
    (tmp_path / "aurora" / "pasta.code-workspace").mkdir()
    for name in ("atalho.code-workspace", "pasta.code-workspace"):
        await _rejected("vscode", "claude.open", {**OVERRIDE, "workspace": name})
    assert claude_env == []


async def test_claude_open_override_que_sobe_alem_da_raiz_do_projeto_recusa(claude_env, monkeypatch, tmp_path):
    from app.host_local.executors import vscode

    monkeypatch.setattr(vscode.project_catalog, "allowed_roots", lambda: [tmp_path.resolve()])
    outside = tmp_path.parent / "fora.code-workspace"
    outside.write_text("{}", encoding="utf-8")
    try:
        await _rejected("vscode", "claude.open", {**OVERRIDE, "workspace": "../../fora.code-workspace"})
    finally:
        outside.unlink()
    assert claude_env == []


async def test_claude_open_override_fora_de_toda_raiz_permitida_recusa(claude_env, monkeypatch, tmp_path):
    from app.host_local.executors import vscode

    other = tmp_path / "outra-raiz"
    other.mkdir()
    monkeypatch.setattr(vscode.project_catalog, "allowed_roots", lambda: [other.resolve()])
    (tmp_path / "aurora" / "x.code-workspace").write_text("{}", encoding="utf-8")
    await _rejected("vscode", "claude.open", {**OVERRIDE, "workspace": "x.code-workspace"})
    assert claude_env == []


@pytest.mark.parametrize("value", ["-evil.code-workspace", "a\nb.code-workspace", "x" * 301 + ".code-workspace", 5])
async def test_claude_open_schema_recusa_workspace_perigoso(value):
    with pytest.raises(dispatch.RouteError):
        await _run("vscode", "claude.open", {**OVERRIDE, "workspace": value})


async def test_claude_open_override_de_projeto_irmao_recusa(claude_env, tmp_path):
    (tmp_path / "irmao").mkdir()
    (tmp_path / "irmao" / "outro.code-workspace").write_text("{}", encoding="utf-8")
    await _rejected("vscode", "claude.open", {**OVERRIDE, "workspace": "../irmao/outro.code-workspace"})
    assert claude_env == []


def test_override_aceita_workspace_do_projeto_e_de_qualquer_ancestral(tmp_path):
    from app.host_local.executors import vscode

    project = tmp_path / "produto" / "modulo" / "app"
    project.mkdir(parents=True)
    own = project / "app.code-workspace"
    parent = tmp_path / "produto" / "produto.code-workspace"
    own.write_text("{}", encoding="utf-8")
    parent.write_text("{}", encoding="utf-8")
    roots = [tmp_path.resolve()]
    assert vscode.resolve_workspace_override(project, "app.code-workspace", roots) == own.resolve()
    assert vscode.resolve_workspace_override(project, "../../produto.code-workspace", roots) == parent.resolve()


def test_override_recusa_diretorio_intermediario_que_aponta_para_nome_sensivel(tmp_path):
    from app.host_local.executors import vscode

    project = tmp_path / ".secret" / "app"  # o projeto fica sob um diretório de nome sensível
    project.mkdir(parents=True)
    (tmp_path / ".secret" / "x.code-workspace").write_text("{}", encoding="utf-8")
    (project / "acima").symlink_to(tmp_path / ".secret")  # o nome informado ("acima/...") parece inofensivo
    with pytest.raises(models.LocalActionError):
        vscode.resolve_workspace_override(project, "acima/x.code-workspace", [tmp_path.resolve()])
    with pytest.raises(models.LocalActionError):
        vscode.resolve_workspace_override(project, "../x.code-workspace", [tmp_path.resolve()])
