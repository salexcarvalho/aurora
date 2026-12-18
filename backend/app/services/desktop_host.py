"""Controle nativo do host (opt-in, default OFF).

Camada separada de `desktop_automation.py` (que permanece passiva): aqui o
backend executa ações reais no SO — abrir aplicações, capturar tela com OCR
local (pytesseract) e gerar documentos exportáveis (TXT/PDF/XLSX).

Tudo é gated por DESKTOP_HOST_CONTROL_ENABLED=true. O alvo principal é Linux
nativo (Ubuntu): terminal de agentes via Orca CLI (`orca-ide`) ou terminal do
sistema, captura por ferramentas nativas. Em WSL2 (detectado pelo kernel) ainda
existe o caminho legado via powershell.exe/cmd.exe/wt.exe/wsl.exe.

Privacidade: texto extraído de tela e conteúdo de documentos NUNCA são logados
— apenas tamanhos e metadados.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path

from app.config import PROJECT_ROOT, get_settings
from app.services import agent_profiles, approval_token, host_launcher, observability

logger = logging.getLogger(__name__)

EXPORT_FORMATS = {"txt", "pdf", "xlsx"}
_FILENAME_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_POWERSHELL_TIMEOUT = 30
_POWERSHELL = "powershell.exe"
_CMD = "cmd.exe"
_CODE_ALIASES = {"code", "vscode", "vs code", "visual studio code"}
_CLAUDE_CODE_ALIASES = {"claude", "claude-code", "claude code", "cloud-code", "cloud code"}
_CMD_SAFE_APP_RE = re.compile(r"^[A-Za-z0-9 ._:\\\/-]+$")


class DesktopHostError(RuntimeError):
    """Falha operacional do controle nativo de desktop."""


class DesktopHostUnavailable(DesktopHostError):
    """Controle nativo indisponível ou desabilitado."""


def host_control_enabled() -> bool:
    return os.environ.get("DESKTOP_HOST_CONTROL_ENABLED", "false").lower() == "true"


def ensure_host_control_enabled() -> None:
    if not host_control_enabled():
        raise DesktopHostUnavailable(
            "Controle nativo do desktop está desativado. Defina "
            "DESKTOP_HOST_CONTROL_ENABLED=true em um ambiente confiável."
        )


def is_wsl() -> bool:
    """WSL é detectado pelo kernel, nunca por configuração.

    `WSL_DISTRO_NAME` não serve como fonte de verdade: `host_agent_runner`
    injeta essa variável a partir de `DESKTOP_WSL_DISTRO`. Um `.env` herdado de
    uma instalação Windows fazia um Ubuntu nativo se declarar WSL e escolher
    caminhos de interop (wsl.exe, wt.exe, powershell.exe) que não existem —
    abrir VS Code ou Claude Code falhava com "requer WSL".
    """
    try:
        with open("/proc/version", encoding="utf-8") as fh:
            return "microsoft" in fh.read().lower()
    except OSError:
        return False


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _exports_path() -> Path:
    p = get_settings().exports_dir
    return Path(p) if os.path.isabs(p) else PROJECT_ROOT / p


# ---------------------------------------------------------------------------
# proxy para o host agent (backend em Docker → sidecar no host)
# ---------------------------------------------------------------------------


def _agent_url() -> str | None:
    """URL do host agent (sidecar no host). Vazio = execução local."""
    return os.environ.get("DESKTOP_HOST_AGENT_URL", "").strip() or None


def approval_payload(path: str, body: dict | None) -> dict:
    """Payload canônico que a aprovação assinada cobre (caminho + corpo da chamada)."""
    return {"path": path, "body": body}


def _approval_headers(approval_action: str, path: str, payload: dict | None) -> dict[str, str]:
    """Emite a aprovação assinada para uma ação de risco já confirmada pelo usuário."""
    if not approval_token.is_user_confirmed():
        raise DesktopHostError("Ação de risco no host sem confirmação do usuário — recusada.")
    try:
        token = approval_token.issue(approval_action, approval_payload(path, payload))
    except approval_token.ApprovalNotConfigured as exc:
        raise DesktopHostUnavailable(f"{exc} Ações de risco no host ficam bloqueadas.") from exc
    return {approval_token.APPROVAL_HEADER: token}


async def _via_agent(
    method: str,
    path: str,
    payload: dict | None = None,
    *,
    approval_action: str | None = None,
    timeout: float = 60,
) -> dict:
    """Encaminha a chamada nativa para o host agent fora do container.

    `approval_action` marca rotas de risco: o host agent exige, além do token
    estático, uma aprovação assinada emitida aqui após a confirmação do usuário.
    """
    import httpx

    base = _agent_url()
    assert base is not None
    url = base.rstrip("/") + path
    headers = {"X-Host-Agent-Token": os.environ.get("DESKTOP_HOST_AGENT_TOKEN", "").strip()}
    if approval_action:
        headers.update(_approval_headers(approval_action, path, payload))
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(method, url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise DesktopHostUnavailable(
            f"Host agent inacessível em {base}. Suba-o com scripts/install-host-agent.sh (systemd --user) "
            f"ou scripts/run-host-agent.sh ({exc.__class__.__name__})."
        ) from exc
    if resp.status_code == 200:
        return resp.json()
    try:
        detail = resp.json().get("detail") or resp.text
    except ValueError:
        detail = resp.text
    if resp.status_code in {401, 403, 503}:
        raise DesktopHostUnavailable(f"Host agent: {detail}")
    raise DesktopHostError(f"Host agent: {detail}")


def windows_path_for(path: Path) -> str | None:
    """Path \\\\wsl$\\<distro>\\... equivalente, quando rodando em WSL2."""
    distro = os.environ.get("WSL_DISTRO_NAME")
    if not distro or not is_wsl():
        return None
    return f"\\\\wsl$\\{distro}" + str(path).replace("/", "\\")


# ---------------------------------------------------------------------------
# open_application
# ---------------------------------------------------------------------------


def _ps_quote(value: str) -> str:
    """Escapa para string single-quoted do PowerShell (única forma literal)."""
    return value.replace("'", "''")


async def _run_host_command(*argv: str) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(_POWERSHELL_TIMEOUT):
            stdout, stderr = await proc.communicate()
    except TimeoutError as exc:
        # O processo pode ter terminado entre o timeout e o kill — nesse caso
        # `kill()` levanta ProcessLookupError e o erro tratado virava HTTP 500.
        try:
            proc.kill()
            await proc.wait()
        except ProcessLookupError:
            pass
        raise DesktopHostError(f"Comando excedeu {_POWERSHELL_TIMEOUT}s: {argv[0]}") from exc
    return (
        proc.returncode or 0,
        stdout.decode("utf-8", errors="ignore").strip(),
        stderr.decode("utf-8", errors="ignore").strip(),
    )


async def run_argv(argv: Sequence[str], *, env: Mapping[str, str] | None = None, timeout: float) -> tuple[int, str]:
    """Roda `argv` (lista, sem shell, sem stdin) e devolve `(código, stdout)`; stderr é descartado.

    Em timeout ou cancelamento o processo é morto antes de a exceção subir (nunca fica órfão).
    `FileNotFoundError` (binário ausente) sobe para o chamador traduzir.
    """
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=None if env is None else dict(env),
    )
    try:
        async with asyncio.timeout(timeout):
            stdout, _ = await proc.communicate()
    except (TimeoutError, asyncio.CancelledError):
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await asyncio.shield(proc.wait())
        raise
    return proc.returncode or 0, stdout.decode("utf-8", errors="replace")


def _spawn_linux(resolved: str) -> int:
    # argv em lista, sem shell — sem risco de injeção.
    proc = subprocess.Popen(  # noqa: S603
        [resolved],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return proc.pid


async def _open_via_windows(name: str) -> dict | None:
    """Tenta lançar app Windows a partir do WSL2 (powershell → cmd)."""
    quoted = _ps_quote(name)
    if shutil.which(_POWERSHELL):
        code, out, err = await _run_host_command(
            _POWERSHELL,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            f"(Start-Process '{quoted}' -PassThru).Id",
        )
        if code == 0:
            logger.info("desktop_host: aplicação iniciada via powershell (%s)", name)
            return {
                "status": "ok",
                "pid": int(out) if out.isdigit() else None,
                "app_name": name,
                "launch_method": "powershell",
            }
        logger.warning("desktop_host: powershell falhou para %s: %s", name, err or code)
    if shutil.which(_CMD) and _CMD_SAFE_APP_RE.fullmatch(name):
        code, _out, err = await _run_host_command(_CMD, "/c", "start", "", name)
        if code == 0:
            logger.info("desktop_host: aplicação iniciada via cmd (%s)", name)
            return {"status": "ok", "pid": None, "app_name": name, "launch_method": "cmd"}
        logger.warning("desktop_host: cmd falhou para %s: %s", name, err or code)
    return None


def _allowed_desktop_roots() -> list[Path]:
    raw = os.environ.get("DESKTOP_ALLOWED_ROOTS", "").strip()
    roots = [Path(value).expanduser().resolve() for value in raw.split(os.pathsep) if value]
    return roots or [PROJECT_ROOT.parent.resolve()]


def _validated_work_dir(value: str) -> Path:
    path = Path(value).expanduser().resolve()
    if not path.is_dir():
        raise DesktopHostError(f"Diretório de trabalho não existe: {path}")
    if not any(path == root or path.is_relative_to(root) for root in _allowed_desktop_roots()):
        raise DesktopHostError(
            "Diretório fora das raízes permitidas. Configure DESKTOP_ALLOWED_ROOTS "
            "explicitamente para autorizar outro local."
        )
    return path


async def _launch_detached(*argv: str) -> None:
    """Dispara um launcher gráfico sem esperar o aplicativo terminar.

    `_run_host_command` usa `communicate()`, que só retorna quando os pipes
    fecham. Um launcher como `code` retorna rápido, mas o processo do aplicativo
    herda os pipes e os mantém abertos — a chamada ficava presa até o VS Code
    ser FECHADO e estourava o timeout. Sem pipes, não há espera.
    """
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
    # Espera só o launcher em si sair; o aplicativo segue em outra sessão.
    try:
        await asyncio.wait_for(proc.wait(), timeout=15)
    except (TimeoutError, asyncio.TimeoutError):
        pass


async def _code_extensions(code_path: str) -> set[str]:
    status_code, stdout, _stderr = await _run_host_command(code_path, "--list-extensions")
    if status_code != 0:
        return set()
    return {line.strip().lower() for line in stdout.splitlines() if line.strip()}


async def _open_vscode(*, cwd: str | None, prefer_wsl: bool) -> dict:
    default_root = os.environ.get("JARVIS_PROJECT_ROOT", "").strip() or str(PROJECT_ROOT)
    work_dir = _validated_work_dir(cwd or default_root)
    code_path = shutil.which("code")
    if not code_path:
        raise DesktopHostUnavailable("VS Code CLI ('code') não foi encontrado no PATH do host agent.")
    # `prefer_wsl` é só uma dica: fora do WSL (Linux nativo) o VS Code local já
    # é o alvo certo, então a dica é ignorada em vez de virar erro.
    del prefer_wsl

    await _launch_detached(code_path, "--reuse-window", str(work_dir))
    return {
        "status": "ok",
        "pid": None,
        "app_name": "vscode",
        "launch_method": "code-cli-wsl" if is_wsl() else "code-cli",
        "workspace": str(work_dir),
        "wsl_distro": os.environ.get("WSL_DISTRO_NAME") if is_wsl() else None,
        "launch_verified": True,
    }


async def open_application(
    name_or_path: str,
    *,
    cwd: str | None = None,
    prefer_wsl: bool = False,
) -> dict:
    """Localiza e abre uma aplicação no host.

    Ordem: binário Linux (shutil.which / caminho absoluto) → em WSL2,
    powershell.exe Start-Process → cmd.exe /c start. Retorna
    {status, pid, app_name, launch_method}.
    """
    ensure_host_control_enabled()
    name = (name_or_path or "").strip()
    if not name:
        raise DesktopHostError("Nome ou caminho da aplicação é obrigatório.")
    if len(name) > 500 or any(char in name for char in {"\x00", "\n", "\r"}):
        raise DesktopHostError("Nome ou caminho da aplicação é inválido.")
    if _agent_url():
        return await _via_agent(
            "POST",
            "/host/open-app",
            {"name_or_path": name, "cwd": cwd, "prefer_wsl": prefer_wsl},
            approval_action="open-app",
        )

    normalized = name.lower()
    if normalized in _CLAUDE_CODE_ALIASES:
        if not cwd:
            raise DesktopHostError("Informe um projeto autorizado para abrir o Claude Code.")
        return await open_claude_code(cwd=cwd)
    if normalized in _CODE_ALIASES:
        return await _open_vscode(cwd=cwd, prefer_wsl=prefer_wsl)

    # 1) Binário Linux resolvível (nome curto ou caminho absoluto executável).
    resolved = shutil.which(name)
    if not resolved and os.path.isabs(name) and os.access(name, os.X_OK):
        resolved = name
    if resolved:
        try:
            pid = await asyncio.to_thread(_spawn_linux, resolved)
        except OSError as exc:
            raise DesktopHostError(f"Falha ao iniciar '{name}': {exc}") from exc
        logger.info("desktop_host: aplicação iniciada via which (%s)", name)
        return {"status": "ok", "pid": pid, "app_name": name, "launch_method": "which"}

    # 2) WSL2 → lançar app Windows no host.
    if is_wsl():
        evidence = await _open_via_windows(name)
        if evidence:
            return evidence

    raise DesktopHostError(
        f"Não encontrei a aplicação '{name}' (PATH do Linux"
        + (" nem launchers do Windows via WSL2" if is_wsl() else "")
        + ")."
    )


async def host_capabilities() -> dict:
    ensure_host_control_enabled()
    if _agent_url():
        return await _via_agent("GET", "/host/capabilities")

    names = ["code", "codex", "claude", host_launcher.ORCA_BIN_NAME, "gnome-terminal", "tesseract"]
    names += list(_LINUX_CAPTURE_TOOLS)
    if is_wsl():
        names += [_POWERSHELL, _CMD, _WT, _WSL_EXE]
    executables = {name: bool(shutil.which(name)) for name in names}
    codex_auth = {"configured": False, "method": None, "interface": "codex exec"}
    if executables["codex"]:
        code, stdout, stderr = await _run_host_command("codex", "login", "status")
        # O Codex CLI pode escrever o status informativo em stdout ou stderr,
        # dependendo da versão/terminal. Inspecionamos somente a mensagem de
        # status e nunca lemos o arquivo de autenticação nem retornamos tokens.
        normalized = f"{stdout}\n{stderr}".lower()
        method = (
            "chatgpt"
            if "chatgpt" in normalized
            else "api_key"
            if "api key" in normalized
            else "access_token"
            if "access token" in normalized
            else "unknown"
            if code == 0
            else None
        )
        codex_auth = {
            "configured": code == 0,
            "method": method,
            "interface": "codex exec",
        }
    return {
        "status": "ok",
        "is_wsl": is_wsl(),
        "wsl_distro": os.environ.get("WSL_DISTRO_NAME"),
        "executables": executables,
        "claude_code_available": executables["claude"],
        "codex_auth": codex_auth,
        "project_root": os.environ.get("JARVIS_PROJECT_ROOT", str(PROJECT_ROOT)),
    }


# ---------------------------------------------------------------------------
# screenshot + OCR
# ---------------------------------------------------------------------------


async def _windows_temp_dir() -> str:
    code, out, err = await _run_host_command(
        _POWERSHELL,
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        "[System.IO.Path]::GetTempPath()",
    )
    if code != 0 or not out:
        raise DesktopHostError(f"Não consegui resolver o TEMP do Windows: {err or code}")
    return out


async def _wslpath(windows_path: str) -> str:
    code, out, err = await _run_host_command("wslpath", "-u", windows_path)
    if code != 0 or not out:
        raise DesktopHostError(f"wslpath falhou para '{windows_path}': {err or code}")
    return out


async def _capture_via_powershell():
    """Captura a tela inteira do host Windows e devolve PIL.Image."""
    from PIL import Image

    if not shutil.which(_POWERSHELL):
        raise DesktopHostUnavailable("Captura indisponível: sem DISPLAY no WSL2 e powershell.exe não encontrado.")
    temp_dir = await _windows_temp_dir()
    win_file = temp_dir.rstrip("\\") + f"\\aurora_screen_{os.getpid()}.png"
    quoted = _ps_quote(win_file)
    script = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen; "
        "$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height; "
        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
        "$g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size); "
        f"$bmp.Save('{quoted}', [System.Drawing.Imaging.ImageFormat]::Png); "
        "$g.Dispose(); $bmp.Dispose()"
    )
    code, _out, err = await _run_host_command(
        _POWERSHELL,
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        script,
    )
    if code != 0:
        raise DesktopHostError(f"Captura via PowerShell falhou: {err or code}")
    local_path = await _wslpath(win_file)
    try:
        with Image.open(local_path) as img:
            return img.copy()
    except OSError as exc:
        raise DesktopHostError(f"Não consegui ler a captura transferida: {exc}") from exc
    finally:
        try:
            os.unlink(local_path)
        except OSError:
            pass


# Ferramentas nativas de captura no Linux (Wayland/X11), em ordem de tentativa.
# `{out}` é substituído pelo arquivo PNG temporário. Nunca passa por shell.
_LINUX_CAPTURE_TOOLS: dict[str, list[str]] = {
    "gnome-screenshot": ["-f", "{out}"],
    "grim": ["{out}"],
    "scrot": ["-o", "{out}"],
    "import": ["-window", "root", "{out}"],
}


def _load_capture_file(path: str):
    from PIL import Image

    try:
        with Image.open(path) as img:
            return img.copy()
    except OSError as exc:
        raise DesktopHostError(f"Não consegui ler a captura gerada: {exc}") from exc


async def _capture_via_linux_tool():
    """Captura a tela com uma ferramenta nativa do Linux e devolve PIL.Image."""
    tools = [(name, args) for name, args in _LINUX_CAPTURE_TOOLS.items() if shutil.which(name)]
    if not tools:
        raise DesktopHostUnavailable(
            "Captura de tela indisponível: sem DISPLAY e nenhuma ferramenta nativa encontrada "
            "(instale gnome-screenshot, grim, scrot ou imagemagick). "
            "Alternativa: captura pelo frontend (getDisplayMedia)."
        )
    with tempfile.TemporaryDirectory(prefix="aurora_shot_") as tmp:
        target = os.path.join(tmp, "screen.png")
        for name, args in tools:
            argv = [str(shutil.which(name)), *(arg.replace("{out}", target) for arg in args)]
            code, _out, err = await _run_host_command(*argv)
            if code == 0 and os.path.isfile(target):
                return _load_capture_file(target)
            logger.warning("desktop_host: captura via %s falhou: %s", name, err or code)
    raise DesktopHostUnavailable("Todas as ferramentas nativas de captura de tela falharam.")


async def _capture_screen(region: dict | None = None):
    try:
        from PIL import ImageGrab
    except ImportError as exc:
        raise DesktopHostUnavailable("Pillow não instalado. Instale as dependências de automação.") from exc

    img = None
    if os.environ.get("DISPLAY"):
        try:
            img = await asyncio.to_thread(ImageGrab.grab)
        except OSError as exc:
            logger.warning("desktop_host: ImageGrab falhou com DISPLAY ativo: %s", exc)
    if img is None:
        img = await (_capture_via_powershell() if is_wsl() else _capture_via_linux_tool())

    if region:
        try:
            left = int(region.get("left", 0))
            top = int(region.get("top", 0))
            width = int(region["width"])
            height = int(region["height"])
        except (KeyError, TypeError, ValueError) as exc:
            raise DesktopHostError("Região inválida: use {left, top, width, height} inteiros.") from exc
        if width <= 0 or height <= 0:
            raise DesktopHostError("Região inválida: width/height devem ser positivos.")
        img = img.crop((left, top, left + width, top + height))
    return img


async def _ocr_image(img) -> str:
    try:
        import pytesseract
    except ImportError as exc:
        raise DesktopHostUnavailable("pytesseract não instalado. Instale as dependências de automação.") from exc
    try:
        return await asyncio.to_thread(pytesseract.image_to_string, img, lang="por+eng")
    except pytesseract.TesseractNotFoundError as exc:
        raise DesktopHostUnavailable(
            "Binário tesseract não encontrado. Instale: sudo apt-get install tesseract-ocr tesseract-ocr-por"
        ) from exc
    except pytesseract.TesseractError:
        # Idioma 'por' possivelmente ausente — tenta apenas inglês.
        return await asyncio.to_thread(pytesseract.image_to_string, img, lang="eng")


async def take_screenshot_and_read(region: dict | None = None) -> dict:
    """Captura tela do host + OCR local. Nunca loga o texto extraído."""
    ensure_host_control_enabled()
    if _agent_url():
        return await _via_agent("POST", "/host/screenshot", {"region": region}, approval_action="screen-capture")
    img = await _capture_screen(region)
    text = await _ocr_image(img)
    buffer = io.BytesIO()
    await asyncio.to_thread(img.save, buffer, "PNG")
    logger.info(
        "desktop_host: screenshot+OCR ok (img=%dB, texto=%d chars)",
        buffer.getbuffer().nbytes,
        len(text),
    )
    return {
        "status": "ok",
        "screenshot_base64": base64.b64encode(buffer.getvalue()).decode("ascii"),
        "extracted_text": text.strip(),
        "timestamp": _now_iso(),
    }


async def read_screen_text() -> dict:
    """Versão leve: apenas texto OCR, sem base64 — para loops de verificação."""
    ensure_host_control_enabled()
    if _agent_url():
        return await _via_agent("GET", "/host/read-text", approval_action="screen-capture")
    img = await _capture_screen(None)
    text = await _ocr_image(img)
    logger.info("desktop_host: read_screen_text ok (%d chars)", len(text))
    return {"status": "ok", "extracted_text": text.strip(), "timestamp": _now_iso()}


# ---------------------------------------------------------------------------
# exports
# ---------------------------------------------------------------------------


def _safe_filename(filename: str, fmt: str) -> str:
    stem = Path(filename).name
    if stem.lower().endswith(f".{fmt}"):
        stem = stem[: -(len(fmt) + 1)]
    stem = _FILENAME_SAFE_RE.sub("_", stem).strip("._")
    if not stem:
        raise DesktopHostError("Nome de arquivo inválido após sanitização.")
    return f"{stem}.{fmt}"


def _ensure_exports_dir() -> Path:
    path = _exports_path()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_txt(target: Path, content: str) -> None:
    target.write_text(content, encoding="utf-8")


def _write_pdf(target: Path, content: str) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer

    styles = getSampleStyleSheet()
    doc = SimpleDocTemplate(str(target), pagesize=A4, title=target.stem)
    flow: list = []
    lines = [line.rstrip() for line in (content or "").splitlines()]

    # Primeira linha não vazia vira título; "- "/"* " viram itens de lista.
    title_done = False
    bullets: list[str] = []

    def flush_bullets() -> None:
        nonlocal bullets
        if bullets:
            flow.append(
                ListFlowable(
                    [ListItem(Paragraph(item, styles["BodyText"])) for item in bullets],
                    bulletType="bullet",
                )
            )
            bullets = []

    for line in lines:
        stripped = line.strip()
        if not stripped:
            flush_bullets()
            continue
        if not title_done:
            flow.append(Paragraph(stripped, styles["Title"]))
            flow.append(Spacer(1, 12))
            title_done = True
            continue
        if stripped.startswith(("- ", "* ")):
            bullets.append(stripped[2:].strip())
            continue
        flush_bullets()
        flow.append(Paragraph(stripped, styles["BodyText"]))
        flow.append(Spacer(1, 6))
    flush_bullets()
    if not flow:
        flow.append(Paragraph(target.stem, styles["Title"]))
    doc.build(flow)


def _write_xlsx(target: Path, data: list[dict]) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    if not data or not isinstance(data[0], dict):
        raise DesktopHostError("Export xlsx exige 'data' como lista de objetos (list[dict]).")
    columns = list(data[0].keys())
    wb = Workbook()
    ws = wb.active
    ws.title = "Dados"
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="1F3864")
    for col_idx, name in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=col_idx, value=str(name))
        cell.font = header_font
        cell.fill = header_fill
    for row_idx, item in enumerate(data, start=2):
        for col_idx, name in enumerate(columns, start=1):
            value = item.get(name) if isinstance(item, dict) else None
            if value is not None and not isinstance(value, (str, int, float, bool)):
                value = str(value)
            ws.cell(row=row_idx, column=col_idx, value=value)
    for col_idx, name in enumerate(columns, start=1):
        ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = max(12, min(48, len(str(name)) + 6))
    wb.save(str(target))


def _validate_export_args(
    content: str | list | None, fmt: str, data: list[dict] | None
) -> tuple[str | None, list[dict] | None]:
    if fmt not in EXPORT_FORMATS:
        raise DesktopHostError(f"Formato não suportado: '{fmt}'. Use: {', '.join(sorted(EXPORT_FORMATS))}.")
    if fmt == "xlsx":
        if data is None and isinstance(content, list):
            data = content  # aceita lista posicional no lugar de content
        if not data:
            raise DesktopHostError("Export xlsx exige 'data' (lista de objetos).")
        return None, data
    if not isinstance(content, str) or not content.strip():
        raise DesktopHostError(f"Export {fmt} exige 'content' (texto não vazio).")
    return content, None


async def export_document(
    content: str | list | None,
    filename: str,
    format: str,  # noqa: A002 (nome definido pela spec da ferramenta)
    data: list[dict] | None = None,
) -> dict:
    """Gera documento em storage/exports. Nunca loga o conteúdo."""
    fmt = (format or "").strip().lower()
    content, data = _validate_export_args(content, fmt, data)

    target = _ensure_exports_dir() / _safe_filename(filename, fmt)
    try:
        if fmt == "txt":
            await asyncio.to_thread(_write_txt, target, content or "")
        elif fmt == "pdf":
            await asyncio.to_thread(_write_pdf, target, content or "")
        else:
            await asyncio.to_thread(_write_xlsx, target, data or [])
    except ImportError as exc:
        raise DesktopHostUnavailable(
            f"Dependência ausente para export {fmt}: {exc}. Instale as dependências de automação."
        ) from exc
    except DesktopHostError:
        raise
    except Exception as exc:  # noqa: BLE001 — contrato: nenhuma exceção crua escapa
        raise DesktopHostError(f"Falha ao gerar {fmt}: {exc}") from exc

    size = target.stat().st_size
    logger.info("desktop_host: export %s gerado (%s, %dB)", fmt, target.name, size)
    return {
        "status": "ok",
        "path": str(target),
        "windows_path": windows_path_for(target),
        "format": fmt,
        "size_bytes": size,
    }


def _scan_exports() -> list[dict]:
    path = _exports_path()
    if not path.is_dir():
        return []
    entries: list[dict] = []
    for item in sorted(path.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not item.is_file():
            continue
        stat = item.stat()
        entries.append(
            {
                "name": item.name,
                "size_bytes": stat.st_size,
                "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                "path": str(item),
                "windows_path": windows_path_for(item),
            }
        )
    return entries


async def list_exports() -> dict:
    """Lista arquivos gerados: nome, tamanho, data e paths local/Windows."""
    return {"status": "ok", "exports": await asyncio.to_thread(_scan_exports)}


# ---------------------------------------------------------------------------
# launch_agent_terminal — abre um agente de código (claude/codex) em terminal
# visível no host Windows, rodando dentro do WSL onde o projeto vive.
# ---------------------------------------------------------------------------

AGENT_CLIS = {"claude", "codex"}
_WT = "wt.exe"
_WSL_EXE = "wsl.exe"
_RECENT_CLAUDE_WORKSPACES: dict[str, tuple[float, int]] = {}
_CLAUDE_DUPLICATE_WINDOW_SECONDS = 20.0


def _configured_executable(env_name: str, fallback: str) -> str | None:
    configured = os.environ.get(env_name, "").strip()
    if configured:
        if os.path.isabs(configured) and os.access(configured, os.X_OK):
            return configured
        return shutil.which(configured)
    return shutil.which(fallback)


def _wsl_distro() -> str:
    distro = os.environ.get("DESKTOP_WSL_DISTRO", "").strip() or os.environ.get("WSL_DISTRO_NAME", "").strip()
    if not distro:
        raise DesktopHostUnavailable("Distribuição WSL não detectada. Configure DESKTOP_WSL_DISTRO.")
    if len(distro) > 100 or any(char in distro for char in {"\x00", "\n", "\r"}):
        raise DesktopHostError("Nome da distribuição WSL inválido.")
    return distro


def _recent_claude_launch(work_dir: str) -> dict | None:
    """Evita abrir duas janelas do Claude Code para o mesmo projeto em segundos."""
    recent = _RECENT_CLAUDE_WORKSPACES.get(work_dir)
    if not recent or time.monotonic() - recent[0] > _CLAUDE_DUPLICATE_WINDOW_SECONDS:
        return None
    return {
        "status": "ok",
        "agent": "claude",
        "pid": recent[1] or None,
        "cwd": work_dir,
        "launch_method": "reused",
        "reused": True,
    }


async def _open_claude_wsl(work_dir: str, claude_path: str, terminal_path: str, wsl_path: str) -> dict:
    """Caminho legado: Windows Terminal + WSL (wt.exe/wsl.exe)."""
    import shlex

    script = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", prefix="claude_workspace_", suffix=".sh", delete=False
    )
    script.write(
        "#!/usr/bin/env bash\n"
        f"cd {shlex.quote(work_dir)} || exit 1\n"
        "script_path=$0\n"
        'rm -f -- "$script_path"\n'
        f"exec {shlex.quote(claude_path)}\n"
    )
    script.close()
    os.chmod(script.name, 0o700)

    start_dir = await _wslpath_to_windows(work_dir)
    args = [terminal_path, "new-tab", "--title", f"Claude Code · {Path(work_dir).name}"]
    if start_dir:
        args += ["-d", start_dir]
    args += [wsl_path, "-d", _wsl_distro(), "--", "bash", "-lc", script.name]

    def _spawn() -> int:
        process = subprocess.Popen(  # noqa: S603
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return process.pid

    try:
        pid = await asyncio.wait_for(asyncio.to_thread(_spawn), timeout=10)
    except (OSError, TimeoutError) as exc:
        Path(script.name).unlink(missing_ok=True)
        raise DesktopHostError(f"Falha ao abrir Claude Code: {type(exc).__name__}.") from exc

    return {"status": "ok", "agent": "claude", "pid": pid, "cwd": work_dir, "launch_method": "terminal+wsl"}


async def _open_claude_terminal(work_dir: str, claude_path: str) -> dict:
    """Terminal do sistema (gnome-terminal/x-terminal-emulator) rodando o claude."""
    script = host_launcher.write_private_temp(
        host_launcher.interactive_script_body(work_dir, claude_path), ".sh", executable=True
    )
    try:
        return await host_launcher.launch_in_terminal(agent="claude", work_dir=work_dir, script_path=script)
    except host_launcher.LauncherUnavailable as exc:
        raise DesktopHostUnavailable(str(exc)) from exc
    except host_launcher.LauncherError as exc:
        raise DesktopHostError(str(exc)) from exc


async def _open_claude_native(work_dir: str) -> dict:
    """Orca CLI primeiro; depois WSL legado (se houver wt/wsl); depois terminal Linux."""
    launched = await host_launcher.launch_via_orca(agent="claude", cwd=work_dir)
    if launched:
        return launched
    claude_path = _configured_executable("CLAUDE_CODE_BIN", "claude")
    if not claude_path:
        raise DesktopHostUnavailable("Claude Code ('claude') não foi encontrado no PATH do host agent.")
    if is_wsl():
        terminal_path = _configured_executable("DESKTOP_TERMINAL_BIN", _WT)
        wsl_path = _configured_executable("DESKTOP_WSL_BIN", _WSL_EXE)
        if terminal_path and wsl_path:
            return await _open_claude_wsl(work_dir, claude_path, terminal_path, wsl_path)
    return await _open_claude_terminal(work_dir, claude_path)


async def open_claude_code(*, cwd: str) -> dict:
    """Abre o Claude Code interativo em um workspace autorizado.

    Ordem: Orca CLI (`orca-ide`) → Windows Terminal via WSL (legado) → terminal
    do sistema (gnome-terminal / x-terminal-emulator).
    """
    ensure_host_control_enabled()
    work_dir = str(_validated_work_dir(cwd))
    if _agent_url():
        return await _via_agent("POST", "/host/open-claude", {"cwd": work_dir}, approval_action="open-claude")

    reused = _recent_claude_launch(work_dir)
    if reused:
        return reused

    opened = await _open_claude_native(work_dir)
    _RECENT_CLAUDE_WORKSPACES[work_dir] = (time.monotonic(), int(opened.get("pid") or 0))
    logger.info("desktop_host: Claude Code aberto (workspace=%s, via=%s)", work_dir, opened.get("launch_method"))
    return {**opened, "reused": False}


async def list_local_projects() -> dict:
    """Lista metadados de projetos sem ler código ou arquivos sensíveis."""
    ensure_host_control_enabled()
    if _agent_url():
        return await _via_agent("GET", "/host/projects")
    from app.services import project_catalog

    try:
        projects = await asyncio.wait_for(asyncio.to_thread(project_catalog.discover_projects), timeout=15)
    except project_catalog.ProjectCatalogError as exc:
        raise DesktopHostError(str(exc)) from exc
    except TimeoutError as exc:
        raise DesktopHostError("Descoberta de projetos excedeu 15 segundos.") from exc
    return {
        "status": "ok",
        "roots": [root.name for root in project_catalog.allowed_roots()],
        "projects": [project.as_dict() for project in projects],
    }


PROJECT_SCAN_MAX_KNOWN_PATHS = 300
_PROJECT_SCAN_LOCK = asyncio.Lock()
_PROJECT_SCAN_PROXY_TIMEOUT = 100.0  # teto do scanner (90 s) + folga de rede


async def scan_projects(*, max_depth: int | None = None, known_paths: list[str] | None = None) -> dict:
    """Varre as raízes configuradas e devolve os repositórios git (somente leitura, R0).

    Só o backend chama. `known_paths` são caminhos que o banco já conhece: o host responde a presença de
    cada um independente da profundidade. Varreduras simultâneas são serializadas no host.
    """
    ensure_host_control_enabled()
    paths = list(dict.fromkeys(known_paths or []))
    if len(paths) > PROJECT_SCAN_MAX_KNOWN_PATHS:
        raise DesktopHostError(f"No máximo {PROJECT_SCAN_MAX_KNOWN_PATHS} caminhos conhecidos por varredura.")
    if _agent_url():
        # A profundidade padrão é a do ambiente do host agent: só vai no corpo se o chamador a pediu.
        payload: dict = {}
        if max_depth is not None:
            payload["max_depth"] = max(1, min(max_depth, 4))
        if paths:
            payload["known_paths"] = paths
        return await _via_agent("POST", "/host/projects/scan", payload, timeout=_PROJECT_SCAN_PROXY_TIMEOUT)
    from app.services import repo_scan

    limits = repo_scan.load_limits(max_depth)
    async with _PROJECT_SCAN_LOCK:
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(repo_scan.scan, repo_scan.load_roots(), limits, _allowed_desktop_roots(), paths),
                timeout=limits.time_budget_seconds + 30,
            )
        except TimeoutError as exc:
            raise DesktopHostError("Varredura de projetos excedeu o tempo limite.") from exc


GIT_STATUS_MAX_PATHS = 200
_GIT_STATUS_TIMEOUT = 15.0
_GIT_STATUS_CONCURRENCY = 8


_GIT_STATUS_PATH_UNAVAILABLE = "path indisponível"


def _git_status_path(path_str: str) -> Path | None:
    """Resolve o caminho e só consulta o disco depois de confirmar a raiz permitida.

    Sem oráculo de existência: fora das raízes, inexistente e não-diretório
    devolvem o mesmo `None`, sem distinguir nem ecoar o caminho.
    """
    try:
        path = Path(path_str).expanduser().resolve(strict=False)
        if not any(path == root or path.is_relative_to(root) for root in _allowed_desktop_roots()):
            return None
        return path if path.is_dir() else None
    except (OSError, RuntimeError, ValueError):
        return None


async def _git_status_item(path_str: str, git_status, gate: asyncio.Semaphore) -> dict:
    """Status git de um caminho já dentro das raízes; erro vira `{"error": ...}`."""
    path = _git_status_path(path_str)
    if path is None:
        return {"error": _GIT_STATUS_PATH_UNAVAILABLE}
    async with gate:
        try:
            return await asyncio.wait_for(asyncio.to_thread(git_status, path), timeout=_GIT_STATUS_TIMEOUT)
        except TimeoutError:
            return {"error": f"Status git excedeu {int(_GIT_STATUS_TIMEOUT)} segundos."}
        except (OSError, RuntimeError, ValueError) as exc:
            return {"error": f"Falha ao ler o status git: {type(exc).__name__}."}


async def projects_git_status(paths: list[str]) -> dict:
    """Status git (branch, último commit, ahead/behind, worktrees) por caminho.

    Somente leitura. Cada caminho passa por DESKTOP_ALLOWED_ROOTS; um caminho
    inválido produz `{"error": ...}` só para ele, sem derrubar os demais.
    """
    ensure_host_control_enabled()
    if len(paths) > GIT_STATUS_MAX_PATHS:
        raise DesktopHostError(f"No máximo {GIT_STATUS_MAX_PATHS} caminhos por chamada.")
    if _agent_url():
        return await _via_agent("POST", "/host/projects/git-status", {"paths": paths})
    from app.services.project_catalog import git_status

    gate = asyncio.Semaphore(_GIT_STATUS_CONCURRENCY)
    unique = list(dict.fromkeys(paths))
    results = await asyncio.gather(*(_git_status_item(item, git_status, gate) for item in unique))
    return {"items": dict(zip(unique, results, strict=True))}


async def open_project_in_claude(project_id: str) -> dict:
    """Resolve novamente o ID no host e abre somente o caminho autorizado."""
    ensure_host_control_enabled()
    if _agent_url():
        return await _via_agent("POST", f"/host/projects/{project_id}/open-claude", approval_action="open-claude")
    from app.services import project_catalog

    try:
        project, path = await asyncio.wait_for(
            asyncio.to_thread(project_catalog.resolve_project, project_id), timeout=15
        )
    except project_catalog.ProjectCatalogError as exc:
        raise DesktopHostError(str(exc)) from exc
    except TimeoutError as exc:
        raise DesktopHostError("Resolução do projeto excedeu 15 segundos.") from exc
    opened = await open_claude_code(cwd=str(path))
    return {**opened, "project_id": project.id, "project_name": project.name}


async def summarize_local_project(project_id: str) -> dict:
    """Gera resumo local limitado sem enviar o repositório a um modelo."""
    ensure_host_control_enabled()
    if _agent_url():
        return await _via_agent("GET", f"/host/projects/{project_id}/summary")
    from app.services import project_catalog

    try:
        return await asyncio.wait_for(asyncio.to_thread(project_catalog.summarize_project, project_id), timeout=15)
    except project_catalog.ProjectCatalogError as exc:
        raise DesktopHostError(str(exc)) from exc
    except TimeoutError as exc:
        raise DesktopHostError("Resumo do projeto excedeu 15 segundos.") from exc


async def _wslpath_to_windows(path: str) -> str | None:
    """Converte um caminho WSL para a forma Windows via wslpath -w."""
    if not shutil.which("wslpath"):
        return None
    code, out, _err = await _run_host_command("wslpath", "-w", path)
    if code == 0 and out:
        return out.strip()
    return None


def _build_agent_command(agent: str, prompt_file: str, model: str | None) -> str:
    """Comando in-WSL que lê o prompt por stdin, nunca por argv."""
    import shlex

    pf = shlex.quote(prompt_file)
    if agent == "claude":
        flag = f" --model {shlex.quote(model.strip())}" if model and model.strip() else ""
        return f"claude -p{flag} < {pf}"
    # codex
    flag = f" -m {shlex.quote(model.strip())}" if model and model.strip() else ""
    return f"codex exec --sandbox workspace-write{flag} - < {pf}"


# ---------------------------------------------------------------------------
# Execução headless de agente de código
# ---------------------------------------------------------------------------

# Gate próprio, separado de DESKTOP_HOST_CONTROL_ENABLED. Executar um agente de
# código sem janela dá a um comando de voz o poder de ESCREVER arquivos no
# repositório-alvo sem revisão visual. Só ligue em máquina pessoal confiável.
CODE_AGENT_HEADLESS_TIMEOUT = 900.0
_HEADLESS_PROMPT_MAX_CHARS = 20_000
_HEADLESS_RESULT_MAX_CHARS = 20_000


def headless_agent_enabled() -> bool:
    return os.environ.get("CODE_AGENT_HEADLESS_ENABLED", "false").lower() == "true"


def _headless_argv(
    agent: str, prompt: str, model: str | None, profile: agent_profiles.AgentProfile | None = None
) -> list[str]:
    """Monta o argv do CLI. Lista, nunca shell — sem risco de injeção.

    Claude roda com settings próprio e permissões mínimas por perfil (nunca a
    allowlist global do usuário); Codex sempre em `--sandbox workspace-write`.
    """
    binary = _configured_executable("CLAUDE_CODE_BIN", "claude") if agent == "claude" else shutil.which("codex")
    if not binary:
        raise DesktopHostError(f"CLI '{agent}' não encontrado no PATH do host agent.")
    if agent == "claude":
        return agent_profiles.claude_argv(binary, prompt, model, profile or agent_profiles.resolve(None))
    return agent_profiles.codex_argv(binary, prompt, model)


def _parse_headless_output(agent: str, stdout: str) -> tuple[str, bool]:
    """Extrai o texto de resposta. Devolve (texto, houve_erro)."""
    if agent == "claude":
        try:
            payload = json.loads(stdout)
        except (json.JSONDecodeError, ValueError):
            # Sem JSON válido devolvemos o bruto: melhor texto imperfeito do que
            # engolir a resposta do agente.
            return stdout.strip()[:_HEADLESS_RESULT_MAX_CHARS], False
        text = str(payload.get("result") or "").strip()
        return text[:_HEADLESS_RESULT_MAX_CHARS], bool(payload.get("is_error"))
    return stdout.strip()[:_HEADLESS_RESULT_MAX_CHARS], False


def _claude_usage_meta(stdout: str) -> dict:
    """Custo e tokens do `claude -p --output-format json`, quando presentes.

    O CLI da assinatura informa `total_cost_usd` (estimativa equivalente à API)
    e `usage`. Nada disso é cobrado à parte; serve só para contabilidade.
    """
    try:
        payload = json.loads(stdout)
    except (json.JSONDecodeError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    meta: dict = {}
    cost = payload.get("total_cost_usd")
    if isinstance(cost, (int, float)) and not isinstance(cost, bool):
        meta["cost_usd"] = float(cost)
    usage = payload.get("usage")
    if isinstance(usage, dict):
        mapped = {
            "input_tokens": usage.get("input_tokens"),
            "output_tokens": usage.get("output_tokens"),
            "cache_read_tokens": usage.get("cache_read_input_tokens"),
            "cache_write_tokens": usage.get("cache_creation_input_tokens"),
        }
        meta["usage"] = {key: value for key, value in mapped.items() if isinstance(value, int)}
    model_usage = payload.get("modelUsage")
    if isinstance(model_usage, dict) and model_usage:
        meta["model"] = str(next(iter(model_usage)))
    return meta


async def run_agent_headless(
    *,
    prompt: str,
    cwd: str,
    agent: str = "claude",
    model: str | None = None,
    timeout: float | None = None,
    profile: str | None = None,
) -> dict:
    """Roda claude/codex sem janela no projeto indicado e devolve a resposta.

    `profile` (read_only | edit | edit_test, default edit) define as ferramentas
    e o modo de permissão do Claude — ver `agent_profiles`.

    Diferente de `launch_agent_terminal`, que abre um terminal visível, aqui o
    processo roda até o fim e o texto volta para ser lido por voz.

    Nem o prompt nem o resultado são registrados em log — apenas tamanhos.
    """
    ensure_host_control_enabled()
    if not headless_agent_enabled():
        raise DesktopHostUnavailable(
            "Execução headless de agente de código está desativada. Defina "
            "CODE_AGENT_HEADLESS_ENABLED=true em uma máquina confiável."
        )

    text = (prompt or "").strip()
    if not text:
        raise DesktopHostError("Prompt é obrigatório.")
    if len(text) > _HEADLESS_PROMPT_MAX_CHARS:
        raise DesktopHostError(f"Prompt excede o limite de {_HEADLESS_PROMPT_MAX_CHARS} caracteres.")
    work_dir = (cwd or "").strip()
    if not work_dir:
        raise DesktopHostError("Caminho do projeto (cwd) é obrigatório.")
    agent = (agent or "claude").strip().lower()
    if agent not in AGENT_CLIS:
        raise DesktopHostError(f"Agente inválido: {agent}. Use claude ou codex.")
    if model and len(model.strip()) > 200:
        raise DesktopHostError("Nome do modelo excede o limite de 200 caracteres.")

    try:
        resolved_profile = agent_profiles.resolve(profile)
    except ValueError as exc:
        raise DesktopHostError(str(exc)) from exc

    limit = float(timeout or CODE_AGENT_HEADLESS_TIMEOUT)

    if _agent_url():
        return await _via_agent(
            "POST",
            "/host/run-agent",
            {
                "prompt": text,
                "cwd": work_dir,
                "agent": agent,
                "model": model,
                "timeout": limit,
                "profile": resolved_profile.name,
            },
            approval_action="run-agent",
        )

    resolved_dir = _validated_work_dir(work_dir)
    argv = _headless_argv(agent, text, model, resolved_profile)

    started = time.monotonic()
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(resolved_dir),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_raw, stderr_raw = await asyncio.wait_for(proc.communicate(), timeout=limit)
    except (TimeoutError, asyncio.TimeoutError) as exc:
        if proc is not None and proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise DesktopHostError(f"Agente '{agent}' excedeu {int(limit)}s e foi encerrado.") from exc
    except OSError as exc:
        raise DesktopHostError(f"Não foi possível executar '{agent}': {exc}") from exc

    duration_ms = int((time.monotonic() - started) * 1000)
    stdout = stdout_raw.decode("utf-8", errors="ignore")
    stderr = stderr_raw.decode("utf-8", errors="ignore").strip()

    if proc.returncode != 0:
        # stderr do CLI pode conter caminho e trecho do prompt: sanitiza.
        raise DesktopHostError(
            f"Agente '{agent}' terminou com código {proc.returncode}. "
            f"{observability.sanitize_log_text(stderr)[:300] or 'Sem detalhe no stderr.'}"
        )

    result_text, had_error = _parse_headless_output(agent, stdout)

    logger.info(
        "code_agent_headless_done",
        extra={
            "agent": agent,
            "duration_ms": duration_ms,
            "prompt_chars": len(text),
            "result_chars": len(result_text),
            "reported_error": had_error,
        },
    )

    return {
        "status": "error" if had_error else "ok",
        "agent": agent,
        "cwd": str(resolved_dir),
        "text": result_text,
        "duration_ms": duration_ms,
        "profile": resolved_profile.name,
    }


# ---------------------------------------------------------------------------
# Completion por CLI autenticado (assinatura do usuário, sem API key)
# ---------------------------------------------------------------------------

# Diretório neutro para conversa. NUNCA um repositório: mesmo com as ferramentas
# desligadas, apontar o CLI para código daria contexto de arquivos a cada turno
# de chat. Aqui ele não tem o que ler.
_CLI_CHAT_DIR = Path(tempfile.gettempdir()) / "aurora-cli-chat"


def cli_chat_enabled() -> bool:
    return os.environ.get("CLI_CHAT_ENABLED", "false").lower() == "true"


_CLI_CHAT_DEFAULT_SYSTEM = "Você é um assistente. Responda em português do Brasil."

# Ambiente do subprocesso de conversa: sem auto-update nem tráfego não essencial.
_CLI_CHAT_ENV_OVERRIDES = {
    "DISABLE_AUTOUPDATER": "1",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
}


def _cli_chat_argv(agent: str, binary: str, prompt: str, model: str | None, system: str | None = None) -> list[str]:
    """Invocação de conversa: sem ferramentas, sem escrita, sem repositório, sem config global."""
    if agent == "claude":
        # Isolado da config do usuário: sem settings/CLAUDE.md/plugins/skills globais (`--setting-sources ""`)
        # e sem MCP (`--strict-mcp-config`) — herdá-los somava ~130k tokens de contexto por chamada.
        # `--system-prompt` substitui o prompt padrão do Claude Code; `--tools ""` vira completion pura.
        argv = [
            binary,
            "-p",
            prompt,
            "--tools",
            "",
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--system-prompt",
            (system or "").strip() or _CLI_CHAT_DEFAULT_SYSTEM,
            "--output-format",
            "json",
        ]
        if model:
            argv += ["--model", model]
        return argv
    # `--sandbox read-only` impede qualquer escrita pelo shell do modelo. O codex não tem flag de
    # system prompt: ele vai à frente do prompt.
    codex_prompt = f"{system.strip()}\n\n{prompt}" if system and system.strip() else prompt
    argv = [binary, "exec", "--skip-git-repo-check", "--sandbox", "read-only", codex_prompt]
    if model:
        argv += ["--model", model]
    return argv


def _validate_cli_chat_input(prompt: str, system: str | None, agent: str) -> tuple[str, str, str]:
    text = (prompt or "").strip()
    if not text:
        raise DesktopHostError("Prompt é obrigatório.")
    system_text = (system or "").strip()
    if len(text) > _HEADLESS_PROMPT_MAX_CHARS or len(system_text) > _HEADLESS_PROMPT_MAX_CHARS:
        raise DesktopHostError(f"Prompt excede o limite de {_HEADLESS_PROMPT_MAX_CHARS} caracteres.")
    agent = (agent or "claude").strip().lower()
    if agent not in AGENT_CLIS:
        raise DesktopHostError(f"Agente inválido: {agent}. Use claude ou codex.")
    return text, system_text, agent


async def cli_chat(
    *,
    prompt: str,
    agent: str = "claude",
    model: str | None = None,
    timeout: float = 120.0,
    system: str | None = None,
) -> dict:
    """Uma resposta de conversa pelo CLI autenticado na conta do usuário.

    Diferente de `run_agent_headless`, que executa tarefas de código num
    repositório: aqui não há projeto, não há ferramenta e não há escrita.
    """
    ensure_host_control_enabled()
    if not cli_chat_enabled():
        raise DesktopHostUnavailable("Conversa por CLI está desativada. Defina CLI_CHAT_ENABLED=true.")
    text, system_text, agent = _validate_cli_chat_input(prompt, system, agent)

    if _agent_url():
        payload = {"prompt": text, "agent": agent, "model": model, "timeout": timeout}
        if system_text:
            payload["system"] = system_text
        return await _via_agent("POST", "/host/cli-chat", payload)

    binary = _configured_executable("CLAUDE_CODE_BIN", "claude") if agent == "claude" else shutil.which("codex")
    if not binary:
        raise DesktopHostError(f"CLI '{agent}' não encontrado no PATH do host agent.")

    _CLI_CHAT_DIR.mkdir(parents=True, exist_ok=True)
    argv = _cli_chat_argv(agent, binary, text, model, system_text or None)

    started = time.monotonic()
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(_CLI_CHAT_DIR),
            env={**os.environ, **_CLI_CHAT_ENV_OVERRIDES},
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_raw, stderr_raw = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except (TimeoutError, asyncio.TimeoutError) as exc:
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
                await proc.wait()
            except ProcessLookupError:
                pass
        raise DesktopHostError(f"CLI '{agent}' excedeu {int(timeout)}s.") from exc
    except OSError as exc:
        raise DesktopHostError(f"Não foi possível executar '{agent}': {exc}") from exc

    if proc.returncode != 0:
        detail = observability.sanitize_log_text(stderr_raw.decode("utf-8", errors="ignore").strip())
        raise DesktopHostError(f"CLI '{agent}' falhou (código {proc.returncode}). {detail[:200]}")

    stdout_text = stdout_raw.decode("utf-8", errors="ignore")
    text_out, had_error = _parse_headless_output(agent, stdout_text)
    if had_error or not text_out.strip():
        raise DesktopHostError(f"CLI '{agent}' não devolveu resposta utilizável.")

    return {
        "text": text_out,
        "agent": agent,
        "duration_ms": int((time.monotonic() - started) * 1000),
        **(_claude_usage_meta(stdout_text) if agent == "claude" else {}),
    }


async def run_agent_headless_in_project(
    project_id: str,
    *,
    prompt: str,
    agent: str = "claude",
    model: str | None = None,
    timeout: float | None = None,
    profile: str | None = None,
) -> dict:
    """Roda o agente headless num projeto identificado por ID opaco.

    O ID nunca carrega caminho: é resolvido de novo no host, contra
    DESKTOP_ALLOWED_ROOTS — mesmo modelo de `open_project_in_claude`. Assim um
    comando de voz não consegue apontar para fora das raízes autorizadas.
    """
    ensure_host_control_enabled()
    if not headless_agent_enabled():
        raise DesktopHostUnavailable(
            "Execução headless de agente de código está desativada. Defina "
            "CODE_AGENT_HEADLESS_ENABLED=true em uma máquina confiável."
        )
    if _agent_url():
        return await _via_agent(
            "POST",
            f"/host/projects/{project_id}/run-agent",
            {
                "prompt": prompt,
                "agent": agent,
                "model": model,
                "timeout": timeout or CODE_AGENT_HEADLESS_TIMEOUT,
                "profile": profile or agent_profiles.DEFAULT_PROFILE,
            },
            approval_action="run-agent",
        )
    from app.services import project_catalog

    try:
        project, path = await asyncio.wait_for(
            asyncio.to_thread(project_catalog.resolve_project, project_id), timeout=15
        )
    except project_catalog.ProjectCatalogError as exc:
        raise DesktopHostError(str(exc)) from exc
    except TimeoutError as exc:
        raise DesktopHostError("Resolução do projeto excedeu 15 segundos.") from exc

    result = await run_agent_headless(
        prompt=prompt, cwd=str(path), agent=agent, model=model, timeout=timeout, profile=profile
    )
    return {**result, "project_id": project.id, "project_name": project.name}


async def _write_agent_files(
    text: str, work_dir: str, agent: str, model: str | None, *, executable: bool
) -> tuple[str, str]:
    """Grava o prompt e o script de lançamento (privados) e devolve os dois caminhos."""
    prompt_file = await asyncio.to_thread(host_launcher.write_private_temp, text, ".txt")
    command = _build_agent_command(agent, prompt_file, model)
    body = host_launcher.agent_script_body(work_dir, prompt_file, command)
    script_file = await asyncio.to_thread(host_launcher.write_private_temp, body, ".sh", executable=executable)
    return prompt_file, script_file


async def _launch_agent_terminal_linux(text: str, work_dir: str, agent: str, model: str | None) -> dict:
    """Fallback Linux: terminal do sistema rodando o agente com o prompt em arquivo."""
    prompt_file, script_file = await _write_agent_files(text, work_dir, agent, model, executable=True)
    try:
        result = await host_launcher.launch_in_terminal(
            agent=agent, work_dir=work_dir, script_path=script_file, extra_cleanup=(prompt_file,)
        )
    except host_launcher.LauncherUnavailable as exc:
        raise DesktopHostUnavailable(str(exc)) from exc
    except host_launcher.LauncherError as exc:
        raise DesktopHostError(str(exc)) from exc
    logger.info("desktop_host: agente %s aberto em terminal (cwd=%s, prompt %d chars)", agent, work_dir, len(text))
    return result


async def _launch_agent_wsl(text: str, work_dir: str, agent: str, model: str | None) -> dict:
    """Caminho legado: Windows Terminal + WSL. O script evita que o wt.exe
    interprete ';'/espaços como separadores de aba, e 'bash -lc' (sem -i)
    preserva o job control da TUI do agente."""
    distro = os.environ.get("WSL_DISTRO_NAME") or "Ubuntu"
    prompt_file, script_file = await _write_agent_files(text, work_dir, agent, model, executable=False)

    # Diretório inicial explícito (forma Windows) evita o erro "diretório inicial"
    # do wt, que senão anexa o nome da distro ao cwd do processo lançador.
    wt_start = await _wslpath_to_windows(work_dir)
    wt_args = [shutil.which(_WT), "new-tab", "--title", f"agent:{agent}"]
    if wt_start:
        wt_args += ["-d", wt_start]
    wt_args += [shutil.which(_WSL_EXE), "-d", distro, "--", "bash", "-lc", script_file]

    def _spawn() -> int:
        proc = subprocess.Popen(  # noqa: S603
            wt_args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        return proc.pid

    try:
        pid = await asyncio.to_thread(_spawn)
    except OSError as exc:
        for temp_path in (prompt_file, script_file):
            Path(temp_path).unlink(missing_ok=True)
        raise DesktopHostError(f"Falha ao abrir terminal do agente: {exc}") from exc

    logger.info("desktop_host: agente %s aberto em terminal wt (cwd=%s, prompt %d chars)", agent, work_dir, len(text))
    return {"status": "ok", "agent": agent, "pid": pid, "cwd": work_dir, "launch_method": "wt.exe+wsl.exe"}


async def launch_agent_terminal(
    *,
    prompt: str,
    cwd: str,
    agent: str = "claude",
    model: str | None = None,
) -> dict:
    """Abre claude/codex em um terminal visível no projeto-alvo.

    Ordem: Orca CLI (`orca-ide agent launch`) → Windows Terminal via WSL
    (legado) → terminal do sistema. `cwd` é obrigatório: o caminho do
    projeto-alvo (não há projeto padrão) e passa por DESKTOP_ALLOWED_ROOTS.

    Retorna {status, agent, pid, cwd, launch_method}.
    """
    ensure_host_control_enabled()

    text = (prompt or "").strip()
    if not text:
        raise DesktopHostError("Prompt é obrigatório.")
    work_dir = (cwd or "").strip()
    if not work_dir:
        raise DesktopHostError("Caminho do projeto (cwd) é obrigatório.")
    agent = (agent or "claude").strip().lower()
    if agent not in AGENT_CLIS:
        raise DesktopHostError(f"Agente inválido: {agent}. Use claude ou codex.")
    if len(text) > 20_000:
        raise DesktopHostError("Prompt excede o limite de 20.000 caracteres.")
    if model and len(model.strip()) > 200:
        raise DesktopHostError("Nome do modelo excede o limite de 200 caracteres.")

    if _agent_url():
        return await _via_agent(
            "POST",
            "/host/launch-agent",
            {"prompt": text, "cwd": work_dir, "agent": agent, "model": model},
            approval_action="launch-agent",
        )

    work_dir = str(_validated_work_dir(work_dir))

    launched = await host_launcher.launch_via_orca(agent=agent, cwd=work_dir, prompt=text, model=model)
    if launched:
        return launched
    if is_wsl() and shutil.which(_WT) and shutil.which(_WSL_EXE):
        return await _launch_agent_wsl(text, work_dir, agent, model)
    return await _launch_agent_terminal_linux(text, work_dir, agent, model)


def _require_agent_url() -> None:
    if not _agent_url():
        raise DesktopHostUnavailable("Execução via Orca exige o host agent (DESKTOP_HOST_AGENT_URL não configurada).")


async def orca_dispatch(
    *,
    repo_path: str,
    name: str,
    base_branch: str,
    branch: str,
    prompt: str,
    model: str,
    effort: str,
) -> dict:
    """Cria uma worktree nova no Orca com agente claude, via host agent.

    Aprovação assinada "orca-dispatch" (exige `approval_token.user_confirmed` ativo). O host
    valida catálogo/risco/branch `aurora/*` e recusa nome ou branch duplicados.
    """
    _require_agent_url()
    body = {
        "repo_path": repo_path,
        "name": name,
        "base_branch": base_branch,
        "branch": branch,
        "prompt": prompt,
        "model": model,
        "effort": effort,
    }
    return await _via_agent("POST", "/host/orca/dispatch", body, approval_action="orca-dispatch")


async def git_push_preview(worktree_path: str, branch: str) -> dict:
    """Somente leitura no host: valida as regras do push e devolve o SHA da branch (sem aprovação assinada)."""
    _require_agent_url()
    body = {"worktree_path": worktree_path, "branch": branch}
    return await _via_agent("POST", "/host/git/push-preview", body)


async def git_push(*, worktree_path: str, branch: str, sha: str) -> dict:
    """`git push origin <branch>` no host, via aprovação assinada "git-push" (exige `user_confirmed`).

    A aprovação amarra worktree, branch e SHA (hash do corpo). O host reverifica as regras duras.
    """
    _require_agent_url()
    body = {"worktree_path": worktree_path, "branch": branch, "sha": sha}
    return await _via_agent("POST", "/host/git/push", body, approval_action="git-push")


async def orca_status(worktree_path: str) -> dict:
    """Estado somente leitura da worktree no Orca (sem aprovação, só token estático)."""
    _require_agent_url()
    return await _via_agent("POST", "/host/orca/status", {"worktree_path": worktree_path})


async def local_agents_catalog() -> dict:
    """`GET /host/local/agents`: disponibilidade dos agentes locais no host (só token estático)."""
    _require_agent_url()
    return await _via_agent("GET", "/host/local/agents", timeout=10)


async def local_action(agent: str, verb: str, params: dict, *, approved: bool = False, timeout: float = 10) -> dict:
    """`POST /host/local/{agent}/{verb}` (ADR 0026). `approved=True` emite a aprovação assinada (R2).

    O chamador só passa `approved=True` dentro de `approval_token.user_confirmed`, depois do "confirma" do
    usuário; a aprovação amarra caminho + corpo, então qualquer mudança de parâmetro invalida.
    """
    _require_agent_url()
    path = f"/host/local/{agent}/{verb}"
    return await _via_agent(
        "POST", path, params, approval_action=f"local.{agent}.{verb}" if approved else None, timeout=timeout
    )
