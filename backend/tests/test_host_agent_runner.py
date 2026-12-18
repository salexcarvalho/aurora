from __future__ import annotations

import socket

import pytest

from app import host_agent_runner


def test_runner_builds_controlled_path_for_wsl_and_user_clis(monkeypatch, tmp_path):
    local_bin = tmp_path / ".local" / "bin"
    nvm_bin = tmp_path / ".nvm" / "versions" / "node" / "v22" / "bin"
    code_bin = tmp_path / ".vscode-server" / "bin" / "commit" / "bin" / "remote-cli"
    for path in (local_bin, nvm_bin, code_bin):
        path.mkdir(parents=True)
    monkeypatch.setenv("PATH", "/tmp/untrusted")

    result = host_agent_runner._configure_safe_path(tmp_path)

    entries = result.split(host_agent_runner.os.pathsep)
    assert str(local_bin) in entries
    assert str(nvm_bin) in entries
    assert str(code_bin) in entries
    assert "/tmp/untrusted" not in entries


def test_runner_imports_only_allowlisted_environment(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "DESKTOP_HOST_AGENT_TOKEN=" + "a" * 64 + "\n"
        "HOST_AGENT_PORT=18092\n"
        "HOST_AGENT_APPROVAL_SECRET=" + "s" * 40 + "\n"
        "DESKTOP_WSL_DISTRO=Ubuntu\n"
        "OPENROUTER_API_KEY=must-not-leak\n"
        "AUTH_JWT_SECRET=must-not-leak\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("DESKTOP_HOST_AGENT_TOKEN", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("AUTH_JWT_SECRET", raising=False)
    monkeypatch.delenv("HOST_AGENT_APPROVAL_SECRET", raising=False)
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    monkeypatch.delenv("HOST_AGENT_BIND", raising=False)
    monkeypatch.setattr(host_agent_runner.desktop_host, "is_wsl", lambda: True)

    hosts, port = host_agent_runner.configure_host_environment(env_file)

    assert hosts == ["127.0.0.1"]
    assert port == 18092
    assert host_agent_runner.os.environ["HOST_AGENT_APPROVAL_SECRET"] == "s" * 40
    assert "OPENROUTER_API_KEY" not in host_agent_runner.os.environ
    assert "AUTH_JWT_SECRET" not in host_agent_runner.os.environ
    assert host_agent_runner.os.environ["DESKTOP_HOST_CONTROL_ENABLED"] == "true"
    assert host_agent_runner.os.environ["WSL_DISTRO_NAME"] == "Ubuntu"


def test_runner_does_not_declare_wsl_on_native_linux(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("DESKTOP_HOST_AGENT_TOKEN=" + "a" * 64 + "\nDESKTOP_WSL_DISTRO=Ubuntu\n", encoding="utf-8")
    monkeypatch.delenv("DESKTOP_HOST_AGENT_TOKEN", raising=False)
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    monkeypatch.setattr(host_agent_runner.desktop_host, "is_wsl", lambda: False)

    host_agent_runner.configure_host_environment(env_file)

    assert "WSL_DISTRO_NAME" not in host_agent_runner.os.environ


def test_runner_requires_long_token(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("DESKTOP_HOST_AGENT_TOKEN=curto\n", encoding="utf-8")
    monkeypatch.delenv("DESKTOP_HOST_AGENT_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="32 caracteres"):
        host_agent_runner.configure_host_environment(env_file)


def test_runner_uses_aurora_env_file(monkeypatch, tmp_path):
    env_file = tmp_path / "custom.env"
    env_file.write_text("DESKTOP_HOST_AGENT_TOKEN=" + "b" * 40 + "\nHOST_AGENT_PORT=18093\n", encoding="utf-8")
    monkeypatch.setenv("JARVIS_ENV_FILE", str(env_file))
    monkeypatch.delenv("DESKTOP_HOST_AGENT_TOKEN", raising=False)
    monkeypatch.delenv("HOST_AGENT_PORT", raising=False)

    _hosts, port = host_agent_runner.configure_host_environment()

    assert port == 18093


@pytest.mark.parametrize("value", ["0.0.0.0", "::", "192.168.1.5", "*"])
def test_bind_wildcard_or_lan_is_refused(monkeypatch, caplog, value):
    monkeypatch.setenv("HOST_AGENT_BIND", value)
    monkeypatch.delenv("HOST_AGENT_EXTRA_BIND", raising=False)
    monkeypatch.delenv("HOST_AGENT_BIND_DOCKER_BRIDGE", raising=False)
    with caplog.at_level("WARNING"):
        assert host_agent_runner.resolve_bind_hosts() == ["127.0.0.1"]
    assert "ignorado" in caplog.text


def test_extra_bind_accepts_only_private_ipv4(monkeypatch):
    monkeypatch.setenv("HOST_AGENT_EXTRA_BIND", "172.17.0.1, 0.0.0.0, ::, 8.8.8.8, lixo, 127.0.0.1, 172.17.0.1")
    monkeypatch.delenv("HOST_AGENT_BIND_DOCKER_BRIDGE", raising=False)
    assert host_agent_runner.resolve_bind_hosts() == ["127.0.0.1", "172.17.0.1"]


def test_docker_bridge_autodetect(monkeypatch):
    monkeypatch.delenv("HOST_AGENT_EXTRA_BIND", raising=False)
    monkeypatch.setenv("HOST_AGENT_BIND_DOCKER_BRIDGE", "true")
    monkeypatch.setattr(host_agent_runner, "_wait_for_bridge_ip", lambda: "172.17.0.1")
    assert host_agent_runner.resolve_bind_hosts() == ["127.0.0.1", "172.17.0.1"]


def test_docker_bridge_missing_falls_back_to_loopback(monkeypatch, caplog):
    monkeypatch.delenv("HOST_AGENT_EXTRA_BIND", raising=False)
    monkeypatch.setenv("HOST_AGENT_BIND_DOCKER_BRIDGE", "true")
    monkeypatch.setattr(host_agent_runner, "_wait_for_bridge_ip", lambda: None)
    with caplog.at_level("WARNING"):
        assert host_agent_runner.resolve_bind_hosts() == ["127.0.0.1"]
    assert "docker0" in caplog.text


def test_wait_for_bridge_ip_gives_up(monkeypatch):
    monkeypatch.setattr(host_agent_runner, "docker_bridge_ip", lambda: None)
    monkeypatch.setattr(host_agent_runner.time, "sleep", lambda _s: None)
    assert host_agent_runner._wait_for_bridge_ip(timeout=0.0) is None


def test_docker_bridge_ip_unknown_interface():
    assert host_agent_runner.docker_bridge_ip("nao-existe0") is None


def test_listen_socket_binds_loopback():
    sock = host_agent_runner._listen_socket("127.0.0.1", 0)
    try:
        assert sock.getsockname()[0] == "127.0.0.1"
        assert sock.family == socket.AF_INET
    finally:
        sock.close()
