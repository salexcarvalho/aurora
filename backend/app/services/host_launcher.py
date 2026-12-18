"""Lançamento de agentes de código em terminal visível no Linux nativo.

Dois caminhos, nesta ordem:

1. Orca CLI (`orca-ide`): abre o agente dentro do workspace Orca do projeto.
   ATENÇÃO: nunca chamar `orca` — em Ubuntu `/usr/bin/orca` é o leitor de tela
   do GNOME e começaria a falar na máquina do usuário. O binário do IDE é
   sempre `orca-ide`.
2. Terminal do sistema (`gnome-terminal` ou `x-terminal-emulator`), com um
   script temporário executável. Nada passa por shell: argv em lista.

O caminho WSL legado (wt.exe + wsl.exe) continua em `desktop_host`.

Privacidade: prompts nunca são registrados em log — apenas tamanhos.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.services import observability

logger = logging.getLogger(__name__)

ORCA_BIN_NAME = "orca-ide"
_ORCA_TIMEOUT = 30.0
_TERMINAL_CANDIDATES = ("gnome-terminal", "x-terminal-emulator")


class LauncherError(RuntimeError):
    """Falha ao abrir o agente/terminal."""


class LauncherUnavailable(LauncherError):
    """Nenhum mecanismo de terminal disponível neste host."""


def orca_binary() -> str | None:
    """Localiza o CLI do Orca. Só aceita `orca-ide`, nunca `orca`."""
    return shutil.which(ORCA_BIN_NAME)


def orca_launch_argv(
    binary: str,
    *,
    agent: str,
    cwd: str,
    prompt: str | None = None,
    model: str | None = None,
) -> list[str]:
    """`orca-ide agent launch` num worktree existente, referenciado por caminho."""
    argv = [binary, "agent", "launch", "--agent", agent, "--worktree", f"path:{cwd}", "--focus", "--json"]
    if prompt:
        argv += ["--prompt", prompt]
    if model:
        argv += ["--model", model]
    return argv


def _orca_handle(stdout: bytes) -> str | None:
    """Extrai o handle do agente da resposta JSON do Orca, se presente."""
    try:
        payload = json.loads(stdout.decode("utf-8", errors="ignore"))
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    result = payload.get("result")
    launch = result.get("launch") if isinstance(result, dict) else None
    outcome = launch.get("outcome") if isinstance(launch, dict) else None
    handle = outcome.get("handle") if isinstance(outcome, dict) else None
    return handle if isinstance(handle, str) else None


def orca_env() -> dict[str, str]:
    """Ambiente do `orca-ide`: o AppImage aborta com o sandbox SUID mal configurado.

    Cópia do ambiente atual (o original não é alterado) com o sandbox do
    Electron desligado só para o processo do CLI.
    """
    return {**os.environ, "ELECTRON_DISABLE_SANDBOX": "1"}


async def _run_orca(argv: list[str], cwd: str) -> tuple[int, bytes, bytes] | None:
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env=orca_env(),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=_ORCA_TIMEOUT)
    except (TimeoutError, asyncio.TimeoutError):
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
                await proc.wait()
            except ProcessLookupError:
                pass
        logger.warning("host_launcher: orca-ide excedeu %ss", int(_ORCA_TIMEOUT))
        return None
    except OSError as exc:
        logger.warning("host_launcher: falha ao executar orca-ide (%s)", type(exc).__name__)
        return None
    return proc.returncode or 0, stdout, stderr


async def launch_via_orca(
    *,
    agent: str,
    cwd: str,
    prompt: str | None = None,
    model: str | None = None,
) -> dict | None:
    """Abre o agente pelo Orca. Devolve None se o Orca não puder atender.

    Orca fechado, projeto fora dos repositórios do Orca ou erro do CLI não são
    fatais: o chamador cai para o terminal do sistema.
    """
    binary = orca_binary()
    if not binary:
        return None
    argv = orca_launch_argv(binary, agent=agent, cwd=cwd, prompt=prompt, model=model)
    outcome = await _run_orca(argv, cwd)
    if outcome is None:
        return None
    code, stdout, stderr = outcome
    if code != 0:
        detail = observability.sanitize_log_text(stderr.decode("utf-8", errors="ignore").strip())[:200]
        logger.warning("host_launcher: orca-ide agent launch falhou (código %s): %s", code, detail)
        return None
    logger.info("host_launcher: agente %s aberto pelo Orca (cwd=%s)", agent, cwd)
    return {
        "status": "ok",
        "agent": agent,
        "pid": None,
        "cwd": cwd,
        "launch_method": "orca",
        "orca_handle": _orca_handle(stdout),
    }


def terminal_binary() -> str | None:
    """Terminal gráfico do sistema. `DESKTOP_TERMINAL_BIN` vale se não for .exe."""
    configured = os.environ.get("DESKTOP_TERMINAL_BIN", "").strip()
    if configured and not configured.lower().endswith(".exe"):
        if os.path.isabs(configured) and os.access(configured, os.X_OK):
            return configured
        found = shutil.which(configured)
        if found:
            return found
    for name in _TERMINAL_CANDIDATES:
        found = shutil.which(name)
        if found:
            return found
    return None


def terminal_argv(terminal: str, work_dir: str, script: str) -> list[str]:
    """argv do terminal executando um script (arquivo único, sem argumentos)."""
    if Path(terminal).name == "gnome-terminal":
        return [terminal, f"--working-directory={work_dir}", "--", script]
    return [terminal, "-e", script]


def write_private_temp(content: str, suffix: str, *, executable: bool = False) -> str:
    """Grava conteúdo num arquivo temporário privado (0600, ou 0700 se executável)."""
    handle = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="agent_", suffix=suffix, delete=False)
    handle.write(content)
    handle.close()
    os.chmod(handle.name, 0o700 if executable else 0o600)
    return handle.name


def agent_script_body(work_dir: str, prompt_file: str, agent_cmd: str) -> str:
    """Script que roda o agente com o prompt em arquivo e deixa um shell aberto."""
    return (
        "#!/usr/bin/env bash\n"
        f'cleanup() {{ rm -f -- {shlex.quote(prompt_file)} "$0"; }}\n'
        "trap cleanup HUP INT TERM EXIT\n"
        f"cd {shlex.quote(work_dir)} || exit 1\n"
        f"{agent_cmd}\n"
        "agent_status=$?\n"
        "cleanup\n"
        "trap - HUP INT TERM EXIT\n"
        "echo\n"
        'echo "[agente finalizado: status ${agent_status} — shell aberto]"\n'
        "exec bash -i\n"
    )


def interactive_script_body(work_dir: str, binary: str) -> str:
    """Script que entra no projeto e abre o CLI interativo (substitui o shell)."""
    return f'#!/usr/bin/env bash\ncd {shlex.quote(work_dir)} || exit 1\nrm -f -- "$0"\nexec {shlex.quote(binary)}\n'


def _spawn(argv: list[str]) -> int:
    proc = subprocess.Popen(  # noqa: S603 — argv em lista, sem shell
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return proc.pid


async def launch_in_terminal(
    *,
    agent: str,
    work_dir: str,
    script_path: str,
    extra_cleanup: tuple[str, ...] = (),
) -> dict:
    """Abre o terminal do sistema executando `script_path`. Limpa temporários se falhar."""
    terminal = terminal_binary()
    if not terminal:
        _discard(script_path, *extra_cleanup)
        raise LauncherUnavailable(
            "Nenhum terminal encontrado (Orca CLI 'orca-ide', gnome-terminal ou x-terminal-emulator)."
        )
    try:
        pid = await asyncio.to_thread(_spawn, terminal_argv(terminal, work_dir, script_path))
    except OSError as exc:
        _discard(script_path, *extra_cleanup)
        raise LauncherError(f"Falha ao abrir terminal do agente: {type(exc).__name__}.") from exc
    logger.info("host_launcher: agente %s aberto em %s (cwd=%s)", agent, Path(terminal).name, work_dir)
    return {
        "status": "ok",
        "agent": agent,
        "pid": pid,
        "cwd": work_dir,
        "launch_method": f"terminal:{Path(terminal).name}",
    }


def _discard(*paths: str) -> None:
    for path in paths:
        Path(path).unlink(missing_ok=True)
