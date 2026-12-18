"""Inicializador seguro do host agent com ambiente mínimo.

Rede: o host agent escuta SEMPRE em 127.0.0.1. O backend roda em Docker e chega
via ``host.docker.internal`` (extra_hosts ``host-gateway``), que resolve para o
IP de ``docker0`` (ex.: 172.17.0.1) e não para loopback. Por isso existe um
segundo socket opcional, só nesse IP de ponte:

- ``HOST_AGENT_EXTRA_BIND``: IPs privados extras, separados por vírgula.
- ``HOST_AGENT_BIND_DOCKER_BRIDGE=true``: detecta o IP de ``docker0``.

Wildcards (``0.0.0.0`` e ``::``) são sempre recusados: expor a porta na LAN
deixaria o token estático como única proteção.
"""

from __future__ import annotations

import fcntl
import ipaddress
import logging
import os
import socket
import struct
import time
from pathlib import Path

import uvicorn
from dotenv import dotenv_values

from app.config import PROJECT_ROOT, get_settings
from app.services import desktop_host, observability

logger = logging.getLogger(__name__)

LOOPBACK = "127.0.0.1"
_DOCKER_BRIDGE_IFACE = "docker0"
_BRIDGE_WAIT_SECONDS = 20.0
_SIOCGIFADDR = 0x8915

_ALLOWED_KEYS = {
    "AURORA_GIT_PUSH_ENABLED",
    "CLAUDE_CODE_BIN",
    "CLI_CHAT_ENABLED",
    "CODE_AGENT_HEADLESS_ENABLED",
    "DESKTOP_HOST_AGENT_TOKEN",
    "DESKTOP_TERMINAL_BIN",
    "DESKTOP_WSL_BIN",
    "DESKTOP_WSL_DISTRO",
    "HOST_AGENT_APPROVAL_SECRET",
    "HOST_AGENT_BIND",
    "HOST_AGENT_BIND_DOCKER_BRIDGE",
    "HOST_AGENT_EXTRA_BIND",
    "HOST_AGENT_PORT",
    "DESKTOP_ALLOWED_ROOTS",
    # Descoberta de projetos pelo disco (scanner de repositórios git, rota R0 dedicada).
    "PROJECT_SCAN_EXTRA_IGNORE",
    "PROJECT_SCAN_MAX_DEPTH",
    "PROJECT_SCAN_MAX_REPOS",
    "PROJECT_SCAN_ROOTS",
    # Agente Hermes (coletor de agenda): caminhos do CLI e do perfil, opcionais.
    "HERMES_BIN",
    "HERMES_PROFILE_DIR",
    # Agentes locais (ADR 0026): flag-mestre e uma por agente do manifesto.
    "LOCAL_AGENTS_ENABLED",
    "LOCAL_AGENT_CHROME_ENABLED",
    "LOCAL_AGENT_GIT_ENABLED",
    "LOCAL_AGENT_HERMES_ENABLED",
    "LOCAL_AGENT_ORCA_ENABLED",
    "LOCAL_AGENT_SYSTEM_ENABLED",
    "LOCAL_AGENT_TEAMS_ENABLED",
    "LOCAL_AGENT_VSCODE_ENABLED",
}


def _configure_safe_path(home: Path | None = None) -> str:
    """Monta um PATH mínimo e previsível para o sidecar executado pelo systemd.

    O ambiente de uma unidade ``systemd --user`` não contém, por padrão, os
    diretórios de interoperabilidade do WSL nem os CLIs instalados pelo usuário.
    Importar o PATH inteiro de um shell interativo resolveria isso, mas também
    tornaria a execução dependente de arquivos de inicialização. Em vez disso,
    autorizamos somente diretórios conhecidos e existentes.
    """
    user_home = (home or Path.home()).expanduser().resolve()
    candidates = [
        user_home / ".local" / "bin",
        user_home / "bin",
        # Ubuntu nativo instala VS Code por snap; sem isto o host agent não
        # enxerga o `code` e reporta a capacidade como indisponível.
        Path("/snap/bin"),
    ]

    # CLIs instalados via NVM (por exemplo, Codex) e o launcher remoto do VS
    # Code recebem diretórios, não caminhos de executáveis arbitrários.
    candidates.extend(sorted((user_home / ".nvm" / "versions" / "node").glob("*/bin"), reverse=True))
    candidates.extend(
        sorted(
            (user_home / ".vscode-server" / "bin").glob("*/bin/remote-cli"),
            reverse=True,
        )
    )
    candidates.extend(
        [
            Path("/usr/local/sbin"),
            Path("/usr/local/bin"),
            Path("/usr/sbin"),
            Path("/usr/bin"),
            Path("/sbin"),
            Path("/bin"),
            Path("/mnt/c/WINDOWS/system32"),
            Path("/mnt/c/WINDOWS/System32/WindowsPowerShell/v1.0"),
        ]
    )

    # O Windows Terminal é um app por usuário. Só incluímos diretórios em que
    # o executável esperado realmente existe.
    candidates.extend(
        path.parent
        for path in sorted(Path("/mnt/c/Users").glob("*/AppData/Local/Microsoft/WindowsApps/wt.exe"))
        if path.is_file()
    )

    unique: list[str] = []
    for candidate in candidates:
        if not candidate.is_dir():
            continue
        value = str(candidate)
        if value not in unique:
            unique.append(value)
    safe_path = os.pathsep.join(unique)
    os.environ["PATH"] = safe_path
    return safe_path


def _env_file_path(env_file: Path | None) -> Path:
    """Arquivo .env: argumento > JARVIS_ENV_FILE > <raiz do projeto>/.env."""
    if env_file is not None:
        return env_file
    configured = os.environ.get("JARVIS_ENV_FILE", "").strip()
    return Path(configured).expanduser() if configured else PROJECT_ROOT / ".env"


def docker_bridge_ip(iface: str = _DOCKER_BRIDGE_IFACE) -> str | None:
    """IPv4 da interface da ponte do Docker (SIOCGIFADDR), ou None se ausente."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            packed = fcntl.ioctl(probe.fileno(), _SIOCGIFADDR, struct.pack("256s", iface.encode()[:15]))
        except OSError:
            return None
    return socket.inet_ntoa(packed[20:24])


def _wait_for_bridge_ip(timeout: float = _BRIDGE_WAIT_SECONDS) -> str | None:
    """O serviço de usuário pode subir antes do Docker criar a docker0."""
    deadline = time.monotonic() + timeout
    while True:
        ip = docker_bridge_ip()
        if ip or time.monotonic() >= deadline:
            return ip
        time.sleep(1.0)


def _acceptable_extra(value: str) -> str | None:
    """Aceita só IPv4 privado, não-wildcard e não-loopback; senão None."""
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        logger.warning("host agent: HOST_AGENT_EXTRA_BIND ignorado (endereço inválido)")
        return None
    if address.version != 4 or address.is_unspecified or address.is_loopback or not address.is_private:
        logger.warning("host agent: bind extra %s recusado (use apenas IPv4 privado, ex.: docker0)", address)
        return None
    return str(address)


def resolve_bind_hosts() -> list[str]:
    """Endereços de escuta: loopback sempre; extras só se privados e válidos."""
    requested = os.environ.get("HOST_AGENT_BIND", "").strip()
    if requested and requested not in {LOOPBACK, "localhost"}:
        logger.warning(
            "host agent: HOST_AGENT_BIND=%s ignorado; escutando apenas em %s (use HOST_AGENT_EXTRA_BIND "
            "ou HOST_AGENT_BIND_DOCKER_BRIDGE para o IP da ponte do Docker)",
            requested,
            LOOPBACK,
        )
    hosts = [LOOPBACK]
    extras = [item for item in os.environ.get("HOST_AGENT_EXTRA_BIND", "").split(",") if item.strip()]
    if os.environ.get("HOST_AGENT_BIND_DOCKER_BRIDGE", "").strip().lower() == "true":
        bridge = _wait_for_bridge_ip()
        if bridge:
            extras.append(bridge)
        else:
            logger.warning("host agent: docker0 não encontrada; escutando apenas em %s", LOOPBACK)
    for item in extras:
        accepted = _acceptable_extra(item)
        if accepted and accepted not in hosts:
            hosts.append(accepted)
    return hosts


def configure_host_environment(env_file: Path | None = None) -> tuple[list[str], int]:
    values = dotenv_values(_env_file_path(env_file))
    for key in _ALLOWED_KEYS:
        value = os.environ.get(key) or values.get(key)
        if value:
            os.environ[key] = str(value)

    token = os.environ.get("DESKTOP_HOST_AGENT_TOKEN", "").strip()
    if len(token) < 32:
        raise RuntimeError("DESKTOP_HOST_AGENT_TOKEN deve ter ao menos 32 caracteres (gere com: openssl rand -hex 32).")

    if len(os.environ.get("HOST_AGENT_APPROVAL_SECRET", "").strip()) < 32:
        logger.warning("host agent: HOST_AGENT_APPROVAL_SECRET ausente/curto — rotas de risco responderão 403")

    os.environ["DESKTOP_HOST_CONTROL_ENABLED"] = "true"
    os.environ.pop("DESKTOP_HOST_AGENT_URL", None)
    os.environ["JARVIS_PROJECT_ROOT"] = str(PROJECT_ROOT)
    configured_distro = os.environ.get("DESKTOP_WSL_DISTRO", "").strip()
    # WSL_DISTRO_NAME só faz sentido em kernel WSL; um .env herdado do Windows
    # não deve fazer um Ubuntu nativo se declarar WSL.
    if configured_distro and not os.environ.get("WSL_DISTRO_NAME") and desktop_host.is_wsl():
        os.environ["WSL_DISTRO_NAME"] = configured_distro
    _configure_safe_path()

    hosts = resolve_bind_hosts()
    try:
        port = int(os.environ.get("HOST_AGENT_PORT", "8092"))
    except ValueError as exc:
        raise RuntimeError("HOST_AGENT_PORT deve ser um número inteiro.") from exc
    if not 1 <= port <= 65535:
        raise RuntimeError("HOST_AGENT_PORT deve estar entre 1 e 65535.")
    return hosts, port


def _listen_socket(host: str, port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    sock.set_inheritable(True)
    return sock


def main() -> None:
    observability.configure_logging(get_settings())
    hosts, port = configure_host_environment()
    sockets = [_listen_socket(host, port) for host in hosts]
    logger.info("host agent escutando em %s:%d", ", ".join(hosts), port)
    config = uvicorn.Config("app.host_agent:app", log_level="info")
    uvicorn.Server(config).run(sockets=sockets)


if __name__ == "__main__":
    main()
