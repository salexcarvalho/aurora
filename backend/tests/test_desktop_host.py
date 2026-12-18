"""Testes do controle nativo do host (desktop_host) e seus endpoints."""

from __future__ import annotations

import base64
import io
import zipfile
from pathlib import Path

import pytest

from app.services import desktop_host, host_launcher


def _enable(monkeypatch):
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")


def _use_tmp_exports(monkeypatch, tmp_path):
    monkeypatch.setattr(desktop_host, "_exports_path", lambda: tmp_path / "exports")


# ---------------------------------------------------------------------------
# gate / helpers
# ---------------------------------------------------------------------------


async def test_gate_off_raises_unavailable(monkeypatch):
    monkeypatch.delenv("DESKTOP_HOST_CONTROL_ENABLED", raising=False)
    with pytest.raises(desktop_host.DesktopHostUnavailable):
        await desktop_host.open_application("chrome")
    with pytest.raises(desktop_host.DesktopHostUnavailable):
        await desktop_host.take_screenshot_and_read()
    with pytest.raises(desktop_host.DesktopHostUnavailable):
        await desktop_host.read_screen_text()


def test_windows_path_for_in_wsl(monkeypatch):
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    monkeypatch.setattr(desktop_host, "is_wsl", lambda: True)
    from pathlib import Path

    assert desktop_host.windows_path_for(Path("/home/u/file.pdf")) == "\\\\wsl$\\Ubuntu\\home\\u\\file.pdf"


def test_windows_path_for_outside_wsl(monkeypatch):
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    from pathlib import Path

    assert desktop_host.windows_path_for(Path("/tmp/x.txt")) is None


def test_ps_quote_escapes_single_quotes():
    assert desktop_host._ps_quote("o'reilly") == "o''reilly"


def test_safe_filename_sanitizes():
    assert desktop_host._safe_filename("../../etc/passwd", "txt") == "passwd.txt"
    assert desktop_host._safe_filename("relatório final!", "pdf") == "relat_rio_final.pdf"
    assert desktop_host._safe_filename("dados.xlsx", "xlsx") == "dados.xlsx"
    with pytest.raises(desktop_host.DesktopHostError):
        desktop_host._safe_filename("...", "txt")


# ---------------------------------------------------------------------------
# open_application
# ---------------------------------------------------------------------------


async def test_open_application_empty_name(monkeypatch):
    _enable(monkeypatch)
    with pytest.raises(desktop_host.DesktopHostError):
        await desktop_host.open_application("  ")


async def test_host_capabilities_reports_codex_auth_without_tokens(monkeypatch):
    _enable(monkeypatch)
    monkeypatch.delenv("DESKTOP_HOST_AGENT_URL", raising=False)
    monkeypatch.setattr(desktop_host, "is_wsl", lambda: True)
    monkeypatch.setattr(desktop_host.shutil, "which", lambda name: f"/usr/bin/{name}")

    async def fake_run(*command, **_kwargs):
        if command[:3] == ("codex", "login", "status"):
            return 0, "", "Logged in using ChatGPT"
        if "--list-extensions" in command:
            return 0, "", ""
        return 0, "", ""

    monkeypatch.setattr(desktop_host, "_run_host_command", fake_run)

    result = await desktop_host.host_capabilities()

    assert result["codex_auth"] == {
        "configured": True,
        "method": "chatgpt",
        "interface": "codex exec",
    }
    assert "token" not in str(result).lower()


async def test_open_application_via_which(monkeypatch):
    _enable(monkeypatch)
    monkeypatch.setattr(desktop_host.shutil, "which", lambda name: "/usr/bin/fakeapp")
    monkeypatch.setattr(desktop_host, "_spawn_linux", lambda resolved: 4242)

    result = await desktop_host.open_application("fakeapp")
    assert result == {
        "status": "ok",
        "pid": 4242,
        "app_name": "fakeapp",
        "launch_method": "which",
    }


async def test_open_application_via_powershell_in_wsl(monkeypatch):
    _enable(monkeypatch)
    monkeypatch.setattr(desktop_host, "is_wsl", lambda: True)
    monkeypatch.setattr(
        desktop_host.shutil,
        "which",
        lambda name: "/mnt/c/ps/powershell.exe" if name == "powershell.exe" else None,
    )

    captured: dict = {}

    async def fake_run(*argv):
        captured["argv"] = argv
        return 0, "1234", ""

    monkeypatch.setattr(desktop_host, "_run_host_command", fake_run)
    result = await desktop_host.open_application("chrome")
    assert result["status"] == "ok"
    assert result["pid"] == 1234
    assert result["launch_method"] == "powershell"
    assert "Start-Process 'chrome'" in captured["argv"][-1]


async def test_open_application_falls_back_to_cmd(monkeypatch):
    _enable(monkeypatch)
    monkeypatch.setattr(desktop_host, "is_wsl", lambda: True)
    monkeypatch.setattr(
        desktop_host.shutil,
        "which",
        lambda name: "/mnt/c/win/cmd.exe" if name == "cmd.exe" else None,
    )

    async def fake_run(*argv):
        return 0, "", ""

    monkeypatch.setattr(desktop_host, "_run_host_command", fake_run)
    result = await desktop_host.open_application("notepad")
    assert result["launch_method"] == "cmd"
    assert result["pid"] is None


async def test_open_application_not_found(monkeypatch):
    _enable(monkeypatch)
    monkeypatch.setattr(desktop_host, "is_wsl", lambda: False)
    monkeypatch.setattr(desktop_host.shutil, "which", lambda name: None)
    with pytest.raises(desktop_host.DesktopHostError, match="Não encontrei"):
        await desktop_host.open_application("inexistente")


async def test_open_vscode_uses_wsl_workspace(monkeypatch, tmp_path):
    _enable(monkeypatch)
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", str(tmp_path))
    monkeypatch.setattr(desktop_host, "is_wsl", lambda: True)
    monkeypatch.setattr(
        desktop_host.shutil,
        "which",
        lambda name: "/usr/bin/code" if name == "code" else None,
    )
    calls = []

    async def fake_run(*argv):
        calls.append(argv)
        return 0, "", ""

    monkeypatch.setattr(desktop_host, "_run_host_command", fake_run)
    # O VS Code é aberto por `_launch_detached`, não por `_run_host_command`:
    # o launcher não pode ficar preso nos pipes até o aplicativo ser fechado.
    monkeypatch.setattr(desktop_host, "_launch_detached", fake_run)
    result = await desktop_host.open_application("vscode", cwd=str(project), prefer_wsl=True)

    assert result["status"] == "ok"
    assert result["workspace"] == str(project)
    assert result["launch_method"] == "code-cli-wsl"
    assert calls[-1] == ("/usr/bin/code", "--reuse-window", str(project))


async def test_cloud_code_opens_claude_cli_in_authorized_workspace(monkeypatch, tmp_path):
    _enable(monkeypatch)
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", str(tmp_path))
    monkeypatch.setenv("DESKTOP_WSL_DISTRO", "Ubuntu-Test")
    monkeypatch.setattr(desktop_host, "is_wsl", lambda: True)
    executables = {
        "claude": "/usr/bin/claude",
        "wt.exe": "/mnt/c/Windows/System32/wt.exe",
        "wsl.exe": "/mnt/c/Windows/System32/wsl.exe",
    }
    monkeypatch.setattr(desktop_host.shutil, "which", executables.get)
    desktop_host._RECENT_CLAUDE_WORKSPACES.clear()

    async def fake_wslpath(path):
        return "\\\\wsl.localhost\\Ubuntu-Test" + str(path).replace("/", "\\")

    monkeypatch.setattr(desktop_host, "_wslpath_to_windows", fake_wslpath)

    captured: dict = {}

    class FakeProcess:
        pid = 4321

    def fake_popen(argv, **kwargs):
        captured["argv"] = argv
        captured["kwargs"] = kwargs
        return FakeProcess()

    monkeypatch.setattr(desktop_host.subprocess, "Popen", fake_popen)
    result = await desktop_host.open_application("cloud-code", cwd=str(project), prefer_wsl=True)

    assert result["status"] == "ok"
    assert result["agent"] == "claude"
    assert result["cwd"] == str(project)
    assert result["launch_method"] == "terminal+wsl"
    assert captured["argv"][:3] == [
        "/mnt/c/Windows/System32/wt.exe",
        "new-tab",
        "--title",
    ]
    assert "Ubuntu-Test" in captured["argv"]
    assert "--list-extensions" not in captured["argv"]


async def test_cloud_code_requires_authorized_workspace(monkeypatch, tmp_path):
    _enable(monkeypatch)
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", str(allowed))

    with pytest.raises(desktop_host.DesktopHostError, match="fora das raízes"):
        await desktop_host.open_application("claude", cwd=str(outside), prefer_wsl=True)


# ---------------------------------------------------------------------------
# screenshot + OCR (captura e OCR mockados — sem dependência de display)
# ---------------------------------------------------------------------------


def _fake_image():
    from PIL import Image

    return Image.new("RGB", (40, 20), color="white")


async def test_take_screenshot_and_read(monkeypatch):
    _enable(monkeypatch)

    async def fake_capture(region=None):
        return _fake_image()

    async def fake_ocr(img):
        return " texto da tela \n"

    monkeypatch.setattr(desktop_host, "_capture_screen", fake_capture)
    monkeypatch.setattr(desktop_host, "_ocr_image", fake_ocr)

    result = await desktop_host.take_screenshot_and_read()
    assert result["status"] == "ok"
    assert result["extracted_text"] == "texto da tela"
    assert result["timestamp"]
    # base64 decodifica para PNG válido
    raw = base64.b64decode(result["screenshot_base64"])
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"


async def test_read_screen_text_no_base64(monkeypatch):
    _enable(monkeypatch)

    async def fake_capture(region=None):
        return _fake_image()

    async def fake_ocr(img):
        return "ok"

    monkeypatch.setattr(desktop_host, "_capture_screen", fake_capture)
    monkeypatch.setattr(desktop_host, "_ocr_image", fake_ocr)

    result = await desktop_host.read_screen_text()
    assert result == {
        "status": "ok",
        "extracted_text": "ok",
        "timestamp": result["timestamp"],
    }
    assert "screenshot_base64" not in result


async def test_capture_region_crop(monkeypatch):
    _enable(monkeypatch)
    img = _fake_image()
    monkeypatch.setenv("DISPLAY", ":0")

    class FakeGrab:
        @staticmethod
        def grab():
            return img

    monkeypatch.setattr("PIL.ImageGrab.grab", FakeGrab.grab)
    cropped = await desktop_host._capture_screen({"left": 5, "top": 5, "width": 10, "height": 10})
    assert cropped.size == (10, 10)


async def test_capture_region_invalid(monkeypatch):
    _enable(monkeypatch)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr("PIL.ImageGrab.grab", lambda: _fake_image())
    with pytest.raises(desktop_host.DesktopHostError, match="Região inválida"):
        await desktop_host._capture_screen({"width": -1, "height": 10})


async def test_capture_headless_outside_wsl_unavailable(monkeypatch):
    _enable(monkeypatch)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setattr(desktop_host, "is_wsl", lambda: False)
    monkeypatch.setattr(desktop_host.shutil, "which", lambda name: None)
    with pytest.raises(desktop_host.DesktopHostUnavailable, match="sem DISPLAY"):
        await desktop_host._capture_screen(None)


# ---------------------------------------------------------------------------
# exports
# ---------------------------------------------------------------------------


async def test_export_txt(monkeypatch, tmp_path):
    _use_tmp_exports(monkeypatch, tmp_path)
    result = await desktop_host.export_document("conteúdo de teste", "relatorio", "txt")
    assert result["status"] == "ok"
    assert result["format"] == "txt"
    assert result["size_bytes"] > 0
    from pathlib import Path

    assert Path(result["path"]).read_text(encoding="utf-8") == "conteúdo de teste"


async def test_export_pdf_valid(monkeypatch, tmp_path):
    _use_tmp_exports(monkeypatch, tmp_path)
    content = "Relatório Diário\n\nParágrafo inicial.\n- item um\n- item dois\nFechamento."
    result = await desktop_host.export_document(content, "relatorio", "pdf")
    assert result["format"] == "pdf"
    from pathlib import Path

    raw = Path(result["path"]).read_bytes()
    assert raw[:5] == b"%PDF-"
    assert raw.rstrip().endswith(b"%%EOF")


async def test_export_xlsx_valid(monkeypatch, tmp_path):
    _use_tmp_exports(monkeypatch, tmp_path)
    data = [{"col": "val", "n": 1}, {"col": "outro", "n": 2}]
    result = await desktop_host.export_document(None, "dados", "xlsx", data=data)
    assert result["format"] == "xlsx"
    from pathlib import Path

    # xlsx é zip válido com a planilha dentro
    with zipfile.ZipFile(io.BytesIO(Path(result["path"]).read_bytes())) as zf:
        assert "xl/workbook.xml" in zf.namelist()

    from openpyxl import load_workbook

    wb = load_workbook(result["path"])
    ws = wb.active
    assert [c.value for c in ws[1]] == ["col", "n"]
    assert ws.cell(row=2, column=1).value == "val"


async def test_export_xlsx_accepts_content_as_data(monkeypatch, tmp_path):
    _use_tmp_exports(monkeypatch, tmp_path)
    result = await desktop_host.export_document([{"a": 1}], "lista", "xlsx")
    assert result["status"] == "ok"


async def test_export_invalid_format(monkeypatch, tmp_path):
    _use_tmp_exports(monkeypatch, tmp_path)
    with pytest.raises(desktop_host.DesktopHostError, match="Formato não suportado"):
        await desktop_host.export_document("x", "f", "docx")


async def test_export_xlsx_without_data(monkeypatch, tmp_path):
    _use_tmp_exports(monkeypatch, tmp_path)
    with pytest.raises(desktop_host.DesktopHostError, match="exige 'data'"):
        await desktop_host.export_document("texto", "f", "xlsx")


async def test_export_txt_without_content(monkeypatch, tmp_path):
    _use_tmp_exports(monkeypatch, tmp_path)
    with pytest.raises(desktop_host.DesktopHostError, match="exige 'content'"):
        await desktop_host.export_document(None, "f", "txt")


async def test_list_exports(monkeypatch, tmp_path):
    _use_tmp_exports(monkeypatch, tmp_path)
    await desktop_host.export_document("um", "a", "txt")
    await desktop_host.export_document("dois", "b", "txt")
    result = await desktop_host.list_exports()
    assert result["status"] == "ok"
    names = {e["name"] for e in result["exports"]}
    assert names == {"a.txt", "b.txt"}
    entry = result["exports"][0]
    assert entry["size_bytes"] > 0
    assert entry["modified"]
    assert "path" in entry and "windows_path" in entry


async def test_list_exports_empty_dir(monkeypatch, tmp_path):
    _use_tmp_exports(monkeypatch, tmp_path)
    result = await desktop_host.list_exports()
    assert result == {"status": "ok", "exports": []}


# ---------------------------------------------------------------------------
# endpoints
# ---------------------------------------------------------------------------


async def test_endpoint_open_native_requires_confirmation(client, monkeypatch):
    _enable(monkeypatch)
    r = await client.post("/api/automations/apps/open-native", json={"name_or_path": "chrome"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert body["status"] == "requires_confirmation"


async def test_endpoint_open_native_gate_off_503(client, monkeypatch):
    monkeypatch.delenv("DESKTOP_HOST_CONTROL_ENABLED", raising=False)
    r = await client.post(
        "/api/automations/apps/open-native",
        json={"name_or_path": "chrome", "confirmed": True},
    )
    assert r.status_code == 503
    assert "DESKTOP_HOST_CONTROL_ENABLED" in r.json()["detail"]


async def test_endpoint_open_native_success(client, monkeypatch):
    _enable(monkeypatch)

    async def fake_open(name, **_kwargs):
        return {"status": "ok", "pid": 7, "app_name": name, "launch_method": "which"}

    monkeypatch.setattr(desktop_host, "open_application", fake_open)
    r = await client.post(
        "/api/automations/apps/open-native",
        json={"name_or_path": "chrome", "confirmed": True},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["evidence"]["pid"] == 7
    assert body["evidence"]["launch_method"] == "which"


async def test_endpoint_screen_capture_read(client, monkeypatch):
    _enable(monkeypatch)

    async def fake_shot(region=None):
        return {
            "status": "ok",
            "screenshot_base64": "QUJD",
            "extracted_text": "texto visível",
            "timestamp": "2026-06-12T00:00:00+00:00",
        }

    monkeypatch.setattr(desktop_host, "take_screenshot_and_read", fake_shot)
    r = await client.post(
        "/api/automations/screen/capture-read",
        json={"confirmed": True, "region": {"left": 0, "top": 0, "width": 10, "height": 10}},
    )
    assert r.status_code == 200
    assert r.json()["evidence"]["extracted_text"] == "texto visível"


async def test_endpoint_screen_read_text(client, monkeypatch):
    _enable(monkeypatch)

    async def fake_read():
        return {"status": "ok", "extracted_text": "leve", "timestamp": "t"}

    monkeypatch.setattr(desktop_host, "read_screen_text", fake_read)
    r = await client.get("/api/automations/screen/read-text", params={"confirmed": "true"})
    assert r.status_code == 200
    body = r.json()
    assert body["evidence"]["extracted_text"] == "leve"
    assert "screenshot_base64" not in body["evidence"]


async def test_endpoint_exports_create_and_list(client, monkeypatch, tmp_path):
    _use_tmp_exports(monkeypatch, tmp_path)
    r = await client.post(
        "/api/automations/exports",
        json={"content": "conteúdo", "filename": "relatorio", "format": "txt"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["evidence"]["format"] == "txt"

    r = await client.get("/api/automations/exports")
    assert r.status_code == 200
    exports = r.json()["evidence"]["exports"]
    assert any(e["name"] == "relatorio.txt" for e in exports)


async def test_endpoint_export_error_is_handled(client, monkeypatch, tmp_path):
    _use_tmp_exports(monkeypatch, tmp_path)
    r = await client.post(
        "/api/automations/exports",
        json={"content": "x", "filename": "f", "format": "xlsx"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert body["status"] == "error"
    assert "data" in (body["reason"] or "")


async def test_new_tools_in_catalog(client):
    r = await client.get("/api/automations/tools/status")
    assert r.status_code == 200
    ids = {t["id"] for t in r.json()}
    assert {
        "desktop.open_app",
        "desktop.screenshot",
        "desktop.read_text",
        "export.document",
        "export.list",
    } <= ids


# ---------------------------------------------------------------------------
# caminho WSL2/PowerShell e OCR (helpers internos)
# ---------------------------------------------------------------------------


async def test_run_host_command_real():
    code, out, err = await desktop_host._run_host_command("echo", "ola")
    assert code == 0
    assert out == "ola"
    assert err == ""


async def test_run_host_command_failure():
    code, _out, _err = await desktop_host._run_host_command("false")
    assert code != 0


async def test_windows_temp_dir(monkeypatch):
    async def fake_run(*argv):
        assert argv[0] == "powershell.exe"
        return 0, "C:\\Users\\u\\AppData\\Local\\Temp\\", ""

    monkeypatch.setattr(desktop_host, "_run_host_command", fake_run)
    assert await desktop_host._windows_temp_dir() == "C:\\Users\\u\\AppData\\Local\\Temp\\"


async def test_windows_temp_dir_failure(monkeypatch):
    async def fake_run(*argv):
        return 1, "", "boom"

    monkeypatch.setattr(desktop_host, "_run_host_command", fake_run)
    with pytest.raises(desktop_host.DesktopHostError, match="TEMP do Windows"):
        await desktop_host._windows_temp_dir()


async def test_wslpath(monkeypatch):
    async def fake_run(*argv):
        assert argv == ("wslpath", "-u", "C:\\x.png")
        return 0, "/mnt/c/x.png", ""

    monkeypatch.setattr(desktop_host, "_run_host_command", fake_run)
    assert await desktop_host._wslpath("C:\\x.png") == "/mnt/c/x.png"


async def test_wslpath_failure(monkeypatch):
    async def fake_run(*argv):
        return 1, "", "no such path"

    monkeypatch.setattr(desktop_host, "_run_host_command", fake_run)
    with pytest.raises(desktop_host.DesktopHostError, match="wslpath falhou"):
        await desktop_host._wslpath("C:\\x.png")


async def test_capture_via_powershell_success(monkeypatch, tmp_path):
    png = tmp_path / "shot.png"
    _fake_image().save(png)

    monkeypatch.setattr(desktop_host.shutil, "which", lambda name: "/mnt/c/ps.exe")

    async def fake_run(*argv):
        return 0, "C:\\Temp\\", ""

    async def fake_temp():
        return "C:\\Temp\\"

    async def fake_wslpath(win_path):
        assert win_path.startswith("C:\\Temp\\aurora_screen_")
        return str(png)

    monkeypatch.setattr(desktop_host, "_run_host_command", fake_run)
    monkeypatch.setattr(desktop_host, "_windows_temp_dir", fake_temp)
    monkeypatch.setattr(desktop_host, "_wslpath", fake_wslpath)

    img = await desktop_host._capture_via_powershell()
    assert img.size == (40, 20)
    assert not png.exists()  # arquivo temporário removido


async def test_capture_via_powershell_no_binary(monkeypatch):
    monkeypatch.setattr(desktop_host.shutil, "which", lambda name: None)
    with pytest.raises(desktop_host.DesktopHostUnavailable, match="powershell.exe não encontrado"):
        await desktop_host._capture_via_powershell()


async def test_capture_via_powershell_script_failure(monkeypatch):
    monkeypatch.setattr(desktop_host.shutil, "which", lambda name: "/mnt/c/ps.exe")

    async def fake_temp():
        return "C:\\Temp\\"

    async def fake_run(*argv):
        return 1, "", "GDI error"

    monkeypatch.setattr(desktop_host, "_windows_temp_dir", fake_temp)
    monkeypatch.setattr(desktop_host, "_run_host_command", fake_run)
    with pytest.raises(desktop_host.DesktopHostError, match="Captura via PowerShell falhou"):
        await desktop_host._capture_via_powershell()


async def test_capture_screen_headless_wsl_uses_powershell(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setattr(desktop_host, "is_wsl", lambda: True)

    async def fake_ps():
        return _fake_image()

    monkeypatch.setattr(desktop_host, "_capture_via_powershell", fake_ps)
    img = await desktop_host._capture_screen(None)
    assert img.size == (40, 20)


async def test_ocr_image_success(monkeypatch):
    import pytesseract

    monkeypatch.setattr(pytesseract, "image_to_string", lambda img, lang: f"texto [{lang}]")
    assert await desktop_host._ocr_image(_fake_image()) == "texto [por+eng]"


async def test_ocr_image_missing_binary(monkeypatch):
    import pytesseract

    def boom(img, lang):
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pytesseract, "image_to_string", boom)
    with pytest.raises(desktop_host.DesktopHostUnavailable, match="tesseract"):
        await desktop_host._ocr_image(_fake_image())


async def test_ocr_image_falls_back_to_eng(monkeypatch):
    import pytesseract

    def por_missing(img, lang):
        if "por" in lang:
            raise pytesseract.TesseractError(1, "por lang missing")
        return "english only"

    monkeypatch.setattr(pytesseract, "image_to_string", por_missing)
    assert await desktop_host._ocr_image(_fake_image()) == "english only"


# ---------------------------------------------------------------------------
# launch_agent_terminal
# ---------------------------------------------------------------------------


def test_build_agent_command():
    assert desktop_host._build_agent_command("claude", "/tmp/p.txt", None) == ("claude -p < /tmp/p.txt")
    assert "--model opus" in desktop_host._build_agent_command("claude", "/tmp/p.txt", "opus")
    codex_command = desktop_host._build_agent_command("codex", "/tmp/p.txt", "gpt-5")
    assert codex_command.startswith("codex exec --sandbox workspace-write -m gpt-5")
    assert "$(cat" not in codex_command


async def test_launch_agent_requires_cwd(monkeypatch):
    _enable(monkeypatch)
    with pytest.raises(desktop_host.DesktopHostError, match="cwd"):
        await desktop_host.launch_agent_terminal(prompt="x", cwd="")


async def test_launch_agent_requires_prompt(monkeypatch):
    _enable(monkeypatch)
    with pytest.raises(desktop_host.DesktopHostError, match="[Pp]rompt"):
        await desktop_host.launch_agent_terminal(prompt="", cwd="/home/x")


async def test_launch_agent_rejects_unknown_agent(monkeypatch):
    _enable(monkeypatch)
    with pytest.raises(desktop_host.DesktopHostError, match="inválido"):
        await desktop_host.launch_agent_terminal(prompt="x", cwd="/home/x", agent="foo")


async def test_launch_agent_via_host_agent_bridge(monkeypatch):
    _enable(monkeypatch)
    monkeypatch.setenv("DESKTOP_HOST_AGENT_URL", "http://host.docker.internal:8092")

    captured = {}

    async def fake_via_agent(method, path, payload=None, **kwargs):
        captured["approval_action"] = kwargs.get("approval_action")
        captured["method"] = method
        captured["path"] = path
        captured["payload"] = payload
        return {"status": "ok", "agent": "claude", "pid": 1, "cwd": payload["cwd"]}

    monkeypatch.setattr(desktop_host, "_via_agent", fake_via_agent)
    result = await desktop_host.launch_agent_terminal(prompt="do it", cwd="/home/proj", agent="claude")
    assert result["status"] == "ok"
    assert captured["path"] == "/host/launch-agent"
    assert captured["approval_action"] == "launch-agent"
    assert captured["payload"]["cwd"] == "/home/proj"


async def test_launch_agent_spawns_wt(monkeypatch, tmp_path):
    _enable(monkeypatch)
    monkeypatch.delenv("DESKTOP_HOST_AGENT_URL", raising=False)
    monkeypatch.setattr(desktop_host, "is_wsl", lambda: True)
    monkeypatch.setattr(desktop_host.shutil, "which", lambda name: None if name == "orca-ide" else f"/usr/bin/{name}")
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", str(tmp_path))

    async def fake_wslpath(path):
        return "\\\\wsl.localhost\\Ubuntu\\home\\proj"

    monkeypatch.setattr(desktop_host, "_wslpath_to_windows", fake_wslpath)

    captured = {}

    def fake_popen(args, **kwargs):
        captured["args"] = args

        class P:
            pid = 7777

        return P()

    monkeypatch.setattr(desktop_host.subprocess, "Popen", fake_popen)

    result = await desktop_host.launch_agent_terminal(prompt="hello", cwd=str(project), agent="claude")
    assert result["status"] == "ok"
    assert result["pid"] == 7777
    args = captured["args"]
    assert "new-tab" in args
    assert "-lc" in args
    assert args[-1].endswith(".sh")
    assert "-d" in args  # explicit start dir present


async def test_launch_agent_rejects_cwd_outside_allowed_roots(monkeypatch, tmp_path):
    _enable(monkeypatch)
    monkeypatch.delenv("DESKTOP_HOST_AGENT_URL", raising=False)
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", str(allowed))
    monkeypatch.setattr(desktop_host, "is_wsl", lambda: True)

    with pytest.raises(desktop_host.DesktopHostError, match="raízes permitidas"):
        await desktop_host.launch_agent_terminal(prompt="x", cwd=str(outside))


# ---------------------------------------------------------------------------
# Linux nativo: captura por ferramenta nativa
# ---------------------------------------------------------------------------


async def test_capture_linux_tool_uses_first_available(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setattr(desktop_host, "is_wsl", lambda: False)
    monkeypatch.setattr(desktop_host.shutil, "which", lambda name: "/usr/bin/grim" if name == "grim" else None)
    calls: list[tuple] = []

    async def fake_run(*argv, **_kwargs):
        calls.append(argv)
        _fake_image().save(argv[-1])
        return 0, "", ""

    monkeypatch.setattr(desktop_host, "_run_host_command", fake_run)
    img = await desktop_host._capture_screen(None)
    assert img.size == (40, 20)
    assert calls[0][0] == "/usr/bin/grim"


async def test_capture_linux_tool_falls_to_next_on_failure(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setattr(desktop_host, "is_wsl", lambda: False)
    monkeypatch.setattr(desktop_host.shutil, "which", lambda name: f"/usr/bin/{name}")
    used: list[str] = []

    async def fake_run(*argv, **_kwargs):
        used.append(argv[0])
        if argv[0].endswith("gnome-screenshot"):
            return 1, "", "falhou"
        _fake_image().save(argv[-1])
        return 0, "", ""

    monkeypatch.setattr(desktop_host, "_run_host_command", fake_run)
    await desktop_host._capture_via_linux_tool()
    assert used == ["/usr/bin/gnome-screenshot", "/usr/bin/grim"]


async def test_capture_linux_tool_all_fail(monkeypatch):
    monkeypatch.setattr(desktop_host.shutil, "which", lambda name: f"/usr/bin/{name}")

    async def fake_run(*_argv, **_kwargs):
        return 1, "", "erro"

    monkeypatch.setattr(desktop_host, "_run_host_command", fake_run)
    with pytest.raises(desktop_host.DesktopHostUnavailable, match="falharam"):
        await desktop_host._capture_via_linux_tool()


# ---------------------------------------------------------------------------
# Linux nativo: Claude Code / agente via Orca CLI ou terminal do sistema
# ---------------------------------------------------------------------------


def _linux_setup(monkeypatch, tmp_path, *, which):
    _enable(monkeypatch)
    monkeypatch.delenv("DESKTOP_HOST_AGENT_URL", raising=False)
    monkeypatch.delenv("DESKTOP_TERMINAL_BIN", raising=False)
    monkeypatch.setattr(desktop_host, "is_wsl", lambda: False)
    monkeypatch.setattr(desktop_host.shutil, "which", which)
    desktop_host._RECENT_CLAUDE_WORKSPACES.clear()
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", str(tmp_path))
    return project


class _FakeOrcaProc:
    def __init__(self, code=0, out=b'{"ok": true, "result": {"launch": {"outcome": {"handle": "h1"}}}}'):
        self.returncode = code
        self._out = out

    async def communicate(self):
        return self._out, b"erro orca"


def _patch_orca_exec(monkeypatch, proc):
    captured: dict = {}

    async def fake_exec(*argv, **kwargs):
        captured["argv"] = list(argv)
        captured["kwargs"] = kwargs
        return proc

    monkeypatch.setattr(host_launcher.asyncio, "create_subprocess_exec", fake_exec)
    return captured


async def test_open_claude_code_uses_orca_cli(monkeypatch, tmp_path):
    project = _linux_setup(
        monkeypatch, tmp_path, which=lambda n: "/home/u/.local/bin/orca-ide" if n == "orca-ide" else None
    )
    captured = _patch_orca_exec(monkeypatch, _FakeOrcaProc())

    result = await desktop_host.open_claude_code(cwd=str(project))

    assert result["launch_method"] == "orca"
    assert result["orca_handle"] == "h1"
    argv = captured["argv"]
    assert argv[0] == "/home/u/.local/bin/orca-ide"
    assert argv[1:4] == ["agent", "launch", "--agent"]
    assert "claude" in argv
    assert f"path:{project}" in argv
    assert "--prompt" not in argv
    assert captured["kwargs"]["env"]["ELECTRON_DISABLE_SANDBOX"] == "1"


async def test_open_claude_code_orca_env_does_not_mutate_environ(monkeypatch):
    monkeypatch.delenv("ELECTRON_DISABLE_SANDBOX", raising=False)
    env = host_launcher.orca_env()
    assert env["ELECTRON_DISABLE_SANDBOX"] == "1"
    assert "ELECTRON_DISABLE_SANDBOX" not in host_launcher.os.environ


async def test_launch_agent_uses_orca_with_prompt_and_model(monkeypatch, tmp_path):
    project = _linux_setup(monkeypatch, tmp_path, which=lambda n: "/x/orca-ide" if n == "orca-ide" else None)
    captured = _patch_orca_exec(monkeypatch, _FakeOrcaProc())

    result = await desktop_host.launch_agent_terminal(prompt="faça X", cwd=str(project), agent="codex", model="m1")

    assert result["launch_method"] == "orca"
    argv = captured["argv"]
    assert argv[argv.index("--agent") + 1] == "codex"
    assert argv[argv.index("--prompt") + 1] == "faça X"
    assert argv[argv.index("--model") + 1] == "m1"
    assert "orca" not in [Path(a).name for a in argv[:1]]


async def test_orca_failure_falls_back_to_system_terminal(monkeypatch, tmp_path):
    which = {"orca-ide": "/x/orca-ide", "gnome-terminal": "/usr/bin/gnome-terminal", "claude": "/usr/bin/claude"}
    project = _linux_setup(monkeypatch, tmp_path, which=which.get)
    _patch_orca_exec(monkeypatch, _FakeOrcaProc(code=1))
    spawned: dict = {}

    def fake_popen(argv, **kwargs):
        spawned["argv"] = argv
        spawned["script"] = Path(argv[-1]).read_text(encoding="utf-8")
        return type("P", (), {"pid": 555})()

    monkeypatch.setattr(host_launcher.subprocess, "Popen", fake_popen)

    result = await desktop_host.open_claude_code(cwd=str(project))

    assert result["launch_method"] == "terminal:gnome-terminal"
    assert result["pid"] == 555
    assert spawned["argv"][:4] == [
        "/usr/bin/gnome-terminal",
        f"--working-directory={project}",
        "--",
        spawned["argv"][3],
    ]
    assert "exec /usr/bin/claude" in spawned["script"]
    Path(spawned["argv"][-1]).unlink(missing_ok=True)


async def test_launch_agent_without_orca_uses_x_terminal_emulator(monkeypatch, tmp_path):
    which = {"x-terminal-emulator": "/usr/bin/x-terminal-emulator"}
    project = _linux_setup(monkeypatch, tmp_path, which=which.get)
    spawned: dict = {}

    def fake_popen(argv, **kwargs):
        spawned["argv"] = argv
        return type("P", (), {"pid": 9})()

    monkeypatch.setattr(host_launcher.subprocess, "Popen", fake_popen)

    result = await desktop_host.launch_agent_terminal(prompt="oi", cwd=str(project), agent="claude")

    assert result["launch_method"] == "terminal:x-terminal-emulator"
    assert spawned["argv"][:2] == ["/usr/bin/x-terminal-emulator", "-e"]
    script = Path(spawned["argv"][2])
    assert script.is_file()
    assert "claude -p" in script.read_text(encoding="utf-8")
    script.unlink(missing_ok=True)


async def test_launch_agent_without_any_terminal_is_unavailable(monkeypatch, tmp_path):
    project = _linux_setup(monkeypatch, tmp_path, which=lambda n: None)
    with pytest.raises(desktop_host.DesktopHostUnavailable, match="Nenhum terminal"):
        await desktop_host.launch_agent_terminal(prompt="oi", cwd=str(project))


def test_terminal_binary_ignores_windows_terminal_override(monkeypatch):
    monkeypatch.setenv("DESKTOP_TERMINAL_BIN", "wt.exe")
    monkeypatch.setattr(
        host_launcher.shutil, "which", lambda n: "/usr/bin/gnome-terminal" if n == "gnome-terminal" else None
    )
    assert host_launcher.terminal_binary() == "/usr/bin/gnome-terminal"


def test_orca_binary_never_resolves_bare_orca(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(host_launcher.shutil, "which", lambda n: seen.append(n))
    host_launcher.orca_binary()
    assert seen == ["orca-ide"]
